#!/usr/bin/env python3
"""grab - a resumable, segmented video downloader.

Usage:
    grab                       pick a platform, paste a link, choose quality
    grab <url>                 same, platform auto-detected from the link
    grab list                  show downloads (and their progress)
    grab resume [id]           continue an incomplete download
    grab config                show settings
    grab config set key value  change a setting
"""
from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from grabcore import __version__, state, ui
from grabcore.engine import DownloadError, SegmentedDownloader
from grabcore.sources import (
    Choice,
    Stream,
    YtdlpError,
    build_generic_choice,
    build_youtube_choices,
    detect_platform,
    entry_video_url,
    fetch_info,
    fetch_playlist,
    first_video,
    guess_title,
    has_subtitles,
    is_youtube,
    playlist_entries,
    ytdlp_bin,
)
from grabcore.ui import BOLD, CYAN, DIM, GREEN, GREY, RED, YELLOW, color
from grabcore.util import (
    CONFIG_PATH,
    ensure_dest,
    human_size,
    load_config,
    render_filename,
    sanitize,
    save_config,
    setup_console,
    tool_path,
    unique_path,
    validate_filename_template,
)

APP = "grab"
JSON_MODE = False
_JSON_REDIRECT = False
_LAST_ERROR: str | None = None
_CLI_OVERRIDES: dict = {}


def config() -> dict:
    """load_config plus flags given on this command line (e.g. --proxy)."""
    cfg = load_config()
    cfg.update({k: v for k, v in _CLI_OVERRIDES.items() if v is not None})
    return cfg


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def banner() -> None:
    print(color(f"\n  {APP} {__version__}  ", GREY) + color("resumable video downloader", DIM))


def die(msg: str, code: int = 1) -> None:
    global _LAST_ERROR
    _LAST_ERROR = msg
    if JSON_MODE:
        if not _JSON_REDIRECT:
            print(json.dumps({"ok": False, "error": msg}))
    else:
        print(color(f"\n  error: {msg}\n", RED))
    sys.exit(code)


def proxy_flag(cfg: dict) -> list[str]:
    proxy = cfg.get("proxy")
    return ["--proxy", str(proxy)] if proxy else []


def guard_single_instance() -> None:
    """Refuse to start a second download or tool install at the same time."""
    from grabcore.lock import AlreadyRunning, acquire

    try:
        acquire()
    except AlreadyRunning as exc:
        die(
            f"another grab/ograb download is already running (pid {exc.pid}).\n"
            f"  wait for it to finish, or delete this file if it crashed:\n"
            f"  {exc.path}"
        )


def ffmpeg_bin() -> str | None:
    """ffmpeg from grab's private bin first, then PATH."""
    return tool_path("ffmpeg")


def ask(prompt: str) -> str:
    try:
        return input(color(f"  {prompt}: ", CYAN)).strip()
    except EOFError:
        return ""


def format_ids(choice: Choice) -> list[str]:
    return [s.format_id for s in choice.streams]


def stream_ext(stream: Stream) -> str:
    ext = (stream.fmt.get("ext") or "").lower()
    if not ext:
        ext = "m4a" if stream.kind == "audio" else "mp4"
    if ext == "webm" and stream.kind == "audio":
        return "webm"
    return ext


def run_ytdlp_download(url: str, format_id: str, out_tmpl: Path, cfg: dict) -> Path:
    """Fallback for HLS / manifest streams that cannot be byte-ranged."""
    cmd = [ytdlp_bin(), "-f", format_id, "--no-warnings", "--continue", "--no-part"]
    if cfg.get("cookies_from_browser"):
        cmd += ["--cookies-from-browser", cfg["cookies_from_browser"]]
    cmd += proxy_flag(cfg)
    cmd += ["-o", str(out_tmpl), url]
    # in --json mode stdout belongs to the final JSON document, so yt-dlp's
    # progress must not leak onto it
    kwargs = {"stdout": sys.stderr} if JSON_MODE else {}
    proc = subprocess.run(cmd, **kwargs)
    if proc.returncode != 0:
        raise DownloadError("yt-dlp could not download this stream")
    stem = out_tmpl.name.split("%(ext)s")[0]
    for cand in sorted(out_tmpl.parent.glob(stem + "*")):
        if cand.is_file():
            return cand
    raise DownloadError("downloaded stream not found on disk")


