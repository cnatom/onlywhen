"""Tests for C1: multi-account email inbox polling and reminder target delivery."""

from __future__ import annotations

import imaplib
import json
import threading
import urllib.request
from dataclasses import replace
from email.message import EmailMessage
from pathlib import Path

from onlywhen.config import load_config
from onlywhen.core.store import Store
from onlywhen.mail.accounts import (
    delete_inbox_secret,
    list_email_inboxes,
    resolve_active_inboxes,
    resolve_active_targets,
    set_inbox_secret,
)
from onlywhen.mail.actions import ActionTokenService
from onlywhen.mail.imap import ImapSettings
from onlywhen.mail.transport import MemoryMailTransport
from onlywhen.mail.watch import MailWatcher
from onlywhen.outputs.base import OutputMessage
from onlywhen.outputs.email_out import EmailOutput
from onlywhen.server.app import serve_actions


class _FakeImapConn:
    def __init__(self, messages: dict[int, bytes]) -> None:
        self._messages = messages
        self.logged_out = False

    def uid(self, cmd: str, *args: object) -> tuple[str, list[object]]:
        if cmd == "search":
            joined = " ".join(str(k) for k in sorted(self._messages)).encode("ascii")
            return "OK", [joined]
        if cmd == "fetch":
            uid = int(str(args[0]))
            raw = self._messages[uid]
            return "OK", [(b"1 (RFC822)", raw)]
        raise AssertionError(f"unexpected IMAP command: {cmd}")

    def logout(self) -> tuple[str, list[bytes]]:
        self.logged_out = True
        return "BYE", [b""]


def _make_raw_mail(subject: str, sender: str, msg_id: str, body: str) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = "me@example.com"
    msg["Message-ID"] = msg_id
    msg.set_content(body)
    return msg.as_bytes()


