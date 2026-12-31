"""grab doctor - local diagnostics for bug reports. No network calls."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, state
from .lock import _pid_alive
from .ui import BOLD, DIM, GREEN, YELLOW, color
from .util import APP_DIR, CONFIG_PATH, human_size, load_config, tool_path


def _tool_version(name: str, exe: str | None) -> str:
    if not exe:
        return ""
    args = ["--version"] if name == "yt-dlp" else ["-version"]
    try:
        proc = subprocess.run(
            [exe, *args],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return "?"
    text = (proc.stdout or proc.stderr or "").strip()
    if not text:
        return "?"
    first = text.splitlines()[0]
    if name == "ffmpeg":
        parts = first.split()
        if len(parts) >= 3 and parts[0] == "ffmpeg":
            return parts[2]
    return first


def _existing_dir(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _lock_state() -> tuple[bool, int]:
    lock_path = APP_DIR / "grab.lock"
    try:
        pid = int(lock_path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False, 0
    return bool(pid and _pid_alive(pid)), pid


def collect() -> dict:
    cfg = load_config()
    dest = Path(str(cfg.get("dest") or Path.home()))
    ytdlp = tool_path("yt-dlp")
    ffmpeg = tool_path("ffmpeg")

    history = state.load_history()
    unfinished = [
        entry
        for entry in history
        if entry.get("status") in ("downloading", "incomplete", "error")
    ]
    errors = [entry for entry in history if entry.get("status") == "error"]

    free = None
    try:
        free = shutil.disk_usage(_existing_dir(dest)).free
    except OSError:
        pass

    held, pid = _lock_state()
    return {
        "version": __version__,
        "os": f"{sys.platform}  {sys.version.split()[0]}",
        "python": f"{sys.version.split()[0]}  {sys.executable}",
        "yt-dlp": {"path": ytdlp, "version": _tool_version("yt-dlp", ytdlp)},
        "ffmpeg": {"path": ffmpeg, "version": _tool_version("ffmpeg", ffmpeg)},
        "config": str(CONFIG_PATH),
        "dest": {"path": str(dest), "exists": dest.exists(), "free": free},
        "history": {
            "total": len(history),
            "unfinished": len(unfinished),
            "errors": errors[-3:],
            "error_count": len(errors),
        },
        "lock": {"held": held, "pid": pid},
    }


def run_doctor(json_mode: bool = False) -> None:
    data = collect()
    if json_mode:
        print(json.dumps(data, indent=2, default=str))
        return
    print(color(f"\n  grab {data['version']}  doctor", BOLD))
    print(f"  {'os':<9}{data['os']}")
    print(f"  {'python':<9}{data['python']}")

    for name in ("yt-dlp", "ffmpeg"):
        item = data[name]
        if item["path"]:
            version = item["version"] or "?"
            print(f"  {name:<9}{version:<22} {item['path']}")
        else:
            print(f"  {name:<9}" + color("not found - run: grab setup", YELLOW))

    print(f"  {'config':<9}{data['config']}")
    dest = data["dest"]
    line = dest["path"]
    if not dest["exists"]:
        line += "  (missing - created on first download)"
    elif dest["free"] is not None:
        line += f"  ({human_size(dest['free'])} free)"
    print(f"  {'dest':<9}{line}")

    history = data["history"]
    print(
        f"  {'history':<9}{history['total']} entries, "
        f"{history['unfinished']} unfinished, "
        f"{history['error_count']} error(s)"
    )

    lock = data["lock"]
    if lock["held"]:
        print(f"  {'lock':<9}" + color(f"held by pid {lock['pid']}", YELLOW))
    else:
        print(f"  {'lock':<9}" + color("free", GREEN))

    for entry in history["errors"]:
        when = entry.get("updated") or entry.get("created") or 0
        date = time.strftime("%d %b %Y %H:%M", time.localtime(when))
        title = (entry.get("title") or entry.get("url") or "")[:40]
        message = (entry.get("error") or "no error text").splitlines()[0][:100]
        print(f"  {'error':<9}{date}  {entry.get('id', '')}  {title}")
        print(f"  {'':<9}{message}")

    print(
        color(
            "\n  no network calls were made - paste this output into a bug report.",
            DIM,
        )
    )
    print()