def download_subs(url: str, dest: Path, title: str, cfg: dict) -> None:
    cmd = [
        ytdlp_bin(),
        "--skip-download",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "en,ur,hi,en-orig",
        "--no-warnings",
        "-o",
        str(dest / f"{title}.%(ext)s"),
        url,
    ]
    if cfg.get("cookies_from_browser"):
        cmd += ["--cookies-from-browser", cfg["cookies_from_browser"]]
    cmd += proxy_flag(cfg)
    try:
        subprocess.run(cmd, capture_output=True, timeout=180)
    except Exception:
        return

    # convert whatever landed to .srt and drop the .vtt copies
    try:
        for item in dest.iterdir():
            if not item.is_file():
                continue
            if not item.name.startswith(title) or item.suffix.lower() != ".vtt":
                continue
            target = item.with_suffix(".srt")
            if convert_vtt_to_srt(item, target):
                item.unlink(missing_ok=True)
            print(color(f"  subtitles saved: {target.name}", DIM))
    except Exception:
        pass


def convert_vtt_to_srt(src: Path, dst: Path) -> bool:
    ffmpeg = ffmpeg_bin()
    if not ffmpeg:
        return False
    proc = subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(src), str(dst)],
        capture_output=True,
    )
    return proc.returncode == 0 and dst.exists()


def merge_streams(video: Path, audio: Path, output: Path) -> Path:
    ffmpeg = ffmpeg_bin()
    if not ffmpeg:
        raise DownloadError(
            "ffmpeg not found (needed to merge video+audio) - run: grab setup"
        )
    cmd = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(video),
        "-i",
        str(audio),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        raise DownloadError(
            "ffmpeg merge failed: " + (proc.stderr.strip().splitlines() or ["?"])[-1]
        )
    return output


# --------------------------------------------------------------------------
# download pipeline
# --------------------------------------------------------------------------
FFMPEG_HINT = (
    "ffmpeg not found (needed to merge video + audio)\n"
    "  run: grab setup            (downloads it automatically)\n"
    "  Windows: winget install Gyan.FFmpeg\n"
    "  macOS:   brew install ffmpeg\n"
    "  Linux:   sudo apt install ffmpeg"
)


def needs_merge(choice: Choice) -> bool:
    """True when the choice has separate streams that ffmpeg must join."""
    return len(choice.streams) > 1


def preflight(choice: Choice) -> None:
    """Check external tools before a single byte is downloaded."""
    try:
        ytdlp_bin()
    except YtdlpError as exc:
        raise DownloadError(str(exc)) from exc
    if needs_merge(choice) and not ffmpeg_bin():
        raise DownloadError(FFMPEG_HINT)


