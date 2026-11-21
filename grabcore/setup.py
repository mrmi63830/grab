"""grab setup - check and install yt-dlp / ffmpeg without admin rights.

Downloads land in APP_DIR/bin, which `grab` searches before PATH. They use the
same resumable engine as videos, so a dropped connection continues from the
byte that was already saved instead of starting over.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .engine import DownloadError, SegmentedDownloader
from .ui import BOLD, CYAN, DIM, GREEN, RED, YELLOW, color
from .util import APP_DIR, tool_path

MIN_PYTHON = (3, 10)
YTDLP_URL = (
    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
    if os.name == "nt"
    else "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
)
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.7z"
SEVENZIP_URL = "https://www.7-zip.org/a/7zr.exe"


class SetupError(Exception):
    pass


def python_ok() -> bool:
    return sys.version_info >= MIN_PYTHON


def check_tools() -> dict[str, str | None]:
    """name -> found path (or version for python), None when missing."""
    py = (
        f"{sys.version_info.major}.{sys.version_info.minor}"
        if python_ok()
        else None
    )
    return {
        "python": py,
        "yt-dlp": tool_path("yt-dlp"),
        "ffmpeg": tool_path("ffmpeg"),
    }


def missing_tools() -> list[str]:
    return [name for name, where in check_tools().items() if not where]


def _bin_dir() -> Path:
    path = APP_DIR / "bin"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _setup_dir() -> Path:
    path = APP_DIR / "setup"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _download(url: str, dest: Path, label: str) -> Path:
    print(color(f"\n  downloading {label} ...", CYAN))
    SegmentedDownloader(url, dest, connections=8, label=label).run()
    return dest


def _verify(exe: Path, args: list[str], name: str) -> None:
    try:
        proc = subprocess.run(
            [str(exe), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except OSError as exc:
        raise SetupError(f"{name} downloaded but cannot run: {exc}") from exc
    if proc.returncode != 0:
        raise SetupError(f"{name} downloaded but exited with code {proc.returncode}")


def install_ytdlp() -> str:
    dest = _bin_dir() / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")
    if dest.is_file():
        try:
            _verify(dest, ["--version"], "yt-dlp")
            print(color(f"  yt-dlp already installed: {dest}", DIM))
            return str(dest)
        except SetupError:
            pass
    try:
        _download(YTDLP_URL, dest, "yt-dlp")
    except DownloadError as exc:
        raise SetupError(f"yt-dlp download failed: {exc}") from exc
    if os.name != "nt":
        dest.chmod(0o755)
    _verify(dest, ["--version"], "yt-dlp")
    return str(dest)


def install_ffmpeg() -> str:
    if os.name != "nt":
        raise SetupError(
            "automatic ffmpeg install is Windows-only\n"
            "  macOS: brew install ffmpeg\n"
            "  Linux: sudo apt install ffmpeg"
        )

    work = _setup_dir()
    sevenzip = work / "7zr.exe"
    archive = work / "ffmpeg.7z"
    extract = work / "ffmpeg"

    shutil.rmtree(extract, ignore_errors=True)

    try:
        _verify(sevenzip, [], "7zr")
        print(color("  using the 7zr already downloaded", DIM))
    except SetupError:
        _download(SEVENZIP_URL, sevenzip, "7zr")

    archive_ok = False
    if archive.is_file() and archive.stat().st_size > 0:
        test = subprocess.run(
            [str(sevenzip), "t", str(archive)],
            capture_output=True,
        )
        archive_ok = test.returncode == 0
    if archive_ok:
        print(color("  ffmpeg archive already complete", DIM))
    else:
        _download(FFMPEG_URL, archive, "ffmpeg")

    print(color("  extracting ffmpeg ...", DIM))
    proc = subprocess.run(
        [str(sevenzip), "x", str(archive), f"-o{extract}", "-y"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        raise SetupError("7z extraction failed: " + " | ".join(tail))

    found = next(extract.rglob("bin/ffmpeg.exe"), None)
    probef = next(extract.rglob("bin/ffprobe.exe"), None)
    if not found:
        raise SetupError("ffmpeg.exe not found inside the archive")

    bin_dir = _bin_dir()
    shutil.copy2(found, bin_dir / "ffmpeg.exe")
    if probef:
        shutil.copy2(probef, bin_dir / "ffprobe.exe")

    shutil.rmtree(extract, ignore_errors=True)
    archive.unlink(missing_ok=True)
    sevenzip.unlink(missing_ok=True)

    ffmpeg = bin_dir / "ffmpeg.exe"
    _verify(ffmpeg, ["-version"], "ffmpeg")
    shutil.rmtree(work, ignore_errors=True)
    return str(ffmpeg)


def run_setup(assume_yes: bool = False) -> int:
    print(color("\n  checking requirements", BOLD))
    tools = check_tools()
    for name, where in tools.items():
        if where:
            print(f"    {name:<8} " + color(f"ok      {where}", GREEN))
        else:
            print(f"    {name:<8} " + color("missing", YELLOW))

    if not python_ok():
        print(
            color(
                "\n  python 3.10 or newer is required. Download it from:\n"
                "  https://www.python.org/downloads/",
                RED,
            )
        )
        return 1

    missing = [name for name, where in tools.items() if not where]
    if not missing:
        print(color("\n  all set - grab is ready.", GREEN))
        return 0

    if not assume_yes:
        if not sys.stdin.isatty():
            print(color("\n  run: grab setup --yes", YELLOW))
            return 1
        answer = input(
            color(f"\n  download {', '.join(missing)} now? [Y/n] ", CYAN)
        ).strip().lower()
        if answer in ("n", "no"):
            return 1

    try:
        if "yt-dlp" in missing:
            install_ytdlp()
        if "ffmpeg" in missing:
            install_ffmpeg()
    except (SetupError, DownloadError) as exc:
        print(color(f"\n  error: {exc}", RED))
        print(
            color(
                "  partial files are kept - run `grab setup` again to resume.",
                DIM,
            )
        )
        return 1

    final = check_tools()
    print(color("\n  installed", BOLD))
    for name in ("yt-dlp", "ffmpeg"):
        where = final.get(name)
        if where:
            print(f"    {name:<8} " + color(where, GREEN))
    print(color("\n  all set - grab is ready.", GREEN))
    return 0
