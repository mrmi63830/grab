"""Startup check for a newer yt-dlp.

One request per week at most, cached in `%LOCALAPPDATA%\\grab\\update-check.json`.
The check never raises: offline, rate-limited or slow networks just mean no
message. The hint is only printed, never installed automatically.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request

from .engine import build_opener
from .ui import DIM, YELLOW, color
from .util import APP_DIR, load_config, tool_path

CHECK_INTERVAL = 7 * 24 * 3600
CACHE_PATH = APP_DIR / "update-check.json"
LATEST_URL = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"


def installed_version() -> str:
    exe = tool_path("yt-dlp")
    if not exe:
        return ""
    try:
        proc = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    lines = (proc.stdout or "").strip().splitlines()
    return lines[0].strip() if lines else ""


def latest_release(proxy: str | None = None) -> str:
    req = urllib.request.Request(
        LATEST_URL,
        headers={
            "User-Agent": "grab-update-check",
            "Accept": "application/vnd.github+json",
        },
    )
    with build_opener(proxy).open(req, timeout=4) as resp:
        data = json.load(resp)
    tag = str(data.get("tag_name") or "").strip()
    return tag[1:] if tag[:1] in ("v", "V") else tag


def _read_cache(path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_cache(path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _version_key(version: str) -> tuple:
    parts = []
    for chunk in version.replace("-", ".").split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    if not latest or not current:
        return False
    a, b = _version_key(latest), _version_key(current)
    return bool(a and b and a > b)


def cached_latest(
    now: float | None = None,
    proxy: str | None = None,
    cache_path=None,
) -> str:
    """Latest known yt-dlp version; asks GitHub at most once per week."""
    path = cache_path or CACHE_PATH
    now = time.time() if now is None else now
    cache = _read_cache(path)
    checked = float(cache.get("checked") or 0)
    if checked and now - checked < CHECK_INTERVAL:
        return str(cache.get("latest") or "")
    try:
        latest = latest_release(proxy)
    except Exception:
        latest = ""
    if latest:
        _write_cache(path, {"checked": now, "latest": latest})
    else:
        # remember the attempt so an offline machine does not wait every start
        _write_cache(path, {"checked": now, "latest": cache.get("latest") or ""})
        latest = str(cache.get("latest") or "")
    return latest


def maybe_notify(proxy: str | None = None) -> str | None:
    """Print a one-line hint when a newer yt-dlp exists. Returns it."""
    cfg = load_config()
    if not cfg.get("check_updates", True):
        return None
    if not sys.stdin.isatty():
        return None
    current = installed_version()
    if not current:
        return None
    latest = cached_latest(proxy=proxy)
    if not is_newer(latest, current):
        return None
    print(
        color(f"  yt-dlp update available: {current} -> {latest}", YELLOW)
    )
    print(color("  run: grab update", DIM))
    return latest