def run_choice(
    url: str,
    info: dict,
    choice: Choice,
    cfg: dict,
    entry: dict | None = None,
    platform: str = "YouTube",
) -> Path:
    preflight(choice)
    dest = ensure_dest(cfg)
    title = render_filename(cfg.get("filename") or "{title}", info, platform)
    proxy = cfg.get("proxy")
    streams_plan = []
    for stream in choice.streams:
        ext = stream_ext(stream)
        name = f"{stream.kind}-{stream.format_id}.{ext}"
        streams_plan.append(
            {
                "format_id": stream.format_id,
                "kind": stream.kind,
                "ext": ext,
                "file": str(dest / ".grab-tmp" / "__eid__" / name),
            }
        )

    if entry is None and choice.kind != "subs":
        entry = state.find_reusable(url, [p["format_id"] for p in streams_plan])
    if entry is None:
        entry = {
            "id": state.new_id(),
            "url": url,
            "title": title,
            "platform": platform,
        }
    eid = entry["id"]
    for plan in streams_plan:
        plan["file"] = plan["file"].replace("__eid__", eid)

    work = dest / ".grab-tmp" / eid
    work.mkdir(parents=True, exist_ok=True)

    if choice.kind == "subs":
        print(color(f"\n  downloading subtitles for: {title}", CYAN))
        download_subs(url, dest, title, cfg)
        if state.get_entry(eid):
            state.update_entry(eid, status="done", title=title, path=str(dest))
        else:
            state.add_entry({**entry, "status": "done", "path": str(dest)})
        return dest

    entry.update(
        {
            "status": "downloading",
            "title": title,
            "streams": streams_plan,
            "workdir": str(work),
            "kind": choice.kind,
        }
    )
    if state.get_entry(eid):
        state.update_entry(eid, **{k: entry[k] for k in entry if k != "id"})
    else:
        entry = state.add_entry(entry)

    print()
    print(color(f"  {title}", BOLD))
    print(color(f"  {platform}  |  {choice.label}", DIM))
    print(color(f"  saving to {dest}", DIM))
    print()

    paths: dict[str, Path] = {}

    try:
        for idx, (stream, plan) in enumerate(zip(choice.streams, streams_plan), start=1):
            path = Path(plan["file"])
            label = f"downloading {stream.kind}"
            if stream.is_direct:
                size = stream.fmt.get("filesize") or stream.fmt.get("filesize_approx")
                dl = SegmentedDownloader(
                    url=stream.fmt["url"],
                    path=path,
                    total=size,
                    headers=stream.fmt.get("http_headers") or {},
                    connections=cfg["connections"],
                    retries=cfg["retries"],
                    label=label,
                    proxy=proxy,
                )
                dl.run()
            else:
                print(color(f"  {label}: using yt-dlp (streaming manifest)", YELLOW))
                got = run_ytdlp_download(
                    url, stream.format_id, work / f"{stream.kind}.%(ext)s", cfg
                )
                path = got
                streams_plan[idx - 1]["file"] = str(got)
            paths[stream.kind] = path
            print(color(f"  {stream.kind} complete  {human_size(path.stat().st_size)}", GREEN))

        # ---- assemble output
        final_dir = dest
        if len(paths) == 2 and {"video", "audio"} <= set(paths):
            out = unique_path(final_dir / f"{title}.mp4")
            print(color("  merging video + audio ...", DIM))
            merge_streams(paths["video"], paths["audio"], out)
        elif "video" in paths:
            src = paths["video"]
            out = unique_path(final_dir / f"{title}.mp4")
            shutil.move(str(src), str(out))
        elif "audio" in paths:
            src = paths["audio"]
            out = unique_path(final_dir / f"{title}.{src.suffix.lstrip('.') or 'm4a'}")
            shutil.move(str(src), str(out))
        else:
            src = list(paths.values())[0]
            out = unique_path(final_dir / f"{title}{src.suffix}")
            shutil.move(str(src), str(out))

        if choice.kind == "av" and has_subtitles(info):
            download_subs(url, dest, title, cfg)

        shutil.rmtree(work, ignore_errors=True)
        try:
            (dest / ".grab-tmp").rmdir()
        except OSError:
            pass
        state.update_entry(
            eid,
            status="done",
            path=str(out),
            size=out.stat().st_size,
            streams=streams_plan,
        )
        print()
        print(color(f"  done  {out.name}", GREEN + BOLD))
        print(color(f"  {human_size(out.stat().st_size)}  ->  {out.parent}", DIM))
        print()
        return out

    except KeyboardInterrupt:
        state.update_entry(eid, status="incomplete")
        print(color("\n\n  stopped - progress saved", YELLOW))
        print(color(f"  continue later with:  grab resume {eid}", DIM))
        raise SystemExit(130)
    except Exception as exc:
        state.update_entry(eid, status="error", error=str(exc))
        print(color(f"\n  failed: {exc}", RED))
        print(color(f"  retry with:  grab resume {eid}", DIM))
        raise


# --------------------------------------------------------------------------
# interactive flows
# --------------------------------------------------------------------------
def fetch_info_auto(url: str, cfg: dict) -> dict:
    """Fetch metadata; if the site wants a session, borrow browser cookies."""
    configured = cfg.get("cookies_from_browser")
    proxy = cfg.get("proxy")
    try:
        return fetch_info(url, configured, proxy)
    except YtdlpError as exc:
        if configured:
            raise
        low = str(exc).lower()
        if not any(
            k in low
            for k in ("cookie", "login", "logged-in", "sign in", "bot", "rate-limit")
        ):
            raise
        for browser in ("edge", "chrome", "firefox", "brave", "chromium", "opera"):
            try:
                info = fetch_info(url, browser, proxy)
            except Exception:
                continue
            print(color(f"  using cookies from {browser}", DIM))
            return info
        raise


