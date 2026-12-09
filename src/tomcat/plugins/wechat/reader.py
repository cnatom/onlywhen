"""Read-only WeChat 4.x (WCDB/SQLCipher4 + WAL) and plain SQLite incremental reader.

Zero third-party Python dependencies: uses `cryptography` if present, otherwise
falls back to macOS native CommonCrypto (`CCCrypt`) via ctypes.
"""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

PAGE_SIZE = 4096
RESERVE_SIZE = 80
IV_LEN = 16
WAL_FRAME_SIZE = 24 + PAGE_SIZE
HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_CC_LIB: Any = None


def _aes256_cbc_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
    """Decrypt AES-256-CBC without padding (exact 16-byte block multiples)."""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # type: ignore

        dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        return dec.update(ciphertext) + dec.finalize()
    except ImportError:
        pass

    global _CC_LIB
    if _CC_LIB is None:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        lib.CCCrypt.argtypes = [
            ctypes.c_uint32,  # op: 1 = kCCDecrypt
            ctypes.c_uint32,  # alg: 0 = kCCAlgorithmAES
            ctypes.c_uint32,  # options: 0 = CBC, no padding
            ctypes.c_void_p,  # key
            ctypes.c_size_t,  # keyLength
            ctypes.c_void_p,  # iv
            ctypes.c_void_p,  # dataIn
            ctypes.c_size_t,  # dataInLength
            ctypes.c_void_p,  # dataOut
            ctypes.c_size_t,  # dataOutAvailable
            ctypes.POINTER(ctypes.c_size_t),  # dataOutMoved
        ]
        lib.CCCrypt.restype = ctypes.c_int32
        _CC_LIB = lib

    out = ctypes.create_string_buffer(len(ciphertext))
    moved = ctypes.c_size_t(0)
    status = _CC_LIB.CCCrypt(
        1,
        0,
        0,
        key,
        len(key),
        iv,
        ciphertext,
        len(ciphertext),
        out,
        len(ciphertext),
        ctypes.byref(moved),
    )
    if status != 0:
        raise RuntimeError(f"CommonCrypto AES-256-CBC decrypt failed (status={status})")
    return out.raw[: moved.value]


def _decompress_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    data = bytes(value)
    if data[:4] == b"\x28\xb5\x2f\xfd":
        try:
            import zstandard as zstd  # type: ignore

            data = zstd.ZstdDecompressor().decompress(data)
        except Exception:
            zstd_bin = shutil.which("zstd")
            if not zstd_bin:
                return ""
            try:
                proc = subprocess.run(
                    [zstd_bin, "-d", "-c", "--no-check"],
                    input=data,
                    capture_output=True,
                    timeout=5,
                )
                if proc.returncode != 0:
                    return ""
                data = proc.stdout
            except Exception:
                return ""
    return data.decode("utf-8", "replace")


