"""Small helpers shared across grab."""
from __future__ import annotations

import json
import os
import re
import shutil
import string
import sys
import time
from pathlib import Path

APP_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "grab"
CONFIG_PATH = APP_DIR / "config.json"
HISTORY_PATH = APP_DIR / "history.json"

DEFAULT_CONFIG = {
    "dest": str(Path.home() / "Documents" / "Download vids"),
    "connections": 16,
    "retries": 6,
    "cookies_from_browser": None,
    "proxy": None,
    "filename": "{title}",
    "check_updates": True,
}

FILENAME_FIELDS = ("title", "id", "platform", "uploader", "date", "height")


def app_dir() -> Path:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    return APP_DIR


def tool_path(name: str) -> str | None:
    """Find an external tool, preferring grab's own bin folder over PATH.

    `grab setup` downloads yt-dlp / ffmpeg into APP_DIR/bin, so the tools work
    even when the user PATH is not editable (or a new terminal is not open).
    """
    exe = name + ".exe" if os.name == "nt" else name
    local = APP_DIR / "bin" / exe
    if local.is_file():
        return str(local)
    return shutil.which(name) or shutil.which(exe)


# --------------------------------------------------------------------------
# config
# --------------------------------------------------------------------------
def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> None:
    app_dir()
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_PATH)


# --------------------------------------------------------------------------
# formatting
# --------------------------------------------------------------------------
def human_size(n) -> str:
    if n is None:
        return "?"
    n = float(n)
    if n < 1024:
        return f"{int(n)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        n /= 1024.0
        if n < 1024 or unit == "TB":
            if n >= 100:
                return f"{n:.0f} {unit}"
            return f"{n:.1f} {unit}"
    return f"{n:.1f} TB"


def human_time(seconds) -> str:
    if seconds is None or seconds < 0 or seconds > 359999:
        return "--:--"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize(name: str, limit: int = 120) -> str:
    name = _BAD.sub("", name or "video")
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    if not name:
        name = "video"
    return name[:limit].rstrip(". ")


def validate_filename_template(template: str) -> None:
    """Raise ValueError if the template has unknown or malformed fields."""
    if not isinstance(template, str) or not template.strip():
        raise ValueError("filename template cannot be empty")
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise ValueError(f"bad filename template: {exc}") from exc
    for _, field, _, _ in parsed:
        if field is None:
            continue
        root = field.split(".", 1)[0].split("[", 1)[0]
        if root not in FILENAME_FIELDS:
            allowed = ", ".join("{" + name + "}" for name in FILENAME_FIELDS)
            raise ValueError(
                f"unknown placeholder {{{field}}} - use: {allowed}"
            )


def render_filename(template: str, info: dict, platform: str = "") -> str:
    """Build an output name (no extension) from the config template."""
    title = str(info.get("title") or info.get("fulltitle") or info.get("id") or "video")
    upload_date = str(info.get("upload_date") or "")
    if len(upload_date) == 8 and upload_date.isdigit():
        date = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"
    else:
        date = time.strftime("%Y-%m-%d")
    values = {
        "title": title,
        "id": str(info.get("id") or ""),
        "platform": platform or "",
        "uploader": str(
            info.get("uploader") or info.get("channel") or info.get("uploader_id") or ""
        ),
        "date": date,
        "height": str(info.get("height") or ""),
    }
    try:
        validate_filename_template(template)
        name = template.format(**values)
    except (ValueError, KeyError, IndexError):
        name = title
    return sanitize(name)


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(2, 1000):
        cand = path.with_name(f"{stem} ({i}){suffix}")
        if not cand.exists():
            return cand
    return path.with_name(f"{stem} ({int(time.time())}){suffix}")


def ensure_dest(cfg: dict) -> Path:
    dest = Path(cfg["dest"]).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def setup_console() -> None:
    """Make sure UTF-8 + ANSI work on Windows terminals."""
    if os.name == "nt":
        try:
            import ctypes

            k32 = ctypes.windll.kernel32
            handle = k32.GetStdHandle(-11)
            mode = ctypes.c_uint()
            if k32.GetConsoleMode(handle, ctypes.byref(mode)):
                # ENABLE_VIRTUAL_TERMINAL_PROCESSING
                k32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