def confirm_existing(entry: dict, auto: bool = False) -> tuple[str, dict | None]:
    """Ask what to do when the same link is already in history.

    Returns ("new" | "resume" | "restart" | "cancel", entry).
    """
    status = entry.get("status") or "?"
    title = entry.get("title") or entry.get("url") or "this link"
    done, total = entry_progress(entry)
    pct = (done / total * 100) if total else 0.0
    path_txt = entry.get("path") or ""
    path = Path(path_txt) if path_txt else None
    file_ok = bool(path and path.exists())

    if status == "done" and file_ok:
        print()
        print(color("  already downloaded:", YELLOW))
        print(color(f"  {title}", BOLD))
        print(color(f"  {path}  ({human_size(path.stat().st_size)})", DIM))
        if auto or not sys.stdin.isatty():
            print(color("  skipping (use a different link or delete the file to redo)", DIM))
            return "cancel", entry
        idx = ui.select(
            "What do you want?",
            ["Show in Explorer", "Download again", "Cancel"],
        )
        if idx == 0:
            try:
                subprocess.run(["explorer", "/select,", str(path)])
            except Exception:
                pass
            return "cancel", entry
        if idx == 1:
            return "new", entry
        return "cancel", entry

    if status in ("downloading", "incomplete", "error") and (total or done):
        where = f"{human_size(done)}"
        if total:
            where += f" / {human_size(total)}"
        print()
        print(color("  this link was already started:", YELLOW))
        print(color(f"  {title}", BOLD))
        print(color(f"  progress: {pct:.0f}%  ({where})", DIM))
        if entry.get("updated"):
            print(
                color(
                    "  last active: "
                    + time.strftime("%d %b %Y %H:%M", time.localtime(entry["updated"])),
                    DIM,
                )
            )
        if auto or not sys.stdin.isatty():
            print(color("  resuming from saved progress", DIM))
            return "resume", entry
        idx = ui.select(
            "What do you want?",
            [
                f"Resume from {pct:.0f}%" if total else "Resume download",
                "Start over (delete partial data)",
                "Cancel",
            ],
        )
        if idx == 0:
            return "resume", entry
        if idx == 1:
            return "restart", entry
        return "cancel", entry

    return "new", entry


def wipe_entry(entry: dict) -> None:
    work = entry.get("workdir")
    if work and Path(work).exists():
        shutil.rmtree(work, ignore_errors=True)
    state.delete_entry(entry.get("id", ""))
    print(color("  partial data removed, starting fresh", DIM))


def resume_entry(entry: dict, cfg: dict) -> Path | None:
    print()
    print(color(f"  resuming {entry.get('title') or entry['url']}", CYAN))
    try:
        info = fetch_info_auto(entry["url"], cfg)
    except YtdlpError as exc:
        print(color(f"  skipped: {exc}", RED))
        return None

    formats = {str(f.get("format_id")): f for f in info.get("formats") or []}
    streams: list[Stream] = []
    missing = False
    for plan in entry.get("streams") or []:
        fmt = formats.get(str(plan.get("format_id")))
        if not fmt:
            missing = True
            continue
        streams.append(Stream(fmt, plan.get("kind") or "video"))
    if missing or not streams:
        print(
            color(
                "  this stream version is no longer offered by the site - "
                "start again with: grab <url>",
                YELLOW,
            )
        )
        state.update_entry(entry["id"], status="error")
        return None

    choice = Choice(
        label=entry.get("title") or "resume",
        streams=streams,
        kind=entry.get("kind") or "av",
    )
    try:
        return run_choice(
            entry["url"],
            info,
            choice,
            cfg,
            entry=entry,
            platform=entry.get("platform") or "Unknown",
        )
    except DownloadError as exc:
        print(color(f"  skipped: {exc}", RED))
        return None


def pick_choice(choices: list[Choice], title: str, auto: bool = False) -> Choice:
    if auto or not sys.stdin.isatty():
        return choices[0]
    labels = [c.label for c in choices]
    idx = ui.select(title, labels)
    return choices[idx]


def best_choice(info: dict, cfg: dict) -> Choice | None:
    """Highest quality without asking: used for every playlist video."""
    have_ffmpeg = bool(ffmpeg_bin())
    if is_youtube(info):
        choices = build_youtube_choices(info)
        if not have_ffmpeg:
            choices = [c for c in choices if not needs_merge(c)]
        return choices[0] if choices else None
    return build_generic_choice(info, allow_merge=have_ffmpeg)