def _mac_key(enc_key: bytes, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha512", enc_key, bytes(b ^ 0x3A for b in salt), 2, 32)


def _lookup_key(salt: bytes, keymap: dict[str, str]) -> bytes | None:
    xsalt = bytes(b ^ 0x3A for b in salt).hex()
    raw_salt = salt.hex()
    enc_hex = keymap.get(xsalt) or keymap.get(raw_salt) or keymap.get(xsalt.upper()) or keymap.get(raw_salt.upper())
    if not enc_hex:
        return None
    return bytes.fromhex(enc_hex)


def normalize_key_payload(raw: Any) -> dict[str, str]:
    """Normalize supported key JSON formats into `{hex32_salt_or_xsalt: hex64_enc_key}`."""
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        # Wrapper object like {"keys": {...}} or {"keymap": {...}}
        for wrap in ("keys", "keymap", "databases"):
            if wrap in raw and isinstance(raw[wrap], (dict, list)):
                out.update(normalize_key_payload(raw[wrap]))
        for k, v in raw.items():
            ks = str(k).strip()
            if isinstance(v, str):
                vs = v.strip()
                if HEX32_RE.match(ks) and HEX64_RE.match(vs):
                    out[ks.lower()] = vs.lower()
            elif isinstance(v, dict):
                enc = str(v.get("enc_key") or v.get("key") or v.get("raw_key") or "").strip()
                salt = str(v.get("xsalt") or v.get("salt") or (ks if HEX32_RE.match(ks) else "")).strip()
                if HEX32_RE.match(salt) and HEX64_RE.match(enc):
                    out[salt.lower()] = enc.lower()
    elif isinstance(raw, list):
        for item in raw:
            out.update(normalize_key_payload(item))
    return out


def load_key_file(key_file: str | Path) -> dict[str, str]:
    p = Path(key_file).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"key file not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    keymap = normalize_key_payload(raw)
    if not keymap:
        raise ValueError("key file contains no valid 32-hex-salt -> 64-hex-key entries")
    return keymap


def import_key_file(src_path: str | Path, dest_path: Path) -> dict[str, str]:
    """Validate, normalize, and store a WeChat keymap inside the plugin's keys directory."""
    keymap = load_key_file(src_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(keymap, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(dest_path)
    return keymap


def decrypt_buffer(data: bytes, keymap: dict[str, str]) -> bytes:
    """Decrypt a 4096-byte-paged WCDB/SQLCipher4 database buffer."""
    if len(data) < PAGE_SIZE or len(data) % PAGE_SIZE:
        raise ValueError(f"invalid db size: {len(data)}")
    salt = data[:16]
    key = _lookup_key(salt, keymap)
    if key is None:
        raise KeyError(f"no key found for db salt {salt.hex()}")
    mk = _mac_key(key, salt)
    out = bytearray(len(data))
    for off in range(0, len(data), PAGE_SIZE):
        pno = off // PAGE_SIZE + 1
        page = data[off : off + PAGE_SIZE]
        ct = page[16 : 16 + 4000] if pno == 1 else page[: PAGE_SIZE - RESERVE_SIZE]
        iv = page[PAGE_SIZE - RESERVE_SIZE : PAGE_SIZE - RESERVE_SIZE + IV_LEN]
        tag = page[PAGE_SIZE - 64 : PAGE_SIZE]
        want = hmac.new(mk, ct + iv + struct.pack("<I", pno), hashlib.sha512).digest()
        if not hmac.compare_digest(want, tag):
            raise ValueError(f"HMAC mismatch on page {pno}")
        pt = _aes256_cbc_decrypt(key, iv, ct)
        out[off : off + PAGE_SIZE] = (b"SQLite format 3\x00" if pno == 1 else b"") + pt + b"\x00" * RESERVE_SIZE
    return bytes(out)


def wal_replay_tail(plain: bytes, raw_salt: bytes, wal: bytes, keymap: dict[str, str]) -> bytes | None:
    """Replay only the newest committed WAL transaction on top of `plain`."""
    if len(wal) < 32 + WAL_FRAME_SIZE:
        return None
    key = _lookup_key(raw_salt, keymap)
    if key is None:
        return None
    mk = _mac_key(key, raw_salt)
    max_pages = len(plain) // PAGE_SIZE
    frames: list[tuple[int, int, bytes]] = []
    for off in range(32, len(wal) - WAL_FRAME_SIZE + 1, WAL_FRAME_SIZE):
        pno = int.from_bytes(wal[off : off + 4], "big")
        dbsize = int.from_bytes(wal[off + 4 : off + 8], "big")
        if not 0 < pno <= max_pages:
            break
        page = wal[off + 24 : off + 24 + PAGE_SIZE]
        ct = page[16 : 16 + 4000] if pno == 1 else page[: PAGE_SIZE - RESERVE_SIZE]
        iv = page[PAGE_SIZE - RESERVE_SIZE : PAGE_SIZE - RESERVE_SIZE + IV_LEN]
        tag = page[PAGE_SIZE - 64 : PAGE_SIZE]
        want = hmac.new(mk, ct + iv + struct.pack("<I", pno), hashlib.sha512).digest()
        if not hmac.compare_digest(want, tag):
            break
        pt = _aes256_cbc_decrypt(key, iv, ct)
        frames.append((pno, dbsize, (b"SQLite format 3\x00" if pno == 1 else b"") + pt + b"\x00" * RESERVE_SIZE))
    commits = [i for i, f in enumerate(frames) if f[1]]
    if not commits:
        return None
    last = commits[-1]
    start = commits[-2] + 1 if len(commits) > 1 else 0
    if last < start:
        return None
    out = bytearray(plain)
    for pno, _dbsize, page in frames[start : last + 1]:
        off = (pno - 1) * PAGE_SIZE
        out[off : off + PAGE_SIZE] = page
    return bytes(out)


def _quick_check(path: Path) -> bool:
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = con.execute("PRAGMA quick_check").fetchone()
            return bool(row and row[0] == "ok")
        finally:
            con.close()
    except Exception:
        return False


def _snapshot_encrypted_db(src: Path, keymap: dict[str, str], tmpdir: Path) -> Path:
    last_err: Exception | None = None
    data = b""
    plain = b""
    for attempt in range(3):
        try:
            data = src.read_bytes()
            plain = decrypt_buffer(data, keymap)
            last_err = None
            break
        except Exception as exc:
            last_err = exc
            time.sleep(0.25 * (attempt + 1))
    if last_err is not None:
        raise RuntimeError(f"decrypt {src.name} failed: {last_err}") from last_err

    dst = tmpdir / f"{src.stem}.plain.db"
    dst.write_bytes(plain)
    wal = src.with_name(src.name + "-wal")
    if wal.is_file():
        try:
            replayed = wal_replay_tail(plain, data[:16], wal.read_bytes(), keymap)
            if replayed is not None:
                cand = tmpdir / f"{src.stem}.wal.db"
                cand.write_bytes(replayed)
                if _quick_check(cand):
                    return cand
        except Exception:
            pass
    return dst


def find_self_wxid(account_dir: Path) -> str:
    m = re.match(r"^(wxid_[0-9A-Za-z]+)", account_dir.name)
    return m.group(1) if m else account_dir.name


def resolve_db_storage(db_dir: str | Path) -> tuple[Path, Path, list[Path], str]:
    """Return `(account_dir, contact_db, message_dbs, self_wxid)` from an account dir or db_storage dir."""
    root = Path(db_dir).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"WeChat db directory not found: {root}")
    if (root / "db_storage" / "message").is_dir():
        acct_dir = root
        storage = root / "db_storage"
    elif (root / "message").is_dir() and root.name == "db_storage":
        acct_dir = root.parent
        storage = root
    else:
        raise FileNotFoundError(f"Not a WeChat 4.x account/db_storage directory: {root}")
    contact_db = storage / "contact" / "contact.db"
    msg_dir = storage / "message"
    msg_dbs = sorted(
        p for p in msg_dir.glob("message_*.db") if re.fullmatch(r"message_\d+\.db", p.name)
    )
    if not contact_db.is_file():
        raise FileNotFoundError(f"contact.db not found under {storage}")
    if not msg_dbs:
        raise FileNotFoundError(f"no message_*.db shards found under {msg_dir}")
    return acct_dir, contact_db, msg_dbs, find_self_wxid(acct_dir)


def discover_wechat_account_dirs(wechat_dirs: list[str]) -> list[dict[str, Any]]:
    """Find concrete `wxid_*` account directories inside standard WeChat data directories."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in wechat_dirs:
        root = Path(base).expanduser()
        if not root.is_dir():
            continue
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            msg_dir = child / "db_storage" / "message"
            if not msg_dir.is_dir():
                continue
            shards = sorted(
                p for p in msg_dir.glob("message_*.db") if re.fullmatch(r"message_\d+\.db", p.name)
            )
            if not shards:
                continue
            resolved = str(child.resolve())
            if resolved in seen:
                continue
            seen.add(resolved)
            mtime = max((p.stat().st_mtime for p in shards), default=0.0)
            found.append(
                {
                    "wxid": find_self_wxid(child),
                    "dir_name": child.name,
                    "db_dir": resolved,
                    "shards": [p.name for p in shards],
                    "last_modified": mtime,
                }
            )
    found.sort(key=lambda x: x["last_modified"], reverse=True)
    return found


def _load_contacts(contact_plain_db: Path) -> dict[str, str]:
    contacts: dict[str, str] = {}
    con = sqlite3.connect(f"file:{contact_plain_db}?mode=ro", uri=True)
    try:
        for username, remark, nick in con.execute("SELECT username, remark, nick_name FROM contact"):
            name = (remark or nick or username or "").strip()
            if username and name:
                contacts[str(username)] = name
    finally:
        con.close()
    return contacts


def probe_wechat_source(*, db_dir: str = "", key_file: str = "", db_path: str = "") -> dict[str, Any]:
    """Read-only verification of a WeChat source without mutating any cursors or emitting messages."""
    if db_dir and key_file:
        try:
            keymap = load_key_file(key_file)
            _acct_dir, contact_db, msg_dbs, self_wxid = resolve_db_storage(db_dir)
            with tempfile.TemporaryDirectory(prefix="owhen-wx-probe-") as td:
                tmpdir = Path(td)
                c_plain = _snapshot_encrypted_db(contact_db, keymap, tmpdir)
                contacts = _load_contacts(c_plain)
                checked_shards: list[str] = []
                for shard in msg_dbs:
                    m_plain = _snapshot_encrypted_db(shard, keymap, tmpdir)
                    if not _quick_check(m_plain):
                        raise RuntimeError(f"quick_check failed for {shard.name}")
                    checked_shards.append(shard.stem)
            return {
                "ok": True,
                "mode": "sqlcipher4",
                "self_wxid": self_wxid,
                "contacts_count": len(contacts),
                "shards": checked_shards,
                "error": "",
            }
        except Exception as exc:
            return {"ok": False, "mode": "sqlcipher4", "error": str(exc)}

    if db_path:
        p = Path(db_path).expanduser()
        if not p.is_file():
            return {"ok": False, "mode": "sqlite", "error": f"db_path not found: {p}"}
        try:
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            try:
                row = con.execute("SELECT count(*) FROM messages").fetchone()
                cnt = int(row[0]) if row else 0
            finally:
                con.close()
            return {"ok": True, "mode": "sqlite", "messages_count": cnt, "error": ""}
        except Exception as exc:
            return {"ok": False, "mode": "sqlite", "error": str(exc)}

    return {"ok": False, "mode": "none", "error": "no local db_dir+key_file or db_path configured"}


def _init_shard_cursors(plain_dbs: dict[str, Path]) -> dict[str, int]:
    cursors: dict[str, int] = {}
    for shard_name, db_path in plain_dbs.items():
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            name2id = {
                str(r[0]): int(r[1])
                for r in con.execute("SELECT user_name, rowid FROM Name2Id")
                if r[0]
            }
            md5_to_user = {"Msg_" + hashlib.md5(u.encode()).hexdigest(): u for u in name2id}
            tables = [
                r[0]
                for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
                if r[0] in md5_to_user
            ]
            for table in tables:
                chat_user = md5_to_user[table]
                try:
                    row = con.execute(f"SELECT max(local_id) FROM {table}").fetchone()
                    if row and row[0] is not None:
                        cursors[f"{shard_name}:{chat_user}"] = int(row[0])
                except sqlite3.Error:
                    continue
        finally:
            con.close()
    return cursors


def _scan_shard(
    shard_name: str,
    plain_db: Path,
    self_wxid: str,
    contacts: dict[str, str],
    cursors: dict[str, int],
    floor_ts: float,
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    con = sqlite3.connect(f"file:{plain_db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute("SELECT rowid FROM Name2Id WHERE user_name = ?", (self_wxid,)).fetchone()
        self_rid = int(row[0]) if row else 0
        name2id = {
            str(r[0]): int(r[1])
            for r in con.execute("SELECT user_name, rowid FROM Name2Id")
            if r[0]
        }
        md5_to_user = {"Msg_" + hashlib.md5(u.encode()).hexdigest(): u for u in name2id}
        tables = [
            r[0]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if r[0] in md5_to_user
        ]
        for table in tables:
            chat_user = md5_to_user[table]
            chat_key = f"{shard_name}:{chat_user}"
            cursor = int(cursors.get(chat_key, 0))
            try:
                max_row = con.execute(f"SELECT max(local_id) FROM {table}").fetchone()
                if max_row and max_row[0] is not None and int(max_row[0]) < cursor:
                    cursor = 0
                rows = con.execute(
                    f"SELECT local_id, create_time, real_sender_id, local_type, message_content "
                    f"FROM {table} WHERE local_id > ? AND create_time >= ? ORDER BY local_id LIMIT 200",
                    (cursor, int(floor_ts)),
                ).fetchall()
            except sqlite3.Error:
                continue
            if not rows:
                continue
            chat_name = contacts.get(chat_user) or chat_user
            is_group = chat_user.endswith("@chatroom")
            for r in rows:
                lid = int(r["local_id"])
                if lid > cursor:
                    cursor = lid
                    cursors[chat_key] = lid
                if int(r["local_type"] or 0) != 1:
                    continue
                text = _decompress_text(r["message_content"]).strip()
                if not text:
                    continue
                is_self = int(r["real_sender_id"] or 0) == self_rid
                sender = "我" if is_self else chat_name
                if is_group and not is_self:
                    prefix, sep, rest = text.partition(":\n")
                    if sep and prefix and len(prefix) < 120:
                        sender_user = prefix.strip()
                        sender = contacts.get(sender_user, sender_user)
                        text = rest.strip()
                        if not text:
                            continue
                messages.append(
                    {
                        "chat": chat_name,
                        "sender": sender,
                        "text": text,
                        "is_self": is_self,
                        "ts": float(r["create_time"] or 0),
                    }
                )
    finally:
        con.close()
    messages.sort(key=lambda m: m["ts"])
    return messages


class WeChatSourceScanner:
    """Per-account incremental scanner holding mtime & cursor state in memory + state file."""

    def __init__(self, *, account_id: str, db_dir: str, key_file: str, state_file: Path) -> None:
        self.account_id = account_id
        self.db_dir = db_dir
        self.key_file = key_file
        self.state_file = state_file
        self._tracked_mtimes: dict[str, tuple[float, float]] = {}
        self._contact_mtime: float = 0.0
        self._contacts: dict[str, str] = {}
        self._last_scan: float = 0.0

    def _load_state(self) -> dict[str, Any]:
        if self.state_file.is_file():
            try:
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.state_file)

    def poll(self) -> list[dict[str, Any]]:
        """Poll for new text messages. Returns [] on initial cursor initialization (no backfill)."""
        keymap = load_key_file(self.key_file)
        _acct_dir, contact_db, msg_dbs, self_wxid = resolve_db_storage(self.db_dir)

        changed = False
        for p in msg_dbs:
            wal = p.with_name(p.name + "-wal")
            cur = (p.stat().st_mtime, wal.stat().st_mtime if wal.is_file() else 0.0)
            if self._tracked_mtimes.get(str(p)) != cur:
                self._tracked_mtimes[str(p)] = cur
                changed = True

        c_mtime = contact_db.stat().st_mtime
        contact_changed = c_mtime != self._contact_mtime or not self._contacts

        now = time.time()
        state = self._load_state()
        fresh = not state or state.get("wxid") != self_wxid or not isinstance(state.get("cursors"), dict)
        if not fresh and not changed and not contact_changed and (now - self._last_scan) < 60.0:
            return []

        with tempfile.TemporaryDirectory(prefix="owhen-wx-poll-") as td:
            tmpdir = Path(td)
            if contact_changed:
                c_plain = _snapshot_encrypted_db(contact_db, keymap, tmpdir)
                self._contacts = _load_contacts(c_plain)
                self._contact_mtime = c_mtime

            plain_dbs = {p.stem: _snapshot_encrypted_db(p, keymap, tmpdir) for p in msg_dbs}
            if fresh:
                cursors = _init_shard_cursors(plain_dbs)
                self._save_state(
                    {
                        "wxid": self_wxid,
                        "account": self.account_id,
                        "floor_ts": now - 15.0,
                        "cursors": cursors,
                    }
                )
                self._last_scan = now
                return []

            cursors = {str(k): int(v) for k, v in state["cursors"].items()}
            floor_ts = float(state.get("floor_ts") or (now - 15.0))
            out: list[dict[str, Any]] = []
            for shard_name, plain_db in plain_dbs.items():
                out.extend(_scan_shard(shard_name, plain_db, self_wxid, self._contacts, cursors, floor_ts))
            state["cursors"] = cursors
            self._save_state(state)
            self._last_scan = now
            return out
