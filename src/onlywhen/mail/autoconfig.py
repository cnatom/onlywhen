"""Thunderbird-style configuration discovery for IMAP inboxes."""

from __future__ import annotations

import http.client
import imaplib
import re
import ssl
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from dns.exception import DNSException
from dns.resolver import resolve
from tldextract import TLDExtract

from onlywhen.mail.imap import ImapSettings, login_inbox, open_imap, public_socket
from onlywhen.presets import MAIL_PRESETS

_SUFFIX = TLDExtract(suffix_list_urls=(), cache_dir=None)
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_XML_LIMIT = 128 * 1024
_XML_PATH = "/mail/config-v1.1.xml"
_LOOKUP_ERRORS = (ValueError, OSError, ET.ParseError, http.client.HTTPException, imaplib.IMAP4.error)
_PRESET_DOMAINS = {
    "icloud": ("icloud.com", "me.com", "mac.com"),
    "qq": ("qq.com", "foxmail.com"),
    "163": ("163.com", "126.com", "yeah.net"),
    "gmail": ("gmail.com", "googlemail.com"),
    "outlook": ("outlook.com", "hotmail.com", "live.com", "msn.com"),
}


class InboxSetupError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _hostname(value: str) -> str:
    host = value.strip().removesuffix(".").encode("idna").decode("ascii").lower()
    if len(host) > 253 or not all(_HOST_LABEL.fullmatch(part) for part in host.split(".")):
        raise ValueError("Invalid mail hostname")
    return host


def _valid_username(username: str) -> bool:
    return bool(username) and len(username) <= 512 and not any(char in username for char in "\r\n\0")


def _imap_from_xml(data: bytes, email: str, *, public_only: bool) -> list[ImapSettings]:
    text = data.decode("utf-8-sig")
    if len(data) > _XML_LIMIT or "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("Invalid mail configuration XML")
    root = ET.fromstring(text)
    if root.tag != "clientConfig":
        raise ValueError("Invalid mail configuration root")
    user, _, domain = email.rpartition("@")
    replacements = {"EMAILADDRESS": email, "EMAILLOCALPART": user, "EMAILDOMAIN": domain}

    def populate(value: str) -> str:
        return re.sub(r"%([A-Z]+)%", lambda match: replacements[match[1]], value.strip())

    configs = []
    oauth_only = False
    for entry in root.findall("emailProvider/incomingServer"):
        if entry.get("type") != "imap":
            continue
        try:
            host = _hostname(populate(entry.findtext("hostname", "")))
            username = populate(entry.findtext("username", ""))
            port = int(entry.findtext("port", ""))
            security = {"SSL": "tls", "STARTTLS": "starttls"}[entry.findtext("socketType", "").strip().upper()]
        except (KeyError, ValueError):
            continue
        if not _valid_username(username) or not 1 <= port <= 65535:
            continue
        auth_list = [element.text or "" for element in entry.findall("authentication")]
        for auth in auth_list:
            if auth.strip().lower() == "oauth2":
                oauth_only = True
            elif auth.strip() == "password-cleartext":
                configs.append(ImapSettings(host, port, username, security, "password", public_only))
            elif auth.strip() == "password-encrypted":
                configs.append(ImapSettings(host, port, username, security, "cram-md5", public_only))
    if not configs and oauth_only:
        raise InboxSetupError("unsupported_auth", "这个邮箱要求网页登录授权，暂时无法用密码添加")
    return configs