def download_playlist(url: str, cfg: dict) -> tuple[list[Path], list[dict]]:
    """Download every video in a playlist, best quality, one after another."""
    print(color("\n  reading playlist ...", DIM))
    flat = fetch_playlist(
        url, cfg.get("cookies_from_browser"), cfg.get("proxy")
    )
    entries = playlist_entries(flat)
    if not entries:
        raise YtdlpError("this playlist has no downloadable videos")
    title = flat.get("title") or "playlist"
    total = len(entries)
    print(color(f"  {title}  ({total} videos)", BOLD))
    print(color("  best quality for each, one at a time - Ctrl+C stops safely", DIM))

    files: list[Path] = []
    failures: list[dict] = []
    done_targets: set[str] = set()
    for idx, entry in enumerate(entries, start=1):
        target = entry_video_url(entry, url)
        if not target or target in done_targets:
            continue
        done_targets.add(target)
        label = entry.get("title") or target
        print()
        print(color(f"  [{idx}/{total}] {label}", CYAN))
        try:
            known = [
                e
                for e in state.find_by_url(target)
                if e.get("status") == "done"
                and e.get("path")
                and Path(e["path"]).exists()
            ]
            if known:
                print(color("  already downloaded - skipping", DIM))
                files.append(Path(known[-1]["path"]))
                continue
            info = fetch_info_auto(target, cfg)
            info, nested = first_video(info)
            if nested:
                inner = info.get("webpage_url") or info.get("url")
                if not inner:
                    raise YtdlpError("could not read this playlist entry")
                info = fetch_info_auto(inner, cfg)
            if info.get("live_status") == "is_upcoming":
                raise DownloadError("live stream has not started yet")
            if info.get("is_live") or info.get("live_status") == "is_live":
                raise DownloadError("live stream skipped in playlist mode")
            choice = best_choice(info, cfg)
            if choice is None:
                raise DownloadError("no downloadable format (ffmpeg may be required)")
            out = run_choice(
                target,
                info,
                choice,
                cfg,
                platform=detect_platform(target),
            )
            files.append(out)
        except (YtdlpError, DownloadError) as exc:
            failures.append({"url": target, "title": label, "error": str(exc)})
            print(color(f"  skipped: {exc}", RED))

    print()
    print(
        color(
            f"  playlist finished: {len(files)} downloaded, {len(failures)} failed",
            GREEN if not failures else YELLOW,
        )
    )
    for item in failures:
        print(color(f"    failed: {item['title']} - {item['error']}", RED))
    print()
    return files, failures


def flow_interactive(
    url: str,
    auto_best: bool = False,
    playlist: bool = False,
) -> tuple[list[Path], list[dict]]:
    cfg = config()
    platform = detect_platform(url)

    known = state.find_by_url(url)
    if known:
        action, entry = confirm_existing(known[-1], auto_best)
        if action == "cancel":
            return [], []
        if action == "resume" and entry:
            out = resume_entry(entry, cfg)
            return ([out] if out else []), []
        if action == "restart" and entry:
            wipe_entry(entry)

    print(color(f"\n  fetching info  ({platform}) ...", DIM))
    info = fetch_info_auto(url, cfg)

    if info.get("_type") == "playlist":
        if playlist:
            return download_playlist(url, cfg)
        entries = [e for e in info.get("entries") or [] if e]
        count = info.get("playlist_count") or len(entries)
        title = info.get("title") or "playlist"
        take_all = False
        if not (auto_best or JSON_MODE or not sys.stdin.isatty()):
            idx = ui.select(
                f"Playlist: {title} ({count} videos)",
                ["First video only", "Download all videos", "Cancel"],
            )
            if idx == 2:
                return [], []
            take_all = idx == 1
        if take_all:
            return download_playlist(url, cfg)

    info, playlist_note = first_video(info)
    if playlist_note:
        print(color(f"  {playlist_note}", YELLOW))
        if not info.get("formats"):
            target = info.get("webpage_url") or info.get("url")
            if not target:
                die("could not read the first video in this playlist")
            info = fetch_info_auto(target, cfg)
            info, nested_note = first_video(info)
            if nested_note:
                die("nested playlists are not supported")

    if info.get("live_status") == "is_upcoming":
        die("this live stream has not started yet - try again after it begins")
    if info.get("is_live") or info.get("live_status") == "is_live":
        print(color("  live stream: recording until you press Ctrl+C", YELLOW))

    have_ffmpeg = bool(ffmpeg_bin())
    if is_youtube(info):
        choices = build_youtube_choices(info)
        if not have_ffmpeg:
            choices = [c for c in choices if not needs_merge(c)]
            if choices:
                print(
                    color(
                        "  ffmpeg not found: single-file quality only (no merge)",
                        YELLOW,
                    )
                )
        if not choices:
            if not have_ffmpeg:
                die("this video has no single-file format, so ffmpeg is required\n" + FFMPEG_HINT)
            die("no downloadable formats found")
        choice = pick_choice(choices, "What do you want to download?", auto_best)
    else:
        choice = build_generic_choice(info, allow_merge=have_ffmpeg)
        if choice is None:
            die(
                "this site has no single-file format, so ffmpeg is required\n"
                + FFMPEG_HINT
            )
        if not have_ffmpeg:
            print(
                color(
                    f"  {platform}: ffmpeg not found, single-file quality selected",
                    YELLOW,
                )
            )
        else:
            print(color(f"  {platform}: highest quality selected automatically", DIM))

    out = run_choice(url, info, choice, cfg, platform=platform)
    return [out], []


