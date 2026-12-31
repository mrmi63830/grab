"""grab setup - check and install yt-dlp / ffmpeg without admin rights.

Downloads land in APP_DIR/bin, which `grab` searches before PATH. They use the
same resumable engine as videos, so a dropped connection continues from the
byte that was already saved instead of starting over.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import state as state_store
from .engine import DownloadError, SegmentedDownloader, build_opener
from .ui import BOLD, CYAN, DIM, GREEN, RED, YELLOW, color
from .util import APP_DIR, tool_path

MIN_PYTHON = (3, 10)
YTDLP_URL = (
    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
    if os.name == "nt"
    else "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
)
YTDLP_SUMS_URL = (
    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/SHA2-256SUMS"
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


def _download(
    url: str, dest: Path, label: str, proxy: str | None = None
) -> Path:
    print(color(f"\n  downloading {label} ...", CYAN))
    SegmentedDownloader(
        url, dest, connections=8, label=label, proxy=proxy
    ).run()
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


def _tool_version(exe: Path, args: list[str]) -> str:
    try:
        proc = subprocess.run(
            [str(exe), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (proc.stdout or proc.stderr or "").strip()
    return text.splitlines()[0].strip() if text else ""


def _swap(src: Path, dst: Path) -> None:
    """Replace dst only after the new binary is fully copied next to it."""
    tmp = dst.with_name(dst.name + ".new")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def can_install_ffmpeg() -> bool:
    """Only Windows has an automatic ffmpeg build; elsewhere use the package manager."""
    return os.name == "nt"


def _sha256(path: Path, block: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            data = fp.read(block)
            if not data:
                break
            digest.update(data)
    return digest.hexdigest()


def _fetch_text(url: str, proxy: str | None = None) -> str:
    last: Exception | None = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "grab-setup"}
            )
            with build_opener(proxy).open(req, timeout=30) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 - network errors are expected
            last = exc
            if attempt == 0:
                time.sleep(1)
    raise SetupError(f"could not download {url}: {last}") from last


def _expected_sha256(sums: str, filename: str) -> str | None:
    """Find filename in a yt-dlp SHA2-256SUMS file."""
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[-1].lstrip("*") != filename:
            continue
        digest = parts[0].strip().lower()
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            return digest
    return None


def install_ytdlp(force: bool = False, proxy: str | None = None) -> str:
    dest = _bin_dir() / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")
    tmp = dest.with_name(dest.name + ".new")
    old = _tool_version(dest, ["--version"]) if dest.is_file() else ""

    if dest.is_file() and not force:
        try:
            _verify(dest, ["--version"], "yt-dlp")
            print(color(f"  yt-dlp already installed: {dest}", DIM))
            return str(dest)
        except SetupError:
            old = ""

    # verify against the checksum published with the same release
    sums = _fetch_text(YTDLP_SUMS_URL, proxy)
    expected = _expected_sha256(sums, dest.name)
    if not expected:
        raise SetupError(f"no SHA-256 entry for {dest.name} in SHA2-256SUMS")

    # download beside the old binary, then swap - an interrupted update keeps
    # the working copy instead of leaving a half-written exe in its place.
    try:
        _download(YTDLP_URL, tmp, "yt-dlp", proxy)
        if os.name != "nt":
            tmp.chmod(0o755)
        actual = _sha256(tmp)
        if actual != expected:
            tmp.unlink(missing_ok=True)
            state_store.drop_state(tmp)
            raise SetupError(
                "yt-dlp checksum mismatch - the corrupted download was removed\n"
                "  run the same command again"
            )
        _verify(tmp, ["--version"], "yt-dlp")
    except DownloadError as exc:
        raise SetupError(f"yt-dlp download failed: {exc}") from exc
    except SetupError:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, dest)
    if os.name != "nt":
        dest.chmod(0o755)

    new = _tool_version(dest, ["--version"])
    if old and new and old != new:
        print(color(f"  yt-dlp updated: {old} -> {new}", GREEN))
    elif force and new:
        print(color(f"  yt-dlp is up to date: {new}", GREEN))
    return str(dest)


def install_ffmpeg(force: bool = False, proxy: str | None = None) -> str:
    if not can_install_ffmpeg():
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
    if force:
        archive.unlink(missing_ok=True)

    try:
        _verify(sevenzip, [], "7zr")
        print(color("  using the 7zr already downloaded", DIM))
    except SetupError:
        _download(SEVENZIP_URL, sevenzip, "7zr", proxy)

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
        _download(FFMPEG_URL, archive, "ffmpeg", proxy)
        test = subprocess.run(
            [str(sevenzip), "t", str(archive)],
            capture_output=True,
        )
        if test.returncode != 0:
            archive.unlink(missing_ok=True)
            state_store.drop_state(archive)
            raise SetupError(
                "ffmpeg archive failed its integrity test - the bad file was removed\n"
                "  run `grab setup` again"
            )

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
    _swap(found, bin_dir / "ffmpeg.exe")
    if probef:
        _swap(probef, bin_dir / "ffprobe.exe")

    shutil.rmtree(extract, ignore_errors=True)
    archive.unlink(missing_ok=True)
    sevenzip.unlink(missing_ok=True)

    ffmpeg = bin_dir / "ffmpeg.exe"
    _verify(ffmpeg, ["-version"], "ffmpeg")
    version = _tool_version(ffmpeg, ["-version"])
    if version:
        print(color(f"  ffmpeg {version}", GREEN))
    shutil.rmtree(work, ignore_errors=True)
    return str(ffmpeg)


def run_setup(
    assume_yes: bool = False,
    refresh: bool = False,
    proxy: str | None = None,
) -> int:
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

    if refresh:
        try:
            install_ytdlp(force=True, proxy=proxy)
        except (SetupError, DownloadError) as exc:
            print(color(f"\n  error: {exc}", RED))
            print(
                color(
                    "  partial files are kept - run `grab setup --refresh` again to resume.",
                    DIM,
                )
            )
            return 1
        tools = check_tools()

    missing = [name for name, where in tools.items() if not where]
    installable = [
        name for name in missing if name != "ffmpeg" or can_install_ffmpeg()
    ]
    manual = [name for name in missing if name not in installable]

    if manual:
        print(color("\n  ffmpeg is not installed. Install it with:", YELLOW))
        print("    macOS: brew install ffmpeg")
        print("    Linux: sudo apt install ffmpeg")
        print(
            color(
                "  without ffmpeg: single-file quality only (usually 360p/720p)",
                DIM,
            )
        )

    if not installable:
        if not manual:
            print(color("\n  all set - grab is ready.", GREEN))
        return 0

    if not assume_yes:
        if not sys.stdin.isatty():
            print(color("\n  run: grab setup --yes", YELLOW))
            return 1
        answer = input(
            color(f"\n  download {', '.join(installable)} now? [Y/n] ", CYAN)
        ).strip().lower()
        if answer in ("n", "no"):
            return 1

    try:
        if "yt-dlp" in installable:
            install_ytdlp(proxy=proxy)
        if "ffmpeg" in installable:
            install_ffmpeg(proxy=proxy)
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
    if manual:
        print(
            color(
                "\n  yt-dlp is ready; ffmpeg is still missing (see above).",
                YELLOW,
            )
        )
    else:
        print(color("\n  all set - grab is ready.", GREEN))
    return 0


def run_update(what: str = "yt-dlp", proxy: str | None = None) -> int:
    """Refresh a tool that grab manages. Sites change, builds age."""
    what = (what or "yt-dlp").lower()
    if what not in ("yt-dlp", "ffmpeg", "all"):
        print(color(f"\n  error: unknown target: {what}", RED))
        print(color("  usage: grab update [yt-dlp|ffmpeg|all]", DIM))
        return 2

    print(color(f"\n  updating {what}", BOLD))
    try:
        if what in ("yt-dlp", "all"):
            install_ytdlp(force=True, proxy=proxy)
        if what in ("ffmpeg", "all"):
            if not can_install_ffmpeg():
                print(color("  ffmpeg is managed by your package manager:", YELLOW))
                print("    macOS: brew upgrade ffmpeg")
                print("    Linux: sudo apt update && sudo apt install --only-upgrade ffmpeg")
            else:
                install_ffmpeg(force=True, proxy=proxy)
    except (SetupError, DownloadError) as exc:
        print(color(f"\n  error: {exc}", RED))
        print(
            color(
                "  partial files are kept - run the same command again to resume.",
                DIM,
            )
        )
        return 1

    print(color("\n  update complete.", GREEN))
    return 0
