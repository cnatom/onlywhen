"""Shared IMAP connection and authentication for setup and inbox polling."""

from __future__ import annotations

import imaplib
import ipaddress
import socket
import ssl
import time
from contextlib import suppress
from dataclasses import asdict, dataclass
from typing import Any


def public_socket(host: str, port: int, timeout: float) -> socket.socket:
    """Connect to a checked address directly, keeping the hostname for TLS."""
    deadline = time.monotonic() + timeout
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    error: OSError = OSError("No public address for mail discovery")
    for family, kind, proto, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast:
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Mail connection timed out")
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(remaining)
            sock.connect(address)
            return sock
        except OSError as exc:
            sock.close()
            error = exc
    raise error


@dataclass(frozen=True)
class ImapSettings:
    imap_host: str
    imap_port: int
    imap_user: str
    imap_security: str = "tls"
    imap_auth: str = "password"
    imap_public_only: bool = False

    @classmethod
    def from_account(cls, account: dict[str, Any]) -> ImapSettings:
        return cls(
            str(account.get("imap_host") or ""),
            int(account.get("imap_port") or 993),
            str(account.get("imap_user") or account.get("email") or ""),
            str(account.get("imap_security") or "tls"),
            str(account.get("imap_auth") or "password"),
            bool(account.get("imap_public_only")),
        )

    def fields(self) -> dict[str, Any]:
        return asdict(self)


class _ImapConnection(imaplib.IMAP4):
    def __init__(self, settings: ImapSettings, timeout: float, verify_tls: bool):
        self.settings = settings
        self.tls = ssl.create_default_context() if verify_tls else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        if not verify_tls:
            self.tls.check_hostname = False
            self.tls.verify_mode = ssl.CERT_NONE
        super().__init__(settings.imap_host, settings.imap_port, timeout)

    def _create_socket(self, timeout: float) -> socket.socket:
        if self.settings.imap_public_only:
            sock = public_socket(self.host, self.port, timeout)
        else:
            sock = super()._create_socket(timeout)
        if self.settings.imap_security == "tls":
            try:
                return self.tls.wrap_socket(sock, server_hostname=self.host)
            except BaseException:
                sock.close()
                raise
        return sock


def open_imap(settings: ImapSettings, *, timeout: float, verify_tls: bool = True) -> imaplib.IMAP4:
    if settings.imap_security not in ("tls", "starttls"):
        raise ValueError("Unsupported IMAP encryption")
    conn = _ImapConnection(settings, timeout, verify_tls)
    if settings.imap_security == "starttls":
        try:
            conn.starttls(ssl_context=conn.tls)
        except BaseException:
            conn.shutdown()
            raise
    return conn


def login_inbox(
    settings: ImapSettings, password: str, *, timeout: float, verify_tls: bool = True
) -> imaplib.IMAP4:
    conn = open_imap(settings, timeout=timeout, verify_tls=verify_tls)
    try:
        if settings.imap_auth == "cram-md5":
            conn.login_cram_md5(settings.imap_user, password)
        elif "LOGINDISABLED" in conn.capabilities and "AUTH=PLAIN" in conn.capabilities:
            conn.authenticate("PLAIN", lambda _: f"\0{settings.imap_user}\0{password}".encode())
        else:
            conn.login(settings.imap_user, password)
        status, _ = conn.select("INBOX", readonly=True)
        if status != "OK":
            raise imaplib.IMAP4.error("INBOX unavailable")
        return conn
    except BaseException:
        with suppress(OSError, imaplib.IMAP4.error):
            conn.shutdown()
        raise