def flow_platform_menu() -> None:
    from grabcore.sources import PLATFORMS

    names = [p[0] for p in PLATFORMS] + ["Other / direct link"]
    idx = ui.select("Select platform", names)
    if idx == len(names) - 1:
        url = ask("Paste link")
    else:
        url = ask(f"Paste {names[idx]} link")
    if not url:
        print(color("  no link given", YELLOW))
        return
    flow_interactive(url)


def flow_resume(entry_id: str | None = None) -> None:
    cfg = config()
    items = state.load_history()
    targets = [
        e
        for e in items
        if e.get("status") in ("downloading", "incomplete", "error")
        and (entry_id is None or e.get("id") == entry_id)
    ]
    if not targets:
        print(color("  nothing to resume", DIM))
        return

    for entry in targets:
        resume_entry(entry, cfg)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def entry_progress(entry: dict) -> tuple[int, int]:
    done = 0
    total = 0
    for plan in entry.get("streams") or []:
        sp = Path(str(plan.get("file")) + ".grabjson")
        if not sp.exists():
            continue
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
            total += int(data.get("total") or 0)
            done += sum(int(c.get("done") or 0) for c in data.get("chunks") or [])
        except Exception:
            continue
    return done, total


def cmd_list(json_mode: bool = False) -> None:
    items = state.load_history()
    if json_mode:
        out = []
        for e in items[-40:]:
            record = {
                key: e.get(key)
                for key in (
                    "id",
                    "url",
                    "title",
                    "platform",
                    "status",
                    "path",
                    "size",
                    "error",
                    "created",
                    "updated",
                )
                if e.get(key) is not None
            }
            if e.get("status") in ("downloading", "incomplete"):
                done, total = entry_progress(e)
                record["progress"] = {"done": done, "total": total}
            out.append(record)
        print(json.dumps(out, indent=2))
        return
    if not items:
        print(color("\n  no downloads yet\n", DIM))
        return
    print()
    print(color(f"  {'ID':<10}{'STATUS':<13}{'SIZE':<16}TITLE", BOLD))
    print(color("  " + "-" * 82, GREY))
    for e in reversed(items[-40:]):
        status_txt = e.get("status", "?")
        color_code = {
            "done": GREEN,
            "downloading": CYAN,
            "incomplete": YELLOW,
            "error": RED,
        }.get(status_txt, DIM)
        if status_txt in ("downloading", "incomplete"):
            done, total = entry_progress(e)
            if total:
                size_txt = f"{done / total * 100:.0f}% ({human_size(done)})"
            elif e.get("size"):
                size_txt = human_size(e.get("size"))
            else:
                size_txt = "partial"
        else:
            size_txt = human_size(e.get("size"))
        title = (e.get("title") or e.get("url") or "")[:46]
        print(
            f"  {e.get('id', ''):<10}"
            f"{color(status_txt, color_code):<22}"
            f"{size_txt:<16}{title}"
        )
    print()
    pending = [e for e in items if e.get("status") in ("downloading", "incomplete", "error")]
    if pending:
        print(color(f"  {len(pending)} unfinished - continue with: grab resume", DIM))
        print()