class _PublicHttps(http.client.HTTPSConnection):
    def connect(self) -> None:
        sock = public_socket(self.host, self.port, self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def _get_xml(host: str, path: str) -> bytes:
    target = f"https://{host}{path}"
    for _ in range(3):
        url = urlsplit(target)
        if url.scheme != "https" or url.username or url.password or url.port not in (None, 443):
            break
        hostname = _hostname(url.hostname or "")
        query = url.query if hostname == host else urlencode([
            (key, value) for key, value in parse_qsl(url.query) if key.lower() != "emailaddress"
        ])
        request_path = urlunsplit(("", "", url.path or "/", query, ""))
        connection = _PublicHttps(hostname, timeout=2.0, context=ssl.create_default_context())
        try:
            connection.request("GET", request_path, headers={"Accept": "application/xml,text/xml"})
            with connection.getresponse() as response:
                if response.status == 200:
                    return response.read(_XML_LIMIT + 1)
                location = response.getheader("Location")
                if response.status not in (301, 302, 303, 307, 308) or not location:
                    break
                target = urljoin(target, location)
        finally:
            connection.close()
    raise ValueError("No mail configuration at endpoint")


def _from_provider(domain: str, email: str, *, well_known: bool = False, send_address: bool = True) -> list[ImapSettings]:
    host = domain if well_known else f"autoconfig.{domain}"
    path = "/.well-known/autoconfig" + _XML_PATH if well_known else _XML_PATH
    if send_address:
        path += "?" + urlencode({"emailaddress": email})
    return _imap_from_xml(_get_xml(host, path), email, public_only=True)


def _from_ispdb(domain: str, email: str) -> list[ImapSettings]:
    return _imap_from_xml(_get_xml("autoconfig.thunderbird.net", f"/v1.1/{domain}"), email, public_only=True)


def _first_config(
    lookups: list[Callable[[], list[ImapSettings]]], *, timeout: float
) -> list[ImapSettings]:
    """Start together and adopt the first successful result in priority order."""
    deadline = time.monotonic() + timeout
    pool = ThreadPoolExecutor(max_workers=len(lookups), thread_name_prefix="mail-config")
    pending = [pool.submit(lookup) for lookup in lookups]
    unsupported = None
    try:
        for result in pending:
            try:
                configs = result.result(timeout=max(0, deadline - time.monotonic()))
            except InboxSetupError as exc:
                unsupported = unsupported or exc
            except _LOOKUP_ERRORS + (DNSException,):
                continue
            else:
                if configs:
                    return configs
        if unsupported:
            raise unsupported
        return []
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _from_mx(domain: str, email: str) -> list[ImapSettings]:
    answers = resolve(domain + ".", "MX", lifetime=1.5)
    exchange = _hostname(str(min(answers, key=lambda record: record.preference).exchange))
    base = _SUFFIX(exchange).top_domain_under_public_suffix
    if not base or base == domain:
        return []
    parent = exchange.partition(".")[2]
    domains = dict.fromkeys(item for item in (parent, base) if item and item != domain and item.endswith(base))
    lookups = []
    for item in domains:
        lookups.extend([
            lambda item=item: _from_provider(item, email, send_address=False),
            lambda item=item: _from_ispdb(item, email),
        ])
    return _first_config(lookups, timeout=2.0)


def _probe_imap(settings: ImapSettings) -> list[ImapSettings]:
    with open_imap(settings, timeout=2.0) as conn:
        if not {"IMAP4", "IMAP4REV1", "IMAP4REV2"}.intersection(conn.capabilities):
            return []
        if "LOGINDISABLED" in conn.capabilities and "AUTH=PLAIN" not in conn.capabilities:
            if "AUTH=CRAM-MD5" in conn.capabilities:
                return [ImapSettings(
                    settings.imap_host, settings.imap_port, settings.imap_user,
                    settings.imap_security, "cram-md5", True
                )]
            if {"AUTH=XOAUTH2", "AUTH=OAUTHBEARER"}.intersection(conn.capabilities):
                raise InboxSetupError("unsupported_auth", "这个邮箱要求网页登录授权，暂时无法用密码添加")
            return []
        return [settings]


def discover_imap(email: str, *, home: Path | None) -> list[ImapSettings]:
    domain = _hostname(email.rpartition("@")[2])

    def from_disk() -> list[ImapSettings]:
        if home is None:
            return []
        with (home / "isp" / f"{domain}.xml").open("rb") as xml:
            return _imap_from_xml(xml.read(_XML_LIMIT + 1), email, public_only=False)

    preset = next((key for key, domains in _PRESET_DOMAINS.items() if domain in domains), "")
    preset_info = MAIL_PRESETS.get(preset, {})
    # Existing providers may also accept app passwords even when ISPDB prefers OAuth.
    preset_host = preset_info.get("imap_host")
    try:
        configs = _first_config([
            from_disk,
            lambda: _from_provider(domain, email),
            lambda: _from_provider(domain, email, well_known=True),
            lambda: _from_ispdb(domain, email),
            lambda: _from_mx(domain, email),
        ], timeout=4.0)
    except InboxSetupError:
        if not preset_host or preset == "outlook":
            raise
        configs = []
    if configs:
        return configs
    if preset == "outlook":
        raise InboxSetupError("unsupported_auth", "这个邮箱要求网页登录授权，暂时无法用密码添加")
    if preset_host:
        return [ImapSettings(preset_host, int(preset_info["imap_port"]), email, imap_public_only=True)]

    candidates = [
        ImapSettings(host, port, email, security, imap_public_only=True)
        for security, port in (("tls", 993), ("starttls", 143))
        for host in (f"imap.{domain}", f"mail.{domain}", domain)
    ]
    guessed = _first_config(
        [lambda settings=settings: _probe_imap(settings) for settings in candidates], timeout=4.0
    )
    return guessed + [replace(config, imap_user=email.rpartition("@")[0]) for config in guessed]


def verify_inbox_setup(body: dict, *, home: Path | None) -> tuple[ImapSettings, int]:
    email = str(body.get("email", "")).strip()
    password = body.get("password")
    if not isinstance(password, str) or not password or len(password) > 1024 or any(c in password for c in "\r\n\0"):
        raise InboxSetupError("password", "请填写邮箱密码或授权码")
    manual_host = str(body.get("imap_host") or "").strip()
    try:
        if body.get("manual"):
            host = _hostname(manual_host)
            port = int(body.get("imap_port") or 0)
            mode = body.get("imap_security")
            user = str(body.get("imap_user") or email).strip()
            if not 1 <= port <= 65535 or mode not in ("tls", "starttls") or not _valid_username(user):
                raise ValueError("Invalid manual IMAP settings")
            candidates = [ImapSettings(host, port, user, mode)]
        else:
            candidates = discover_imap(email, home=home)
    except InboxSetupError:
        raise
    except ValueError as exc:
        raise InboxSetupError("invalid_settings", "请检查邮箱地址或手动设置") from exc
    if not candidates:
        raise InboxSetupError("no_config", "未找到收件设置，可以手动设置")

    def verify() -> tuple[ImapSettings, int]:
        # Authenticate against only one server. Alternatives on that same server
        # are useful when the service publishes multiple encrypted transports.
        first_host = candidates[0].imap_host
        rejected_login = False
        for config in candidates[:3]:
            if config.imap_host != first_host:
                continue
            try:
                conn = login_inbox(config, password, timeout=2.5)
            except imaplib.IMAP4.abort:
                continue
            except imaplib.IMAP4.error:
                rejected_login = True
                continue
            except OSError:
                continue
            try:
                _, values = conn.response("UIDNEXT")
                if values and values[0] and values[0].isdigit():
                    return config, max(0, int(values[0]) - 1)
                status, values = conn.uid("search", None, "ALL")
                if status != "OK":
                    raise InboxSetupError("connection", "无法读取收件箱，请检查邮箱设置")
                uids = (values[0] or b"").split() if values else []
                return config, max((int(uid) for uid in uids if uid.isdigit()), default=0)
            except (imaplib.IMAP4.error, OSError) as exc:
                raise InboxSetupError("connection", "无法读取收件箱，请检查邮箱设置") from exc
            finally:
                with suppress(imaplib.IMAP4.error, OSError):
                    conn.shutdown()
        if rejected_login:
            raise InboxSetupError("authentication", "邮箱登录失败，请检查密码或授权码")
        raise InboxSetupError("connection", "无法连接收件箱，请检查网络或手动设置")

    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mail-login")
    try:
        return pool.submit(verify).result(timeout=5.0)
    except TimeoutError as exc:
        raise InboxSetupError("connection", "连接收件箱超时，请重试或手动设置") from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