def test_verified_inbox_setup_reuses_transport_in_watcher_and_keeps_first_delivery(tmp_path, monkeypatch):
    cfg = load_config(home=tmp_path)
    store = Store(cfg.paths.db_path)
    xml = b"""<clientConfig version="1.1"><emailProvider id="corp.invalid">
        <incomingServer type="imap">
          <hostname>mail.corp.invalid</hostname><port>1143</port>
          <socketType>STARTTLS</socketType><authentication>password-cleartext</authentication>
          <username>%EMAILLOCALPART%</username>
        </incomingServer>
      </emailProvider></clientConfig>"""
    (tmp_path / "isp").mkdir()
    (tmp_path / "isp" / "corp.invalid.xml").write_bytes(xml)

    def no_remote_lookup(*args, **kwargs):
        raise OSError("No external network in this fixture")

    monkeypatch.setattr("onlywhen.mail.autoconfig._get_xml", no_remote_lookup)
    monkeypatch.setattr("onlywhen.mail.autoconfig.resolve", no_remote_lookup)
    expected = ImapSettings("mail.corp.invalid", 1143, "alice", "starttls")

    class Inbox(_FakeImapConn):
        def response(self, code):
            assert code == "UIDNEXT"
            return code, [b"1"]

        def shutdown(self):
            pass

    inbox = Inbox({1: _make_raw_mail("First new message", "qa@example.com", "<first@corp>", "hello")})

    def connect(settings, password, *, timeout, verify_tls=True):
        assert settings == expected and timeout > 0 and verify_tls
        if password != "fixture-password":
            raise imaplib.IMAP4.error("Invalid password")
        return inbox

    monkeypatch.setattr("onlywhen.mail.autoconfig.login_inbox", connect)
    monkeypatch.setattr("onlywhen.mail.watch.login_inbox", connect)
    server = serve_actions("127.0.0.1", 0, store, ActionTokenService(store, "token"), home=tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(suffix, **body):
        request = urllib.request.Request(
            f"{base}/api/channels/email/inboxes/{suffix}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    try:
        rejected = post("add", email="alice@corp.invalid", password="wrong")
        assert rejected["code"] == "authentication"
        assert list_email_inboxes(cfg.mail, store) == []
        added = post("add", email="alice@corp.invalid", password="fixture-password")
        entry = added["inbox"]
        assert all(entry[key] == value for key, value in expected.fields().items())
        assert "fixture-password" not in json.dumps(added)

        watcher = MailWatcher(cfg, Store(cfg.paths.db_path))
        assert watcher.poll_once(verified_only=True) == 1
        assert store.get(f"mail_watch_last_uid:{entry['id']}") == 1
        saved_again = post("add", email="alice@corp.invalid", password="fixture-password")
        assert saved_again["inbox"]["id"] == entry["id"]
        assert store.get(f"mail_watch_last_uid:{entry['id']}") == 1

        assert post("toggle", id=entry["id"], enabled=False)["ok"]
        assert MailWatcher(cfg, Store(cfg.paths.db_path)).poll_once(verified_only=True) == 0
        assert post("delete", id=entry["id"])["ok"]
        assert resolve_active_inboxes(cfg.mail, Store(cfg.paths.db_path)) == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_resolve_active_inboxes_merges_primary_and_sqlite_without_leaking_secrets(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TEST_PRIMARY_IMAP_PASS", "primary-secret")
    cfg = load_config(home=tmp_path)
    cfg = replace(
        cfg,
        mail=replace(
            cfg.mail,
            imap_host="imap.primary.test",
            imap_user="primary@example.com",
            imap_password_env="TEST_PRIMARY_IMAP_PASS",
        ),
    )
    store = Store(cfg.paths.db_path)

    store.put(
        "email_inboxes",
        [
            {
                "id": "inbox:work",
                "label": "工作邮箱",
                "email": "work@example.com",
                "imap_host": "imap.work.test",
                "imap_port": 993,
                "enabled": True,
                "has_password": True,
            },
            {
                "id": "inbox:paused",
                "label": "暂停邮箱",
                "email": "paused@example.com",
                "imap_host": "imap.paused.test",
                "imap_port": 993,
                "enabled": False,
                "has_password": True,
            },
        ],
    )
    set_inbox_secret(store, "inbox:work", "work-secret")
    set_inbox_secret(store, "inbox:paused", "paused-secret")

    public_list = list_email_inboxes(cfg.mail, store)
    assert all("password" not in item for item in public_list)

    active = resolve_active_inboxes(cfg.mail, store)
    assert [a["email"] for a in active] == ["primary@example.com", "work@example.com"]
    assert active[0]["password"] == "primary-secret"
    assert active[1]["password"] == "work-secret"

    delete_inbox_secret(store, "inbox:work")
    active_after_del = resolve_active_inboxes(cfg.mail, store)
    assert [a["email"] for a in active_after_del] == ["primary@example.com"]


def test_mail_watcher_polls_multiple_inboxes_with_isolated_watermarks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TEST_PRIMARY_IMAP_PASS", "primary-secret")
    cfg = load_config(home=tmp_path)
    cfg = replace(
        cfg,
        mail=replace(
            cfg.mail,
            imap_host="imap.primary.test",
            imap_user="primary@example.com",
            imap_password_env="TEST_PRIMARY_IMAP_PASS",
        ),
    )
    store = Store(cfg.paths.db_path)

    store.put(
        "email_inboxes",
        [
            {
                "id": "inbox:work",
                "label": "工作邮箱",
                "email": "work@example.com",
                "imap_host": "imap.work.test",
                "imap_port": 993,
                "enabled": True,
                "has_password": True,
            },
            {
                "id": "inbox:broken",
                "label": "故障邮箱",
                "email": "broken@example.com",
                "imap_host": "imap.broken.test",
                "imap_port": 993,
                "enabled": True,
                "has_password": True,
            },
        ],
    )
    set_inbox_secret(store, "inbox:work", "work-secret")
    set_inbox_secret(store, "inbox:broken", "broken-secret")

    # Seed watermarks so new UIDs are ingested immediately.
    store.put("mail_watch_last_uid", 10)
    store.put("mail_watch_last_uid:inbox:work", 100)

    conns = {
        "primary@example.com": _FakeImapConn(
            {
                10: _make_raw_mail("Old", "a@b.com", "<old@p>", "old"),
                11: _make_raw_mail("Primary New", "boss@p.com", "<new@p>", "hello primary"),
            }
        ),
        "work@example.com": _FakeImapConn(
            {
                100: _make_raw_mail("Old Work", "a@w.com", "<old@w>", "old"),
                101: _make_raw_mail("Work New", "ops@w.com", "<new@w>", "hello work"),
            }
        ),
    }

    watcher = MailWatcher(cfg, store)

    def _fake_connect_account(account: dict) -> _FakeImapConn:
        addr = account["email"]
        if addr == "broken@example.com":
            raise RuntimeError("simulated IMAP failure")
        return conns[addr]

    monkeypatch.setattr(watcher, "_connect_account", _fake_connect_account)

    added = watcher.poll_once()
    assert added == 2
    assert store.get("mail_watch_last_uid") == 11
    assert store.get("mail_watch_last_uid:inbox:work") == 101

    with store.connect() as db:
        rows = db.execute("SELECT payload FROM events").fetchall()
    accounts_seen = {json.loads(r["payload"])["account"] for r in rows}
    assert accounts_seen == {"primary@example.com", "work@example.com"}


def test_email_output_delivers_to_all_enabled_targets_and_respects_disable(tmp_path: Path) -> None:
    cfg = load_config(home=tmp_path)
    cfg = replace(
        cfg,
        mail=replace(
            cfg.mail,
            smtp_host="smtp.example.com",
            email_to="primary@example.com",
        ),
    )
    store = Store(cfg.paths.db_path)

    store.put(
        "email_targets",
        [
            {
                "id": "target:boss",
                "label": "备用邮箱",
                "email": "backup@example.com",
                "enabled": True,
            },
            {
                "id": "target:off",
                "label": "关闭邮箱",
                "email": "off@example.com",
                "enabled": False,
            },
        ],
    )

    assert [t["email"] for t in resolve_active_targets(cfg.mail, store)] == [
        "primary@example.com",
        "backup@example.com",
    ]

    transport = MemoryMailTransport()
    out = EmailOutput(transport, cfg.mail, store=store)
    assert out.is_configured() is True

    msg = OutputMessage(
        report_id=1,
        subject="Important Alert",
        body_markdown="hello",
        html_body="<p>hello</p>",
        text_body="hello",
        urgency="urgent",
        timestamp=1.0,
    )
    receipt = out.send(msg)
    assert "," in receipt
    assert [m["to"] for m in transport.sent] == ["primary@example.com", "backup@example.com"]

    # Disable all targets and delete primary -> no longer configured
    store.put(
        "email_targets",
        [
            {"id": "target:boss", "label": "备用邮箱", "email": "backup@example.com", "enabled": False},
        ],
    )
    store.put("email_deleted_target_primaries", ["primary@example.com"])
    assert out.is_configured() is False