def cmd_config(args: list[str]) -> None:
    cfg = config()
    if not args:
        print()
        print(color(f"  config file: {CONFIG_PATH}", DIM))
        for k, v in cfg.items():
            print(f"  {k:<22} {v}")
        print()
        return
    if args[0] == "set" and len(args) >= 3:
        key, value = args[1], " ".join(args[2:])
        if key not in cfg:
            die(f"unknown setting: {key}")
        if key in ("connections", "retries"):
            try:
                number = int(value)
            except ValueError:
                die(f"{key} must be a number, got: {value}")
            if key == "connections" and not 1 <= number <= 32:
                die("connections must be between 1 and 32")
            if key == "retries" and not 1 <= number <= 50:
                die("retries must be between 1 and 50")
            value = number
        elif key == "check_updates":
            low = value.strip().lower()
            if low in ("1", "true", "yes", "on"):
                value = True
            elif low in ("0", "false", "no", "off"):
                value = False
            else:
                die("check_updates must be true or false")
        elif key == "proxy":
            value = value.strip()
            if value.lower() in ("", "none", "off", "clear"):
                value = None
            else:
                if "://" not in value:
                    value = "http://" + value
                if not value.startswith(("http://", "https://")):
                    die("proxy must start with http:// or https:// (e.g. http://127.0.0.1:8080)")
        elif key == "filename":
            try:
                validate_filename_template(value)
            except ValueError as exc:
                die(str(exc))
        else:
            value = str(value)
        cfg[key] = value
        save_config(cfg)
        print(color(f"  {key} = {value}", GREEN))
        return
    die("usage: grab config set <key> <value>")


def usage() -> None:
    print(
        f"""
  {APP} {__version__} - resumable segmented video downloader

  usage: grab <command> [options]

  download:
    grab                      choose a platform, paste a link, pick quality
    grab <url>                download one video (platform auto-detected)
    grab -y <url>             skip menus, take the best quality
    grab --playlist <url>     download every video in a playlist (best each)
    grab --json <url>         machine-readable result on stdout (logs on stderr)
    grab --proxy URL <url>    use this proxy for one command

  manage:
    grab list [--json]        show finished and partial downloads
    grab resume [id]          continue an incomplete download
    grab config               show settings
    grab config set k v       change a setting, e.g. grab config set connections 24

  setup and repair:
    grab setup                first run: check and install yt-dlp + ffmpeg
    grab setup --refresh      update yt-dlp while checking tools
    grab update [target]      update yt-dlp (default), ffmpeg, or all
    grab doctor [--json]      versions, paths and last errors - run when stuck

  help:
    grab --help               show this guide (also: grab -h, grab -help, grab help)
    grab --version            show version number

  notes:
    YouTube asks which quality to grab.
    Instagram / X / Threads / Facebook / TikTok always take the best quality.
    Playlist link asks: first video, all videos, or cancel (-y takes first).
    --json disables menus, so pair it with -y for YouTube.
    Filename template fields: {{title}} {{id}} {{platform}} {{uploader}} {{date}} {{height}}

  files: {config()['dest']}
"""
    )


def ensure_requirements(assume_yes: bool = False) -> None:
    """Offer to install missing yt-dlp / ffmpeg before a download starts."""
    from grabcore.setup import (
        can_install_ffmpeg,
        missing_tools,
        python_ok,
        run_setup,
    )

    if not python_ok():
        die(
            "python 3.10 or newer is required\n"
            "  https://www.python.org/downloads/"
        )
    missing = missing_tools()
    installable = [
        name for name in missing if name != "ffmpeg" or can_install_ffmpeg()
    ]
    manual = [name for name in missing if name not in installable]
    if manual and not installable:
        print(
            color(
                "  ffmpeg not found: single-file quality only (merge needs ffmpeg)",
                YELLOW,
            )
        )
        return
    if not installable:
        return
    if not assume_yes:
        if not sys.stdin.isatty():
            print(color("  run: grab setup   (installs the missing tools)", YELLOW))
            return
        answer = ask(f"download {', '.join(installable)} now? [Y/n]")
        if answer.lower() in ("n", "no"):
            return
    run_setup(assume_yes=True, proxy=config().get("proxy"))


def file_json(path: Path) -> dict:
    return {
        "path": str(path),
        "name": path.name,
        "size": path.stat().st_size if path.exists() else None,
    }


def emit_json_result(
    files: list[Path], failures: list[dict], playlist: bool
) -> None:
    if not files and not failures:
        print(json.dumps({"ok": False, "cancelled": True}))
        return
    if len(files) == 1 and not failures and not playlist:
        print(json.dumps({"ok": True, **file_json(files[0])}))
        return
    print(
        json.dumps(
            {
                "ok": True,
                "playlist": playlist,
                "count": len(files),
                "files": [file_json(p) for p in files],
                "failed": failures,
            },
            indent=2,
        )
    )


