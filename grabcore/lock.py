"""Single-instance guard.

The download engine keeps one state file per stream and one history file. Two
processes downloading at the same time would race on the same output file and
the last writer would silently drop history entries, so every command that
downloads or installs tools takes this lock first.

The lock stores the owning PID. A lock left behind by a crashed process is
detected and taken over automatically.
"""
from __future__ import annotations

import atexit
import os
from pathlib import Path

from .util import APP_DIR


class AlreadyRunning(Exception):
    """Another grab/ograb process holds the lock."""

    def __init__(self, pid: int, path: Path) -> None:
        self.pid = pid
        self.path = path
        super().__init__(f"another instance is already running (pid {pid})")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(
            process_query_limited_information, False, pid
        )
        if not handle:
            # access denied usually means the process exists but is protected
            return ctypes.get_last_error() == 5
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _read_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def acquire(path: Path | None = None, pid: int | None = None) -> Path:
    """Take the lock, or raise AlreadyRunning with the owner's PID."""
    lock_path = Path(path) if path else APP_DIR / "grab.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    me = os.getpid() if pid is None else pid

    for _ in range(2):
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            other = _read_pid(lock_path)
            if other == me:
                return lock_path
            if other and _pid_alive(other):
                raise AlreadyRunning(other, lock_path)
            # stale lock from a crashed process - remove and retry
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(str(me))
        atexit.register(release, lock_path, me)
        return lock_path

    other = _read_pid(lock_path)
    raise AlreadyRunning(other, lock_path)


def release(path: Path | None = None, pid: int | None = None) -> None:
    """Remove the lock only if this process still owns it."""
    lock_path = Path(path) if path else APP_DIR / "grab.lock"
    me = os.getpid() if pid is None else pid
    try:
        if _read_pid(lock_path) == me:
            lock_path.unlink()
    except OSError:
        pass
