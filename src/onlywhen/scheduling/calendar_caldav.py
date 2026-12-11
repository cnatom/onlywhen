"""Calendar seam: protocol, CalDAV adapter (with optional venv isolation), and in-memory adapter."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Protocol

from onlywhen.config import CalendarConfig


class CalendarError(RuntimeError):
    pass


def is_reminder_event(item: dict[str, Any]) -> bool:
    summary = str(item.get("summary") or "").strip()
    return summary.startswith(("提醒：", "提醒:", "Reminder:", "REMINDER:"))


def make_reminder_uid(title: str, start: dt.datetime) -> str:
    clean = title.strip()
    if not clean.startswith(("提醒：", "提醒:")):
        clean = "提醒：" + clean
    digest = hashlib.sha1(f"{clean}|{start.strftime('%Y-%m-%d %H:%M')}".encode()).hexdigest()[:10]
    return f"remind-{digest}-{start.strftime('%Y%m%d')}-1@onlywhen.local"


class CalendarProvider(Protocol):
    """Seam for reading calendar snapshots and creating/deleting reminder events."""

    def fetch_events(self, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]: ...

    def create_reminder(
        self,
        *,
        title: str,
        start: dt.datetime,
        note: str = "",
        lead_min: int = 15,
    ) -> dict[str, Any]: ...

    def delete_reminder(self, *, uid: str, date: str) -> dict[str, Any]: ...


class MemoryCalendarProvider:
    """In-memory adapter for tests and offline development."""

    def __init__(self) -> None:
        self._events: dict[str, dict[str, Any]] = {}

    def fetch_events(self, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
        out = []
        for ev in self._events.values():
            ev_start = dt.datetime.fromisoformat(ev["start"])
            if start <= ev_start <= end:
                out.append(dict(ev))
        out.sort(key=lambda e: e["start"])
        return out

    def create_reminder(
        self,
        *,
        title: str,
        start: dt.datetime,
        note: str = "",
        lead_min: int = 15,
    ) -> dict[str, Any]:
        summary = title if title.startswith(("提醒：", "提醒:")) else f"提醒：{title}"
        uid = make_reminder_uid(summary, start)
        exists = uid in self._events
        end = start + dt.timedelta(minutes=15)
        self._events[uid] = {
            "uid": uid,
            "summary": summary,
            "start": start.isoformat(timespec="minutes"),
            "end": end.isoformat(timespec="minutes"),
            "description": note,
            "lead_min": lead_min,
            "all_day": False,
        }
        return {
            "ok": True,
            "uid": uid,
            "start": start.isoformat(timespec="minutes"),
            "exists": exists,
            "readback_start": start.isoformat(timespec="minutes"),
            "url": f"memory://{uid}",
        }

    def delete_reminder(self, *, uid: str, date: str) -> dict[str, Any]:
        removed = self._events.pop(uid, None) is not None
        return {"ok": True, "uid": uid, "deleted": removed}


def _force_ipv4() -> None:
    orig = socket.getaddrinfo

    def _v4(host: Any, port: Any, family: int = 0, *args: Any, **kwargs: Any) -> Any:
        return orig(host, port, socket.AF_INET if family in (0, socket.AF_UNSPEC) else family, *args, **kwargs)

    socket.getaddrinfo = _v4  # type: ignore[assignment]


class CalDAVCalendarProvider:
    """iCloud / standard CalDAV adapter.

    If ``config.caldav_python`` is configured, write/read operations can execute
    inside that isolated venv interpreter (avoiding ABI mismatches in host envs).
    """

    def __init__(
        self,
        config: CalendarConfig,
        tz: dt.timezone = dt.timezone(dt.timedelta(hours=8)),
        *,
        home: Path | None = None,
    ) -> None:
        self.config = config
        self.tz = tz
        self.home = home

    def _connect_calendar(self) -> Any:
        if not self.config.username or not self.config.password:
            raise CalendarError("CalDAV credentials not configured")
        _force_ipv4()
        try:
            import caldav  # type: ignore[import-not-found]
        except ImportError as exc:
            raise CalendarError("caldav package not installed; install with `pip install onlywhen[caldav]`") from exc

        client = caldav.DAVClient(
            url=self.config.caldav_url,
            username=self.config.username,
            password=self.config.password,
            timeout=30,
        )
        principal = client.principal()
        calendars = principal.calendars()
        for cal in calendars:
            if (cal.name or "").strip() == self.config.name:
                return cal
        if calendars:
            return calendars[0]
        raise CalendarError(f"calendar not found: {self.config.name}")

    def fetch_events(self, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
        if self.config.caldav_python and Path(self.config.caldav_python).exists():
            return self._run_isolated(
                "fetch",
                {"start": start.isoformat(), "end": end.isoformat()},
            ).get("events", [])
        return self._fetch_inprocess(start, end)

    def _fetch_inprocess(self, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
        cal = self._connect_calendar()
        results = cal.search(start=start.astimezone(dt.UTC), end=end.astimezone(dt.UTC), event=True, expand=True)
        events: list[dict[str, Any]] = []
        for item in results:
            comp = item.icalendar_component
            summary = str(comp.get("SUMMARY", "")).strip()
            dtstart = comp.get("DTSTART")
            if not dtstart:
                continue
            val = dtstart.dt
            all_day = isinstance(val, dt.date) and not isinstance(val, dt.datetime)
            if all_day:
                start_iso = val.isoformat()
            else:
                if val.tzinfo is None:
                    val = val.replace(tzinfo=self.tz)
                start_iso = val.astimezone(self.tz).isoformat(timespec="minutes")
            lead_raw = comp.get("X-ONLYWHEN-LEAD")
            lead_min = int(str(lead_raw)) if lead_raw is not None and str(lead_raw).isdigit() else None
            events.append(
                {
                    "uid": str(comp.get("UID", "")),
                    "summary": summary,
                    "start": start_iso,
                    "description": str(comp.get("DESCRIPTION", "")).strip(),
                    "all_day": all_day,
                    "lead_min": lead_min,
                }
            )
        events.sort(key=lambda e: e["start"])
        return events

    def create_reminder(
        self,
        *,
        title: str,
        start: dt.datetime,
        note: str = "",
        lead_min: int = 15,
    ) -> dict[str, Any]:
        if self.config.caldav_python and Path(self.config.caldav_python).exists():
            return self._run_isolated(
                "create",
                {
                    "title": title,
                    "at": start.strftime("%Y-%m-%d %H:%M"),
                    "note": note,
                    "lead_min": lead_min,
                },
            )
        return self._create_inprocess(title=title, start=start, note=note, lead_min=lead_min)

    def _create_inprocess(
        self, *, title: str, start: dt.datetime, note: str, lead_min: int
    ) -> dict[str, Any]:
        summary = title if title.startswith(("提醒：", "提醒:")) else f"提醒：{title}"
        uid = make_reminder_uid(summary, start)
        cal = self._connect_calendar()
        day_start = start.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.UTC)
        day_end = day_start + dt.timedelta(days=1)
        for existing in cal.search(start=day_start, end=day_end, event=True, expand=False):
            comp = existing.icalendar_component
            if str(comp.get("UID", "")) == uid:
                return {
                    "ok": True,
                    "uid": uid,
                    "start": start.isoformat(timespec="minutes"),
                    "exists": True,
                    "readback_start": start.isoformat(timespec="minutes"),
                    "url": str(existing.url),
                }
        start_utc = start.astimezone(dt.UTC)
        end_utc = (start + dt.timedelta(minutes=15)).astimezone(dt.UTC)
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        esc_note = (note or "").replace("\\", "\\\\").replace("\n", "\\n")
        ics = "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//OnlyWhen//Reminder//CN",
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}",
                f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
                f"SUMMARY:{summary}",
                f"DESCRIPTION:{esc_note}",
                f"X-ONLYWHEN-LEAD:{int(lead_min)}",
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{summary}",
                f"TRIGGER:-PT{int(lead_min)}M",
                "END:VALARM",
                "END:VEVENT",
                "END:VCALENDAR",
            ]
        )
        saved = cal.save_event(ics)
        return {
            "ok": True,
            "uid": uid,
            "start": start.isoformat(timespec="minutes"),
            "exists": False,
            "readback_start": start.isoformat(timespec="minutes"),
            "url": str(getattr(saved, "url", "")),
        }

    def delete_reminder(self, *, uid: str, date: str) -> dict[str, Any]:
        if self.config.caldav_python and Path(self.config.caldav_python).exists():
            return self._run_isolated("delete", {"uid": uid, "date": date})
        cal = self._connect_calendar()
        day = dt.datetime.strptime(date[:10], "%Y-%m-%d").replace(tzinfo=self.tz)
        day_start = day.astimezone(dt.UTC)
        day_end = day_start + dt.timedelta(days=1)
        for existing in cal.search(start=day_start, end=day_end, event=True, expand=False):
            if str(existing.icalendar_component.get("UID", "")) == uid:
                existing.delete()
                return {"ok": True, "uid": uid, "deleted": True}
        return {"ok": True, "uid": uid, "deleted": False}

    def _run_isolated(self, mode: str, payload: dict[str, Any]) -> dict[str, Any]:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        if self.home is not None:
            env["ONLYWHEN_HOME"] = str(self.home)
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        kwargs: dict[str, Any] = {"creationflags": 0x08000000} if os.name == "nt" else {}
        proc = subprocess.run(
            [self.config.caldav_python, "-m", "onlywhen.scheduling.calendar_caldav", f"--{mode}"],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=70,
            env=env,
            **kwargs,
        )
        lines = [line for line in (proc.stdout or "").strip().splitlines() if line.strip()]
        data: dict[str, Any] = {}
        if lines:
            try:
                data = json.loads(lines[-1])
            except Exception:
                data = {}
        if proc.returncode != 0 or not data.get("ok"):
            detail = data.get("error") or (proc.stderr or "")[-400:] or "caldav subprocess failed"
            raise CalendarError(str(detail)[:500])
        return data


if __name__ == "__main__":
    from onlywhen.config import load_config

    cfg = load_config()
    provider = CalDAVCalendarProvider(cfg.calendar, cfg.tz)
    raw = json.loads(sys.stdin.read() or "{}")
    flag = sys.argv[1] if len(sys.argv) > 1 else "--create"
    try:
        if flag == "--fetch":
            res: dict[str, Any] = {
                "ok": True,
                "events": provider._fetch_inprocess(
                    dt.datetime.fromisoformat(raw["start"]),
                    dt.datetime.fromisoformat(raw["end"]),
                ),
            }
        elif flag == "--delete":
            res = provider.delete_reminder(uid=raw["uid"], date=raw["date"])
        else:
            start_dt = dt.datetime.strptime(raw["at"][:16], "%Y-%m-%d %H:%M").replace(tzinfo=cfg.tz)
            res = provider._create_inprocess(
                title=raw["title"],
                start=start_dt,
                note=raw.get("note", ""),
                lead_min=int(raw.get("lead_min", 15)),
            )
        print(json.dumps(res, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        sys.exit(1)