def run_url(url: str, auto_best: bool, playlist: bool) -> tuple[list[Path], list[dict]]:
    banner()
    guard_single_instance()
    ensure_requirements(auto_best)
    if not auto_best:
        from grabcore.updatecheck import maybe_notify

        maybe_notify(proxy=config().get("proxy"))
    try:
        return flow_interactive(url, auto_best=auto_best, playlist=playlist)
    except YtdlpError as exc:
        msg = str(exc)
        low = msg.lower()
        if any(
            k in low
            for k in ("logged-in", "login", "cookies", "sign in", "rate-limit")
        ):
            print(
                color(
                    "  hint: this site wants a logged-in session. Run once:\n"
                    "        grab config set cookies_from_browser chrome\n"
                    "        (or: edge / firefox / brave)",
                    YELLOW,
                )
            )
        die(msg)
    except DownloadError as exc:
        die(str(exc))


def main(argv: list[str]) -> None:
    global JSON_MODE
    setup_console()
    auto_best = False
    json_mode = False
    want_playlist = False
    cli_proxy = None
    args = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-y", "--yes", "--best"):
            auto_best = True
        elif a == "--json":
            json_mode = True
        elif a == "--playlist":
            want_playlist = True
        elif a == "--proxy":
            if i + 1 >= len(argv):
                die("--proxy needs a URL, e.g. --proxy http://127.0.0.1:8080")
            i += 1
            cli_proxy = argv[i]
        elif a.startswith("--proxy="):
            cli_proxy = a.split("=", 1)[1]
        else:
            args.append(a)
        i += 1
    argv = args
    JSON_MODE = json_mode
    if cli_proxy:
        if "://" not in cli_proxy:
            cli_proxy = "http://" + cli_proxy
        if not cli_proxy.startswith(("http://", "https://")):
            die("--proxy must be http:// or https:// (e.g. http://127.0.0.1:8080)")
        _CLI_OVERRIDES["proxy"] = cli_proxy

    if not argv:
        if json_mode:
            die("--json needs a link, list or doctor")
        banner()
        guard_single_instance()
        ensure_requirements(auto_best)
        from grabcore.updatecheck import maybe_notify

        maybe_notify(proxy=config().get("proxy"))
        flow_platform_menu()
        return

    cmd = argv[0].lower()
    if cmd in ("-h", "--help", "-help", "help"):
        usage()
        return
    if cmd in ("-v", "--version"):
        print(f"{APP} {__version__}")
        return
    if cmd == "setup":
        from grabcore.setup import run_setup

        guard_single_instance()
        refresh = any(a in ("--refresh", "-r") for a in argv[1:])
        sys.exit(
            run_setup(
                assume_yes=auto_best,
                refresh=refresh,
                proxy=config().get("proxy"),
            )
        )
    if cmd in ("update", "upgrade"):
        from grabcore.setup import run_update

        guard_single_instance()
        sys.exit(
            run_update(
                argv[1] if len(argv) > 1 else "yt-dlp",
                proxy=config().get("proxy"),
            )
        )
    if cmd == "list":
        cmd_list(json_mode=json_mode)
        return
    if cmd == "doctor":
        from grabcore.doctor import run_doctor

        run_doctor(json_mode=json_mode)
        return
    if cmd == "resume":
        guard_single_instance()
        flow_resume(argv[1] if len(argv) > 1 else None)
        return
    if cmd == "config":
        cmd_config(argv[1:])
        return

    url = argv[0]
    if not url.lower().startswith(("http://", "https://")):
        if "." in url and " " not in url:
            url = "https://" + url
        else:
            die("that does not look like a link")
    if json_mode:
        global _JSON_REDIRECT
        _JSON_REDIRECT = True
        try:
            with contextlib.redirect_stdout(sys.stderr):
                files, failures = run_url(url, auto_best, want_playlist)
        except SystemExit as exc:
            _JSON_REDIRECT = False
            code = exc.code if isinstance(exc.code, int) else 1
            print(json.dumps({"ok": False, "error": _LAST_ERROR or "cancelled"}))
            raise SystemExit(code)
        finally:
            _JSON_REDIRECT = False
        emit_json_result(files, failures, want_playlist)
        return
    run_url(url, auto_best, want_playlist)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        print(color("\n  cancelled", YELLOW))
        sys.exit(130)
