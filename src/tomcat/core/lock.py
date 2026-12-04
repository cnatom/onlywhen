"""Cross-platform locking primitives for single-instance runs and Dream cycles."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class ProcessLock:
    """Non-blocking advisory file lock (msvcrt on Windows, fcntl on POSIX)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def acquire(self) -> Iterator[bool]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        locked = False
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                except OSError:
                    locked = False
            else:
                import fcntl

                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                except OSError:
                    locked = False
            yield locked
        finally:
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt

                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            handle.close()


class StalePidLock:
    """Exclusive O_CREAT|O_EXCL PID lock with automatic stale-lock recovery."""

    def __init__(self, path: Path, stale_sec: int = 1800) -> None:
        self.path = path
        self.stale_sec = stale_sec

    def is_stale(self, now: float | None = None) -> bool:
        if not self.path.exists():
            return False
        ref = time.time() if now is None else now
        return (ref - self.path.stat().st_mtime) > self.stale_sec

    def is_held(self, now: float | None = None) -> bool:
        return self.path.exists() and not self.is_stale(now=now)

    def try_acquire(self, now: float | None = None) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.is_stale(now=now):
            try:
                self.path.unlink()
            except OSError:
                pass
        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        return True

    def release(self) -> None:
        try:
            if self.path.exists():
                self.path.unlink()
        except OSError:
            pass
