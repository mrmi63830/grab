"""Source handling: platform detection, yt-dlp metadata, stream selection."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .util import human_size, tool_path

PLATFORMS = [
    ("YouTube", ("youtube.com", "youtu.be", "youtube-nocookie.com")),
    ("Instagram", ("instagram.com", "instagr.am")),
    ("X (Twitter)", ("x.com", "twitter.com", "t.co")),
    ("Threads", ("threads.net", "threads.com")),
    ("Facebook", ("facebook.com", "fb.watch", "fb.com")),
    ("TikTok", ("tiktok.com",)),
]


class YtdlpError(Exception):
    pass


def detect_platform(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return "Other"
    for name, domains in PLATFORMS:
        for d in domains:
            if host == d or host.endswith("." + d):
                return name
    return "Other"


def ytdlp_bin() -> str:
    found = tool_path("yt-dlp")
    if found:
        return found
    raise YtdlpError(
        "yt-dlp not found on PATH\n"
        "  Windows: winget install yt-dlp.yt-dlp\n"
        "  macOS:   brew install yt-dlp\n"
        "  Linux:   python3 -m pip install -U yt-dlp\n"
        "  or run:  grab setup"
    )


def _run_json(cmd: list[str], what: str) -> dict:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        msg = (proc.stderr or "").strip().splitlines()
        tail = " | ".join(msg[-3:]) if msg else "unknown error"
        raise YtdlpError(f"could not read {what}: {tail}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise YtdlpError(f"yt-dlp returned unreadable {what}") from exc


def _ytdlp_flags(
    cookies_from_browser: str | None = None, proxy: str | None = None
) -> list[str]:
    flags: list[str] = []
    if cookies_from_browser:
        flags += ["--cookies-from-browser", cookies_from_browser]
    if proxy:
        flags += ["--proxy", proxy]
    return flags


def fetch_info(
    url: str,
    cookies_from_browser: str | None = None,
    proxy: str | None = None,
) -> dict:
    cmd = [
        ytdlp_bin(),
        "-J",
        "--no-warnings",
        "--no-playlist",
        "--playlist-items",
        "1",
        "--no-progress",
        *_ytdlp_flags(cookies_from_browser, proxy),
        url,
    ]
    return _run_json(cmd, "video info")


def fetch_playlist(
    url: str,
    cookies_from_browser: str | None = None,
    proxy: str | None = None,
) -> dict:
    """Flat playlist listing - one cheap call, no per-video formats yet."""
    cmd = [
        ytdlp_bin(),
        "-J",
        "--flat-playlist",
        "--no-warnings",
        "--no-progress",
        *_ytdlp_flags(cookies_from_browser, proxy),
        url,
    ]
    return _run_json(cmd, "playlist info")


def playlist_entries(info: dict) -> list[dict]:
    """Video entries of a playlist, skipping non-video placeholders."""
    entries = []
    for entry in info.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("_type") == "playlist":
            continue
        target = entry_video_url(entry, info.get("webpage_url") or "")
        if target:
            entries.append(entry)
    return entries


def entry_video_url(entry: dict, playlist_url: str = "") -> str:
    """Best URL for a playlist entry; flat YouTube entries may only carry id."""
    for key in ("webpage_url", "url"):
        value = entry.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
    vid = entry.get("id")
    if vid and ("youtube" in playlist_url or entry.get("ie_key") == "Youtube"):
        return f"https://www.youtube.com/watch?v={vid}"
    return ""


def first_video(info: dict) -> tuple[dict, str | None]:
    """Turn a playlist result into its first video.

    grab downloads one video at a time, so a playlist link uses the first
    entry. Returns (info, note); note is None for a normal video.
    """
    if info.get("_type") != "playlist":
        return info, None
    entries = [entry for entry in info.get("entries") or [] if entry]
    if not entries:
        raise YtdlpError("this playlist is empty or unavailable")
    title = info.get("title") or "playlist"
    count = info.get("playlist_count") or len(entries)
    note = (
        f"playlist detected: {title} ({count} videos) - grab downloads one "
        "video at a time, using the first"
    )
    return entries[0], note


def is_youtube(info: dict) -> bool:
    ext = (info.get("extractor_key") or info.get("extractor") or "").lower()
    return "youtube" in ext


# --------------------------------------------------------------------------
# selection model
# --------------------------------------------------------------------------
@dataclass
class Stream:
    fmt: dict
    kind: str  # video | audio

    @property
    def size(self) -> int | None:
        return self.fmt.get("filesize") or self.fmt.get("filesize_approx")

    @property
    def is_direct(self) -> bool:
        proto = (self.fmt.get("protocol") or "").lower()
        return proto in ("https", "http")

    @property
    def format_id(self) -> str:
        return str(self.fmt.get("format_id"))


@dataclass
class Choice:
    label: str
    streams: list[Stream] = field(default_factory=list)
    kind: str = "av"  # av | audio | subs
    size: int | None = None
    note: str = ""


def _fmt_label(fmt: dict) -> str:
    height = fmt.get("height") or 0
    return f"{height}p" if height else (fmt.get("resolution") or "video")


def _vcodec_name(fmt: dict) -> str:
    v = (fmt.get("vcodec") or "").lower()
    if v.startswith("av01"):
        return "AV1"
    if v.startswith("vp9") or v.startswith("vp09"):
        return "VP9"
    if v.startswith("avc1") or v.startswith("h264"):
        return "H264"
    return v.split(".")[0].upper() or "?"


def _best_audio(formats: list[dict]) -> dict | None:
    audio = [
        f
        for f in formats
        if f.get("acodec") not in (None, "none")
        and f.get("vcodec") in (None, "none")
    ]
    if not audio:
        return None
    # prefer m4a for mp4 output, then highest bitrate
    def key(f):
        m4a = 1 if (f.get("ext") == "m4a" or "mp4a" in (f.get("acodec") or "")) else 0
        return (m4a, f.get("abr") or 0, f.get("tbr") or 0)

    return max(audio, key=key)


def build_youtube_choices(info: dict) -> list[Choice]:
    formats = [f for f in info.get("formats") or [] if f.get("url")]
    audio_fmt = _best_audio(formats)
    audio_size = None
    if audio_fmt:
        audio_size = audio_fmt.get("filesize") or audio_fmt.get("filesize_approx")

    video_only = [
        f
        for f in formats
        if f.get("vcodec") not in (None, "none")
        and f.get("acodec") in (None, "none")
        and (f.get("height") or 0) > 0
    ]
    progressive = [
        f
        for f in formats
        if f.get("vcodec") not in (None, "none")
        and f.get("acodec") not in (None, "none")
    ]

    by_height: dict[int, list[dict]] = {}
    for f in video_only:
        by_height.setdefault(int(f["height"]), []).append(f)

    choices: list[Choice] = []
    heights = sorted(by_height.keys(), reverse=True)

    for height in heights:
        group = by_height[height]
        picked: list[dict] = []
        # one entry per distinct codec family, AV1 first (best quality/size)
        seen_codecs: set[str] = set()
        for f in sorted(
            group,
            key=lambda x: (
                0 if (x.get("vcodec") or "").startswith("av01") else
                1 if (x.get("vcodec") or "").startswith(("vp9", "vp09")) else 2,
                -(x.get("tbr") or 0),
            ),
        ):
            codec = _vcodec_name(f)
            if codec in seen_codecs:
                continue
            seen_codecs.add(codec)
            picked.append(f)
        for f in picked:
            streams = [Stream(f, "video")]
            size = f.get("filesize") or f.get("filesize_approx")
            if audio_fmt:
                streams.append(Stream(audio_fmt, "audio"))
                if size and audio_size:
                    size += audio_size
            label = (
                f"{height}p  {_vcodec_name(f):<4}  "
                f"{human_size(f.get('filesize') or f.get('filesize_approx'))}"
            )
            if audio_fmt:
                label += f" + audio {human_size(audio_size)}"
            if size:
                label += f"   ~{human_size(size)} total"
            choices.append(Choice(label=label, streams=streams, size=size))

    # progressive fallback (single file, usually low res)
    if progressive:
        best_prog = max(
            progressive,
            key=lambda f: ((f.get("height") or 0), (f.get("tbr") or 0)),
        )
        size = best_prog.get("filesize") or best_prog.get("filesize_approx")
        choices.append(
            Choice(
                label=(
                    f"{_fmt_label(best_prog)}  single file (video+audio)  "
                    f"{human_size(size)}"
                ),
                streams=[Stream(best_prog, "av")],
                size=size,
                note="one file, no merge",
            )
        )

    if audio_fmt:
        choices.append(
            Choice(
                label=(
                    f"Audio only  {audio_fmt.get('ext', 'm4a')} "
                    f"{int(audio_fmt.get('abr') or 0)} kbps  {human_size(audio_size)}"
                ),
                streams=[Stream(audio_fmt, "audio")],
                kind="audio",
                size=audio_size,
            )
        )

    if has_subtitles(info):
        choices.append(
            Choice(label="Subtitles only  (download .srt)", kind="subs", note="subs")
        )
    return choices


def has_subtitles(info: dict) -> bool:
    subs = info.get("subtitles") or {}
    return any(subs.get(k) for k in ("en", "ur", "hi"))


def build_generic_choice(info: dict, allow_merge: bool = True) -> Choice | None:
    """Non-YouTube: always the best available, no questions asked.

    With allow_merge=False only single-file formats are returned, so the
    download works without ffmpeg. Returns None when no such format exists.
    """
    formats = [f for f in info.get("formats") or [] if f.get("url")]

    progressive = [
        f
        for f in formats
        if f.get("vcodec") not in (None, "none")
        and f.get("acodec") not in (None, "none")
    ]
    if progressive:
        best = max(
            progressive,
            key=lambda f: (
                (f.get("height") or 0),
                (f.get("tbr") or 0),
                (f.get("filesize") or f.get("filesize_approx") or 0),
            ),
        )
        size = best.get("filesize") or best.get("filesize_approx")
        height = best.get("height")
        res = f"{height}p" if height else (best.get("resolution") or "best")
        return Choice(
            label=f"Best available  {res}  {human_size(size)}",
            streams=[Stream(best, "av")],
            size=size,
        )

    # separate video + audio
    if not allow_merge:
        return None
    video_only = [
        f
        for f in formats
        if f.get("vcodec") not in (None, "none")
        and f.get("acodec") in (None, "none")
    ]
    audio_fmt = _best_audio(formats)
    if video_only:
        best = max(
            video_only,
            key=lambda f: ((f.get("height") or 0), (f.get("tbr") or 0)),
        )
        streams = [Stream(best, "video")]
        size = best.get("filesize") or best.get("filesize_approx")
        if audio_fmt:
            streams.append(Stream(audio_fmt, "audio"))
            a_size = audio_fmt.get("filesize") or audio_fmt.get("filesize_approx")
            if size and a_size:
                size += a_size
        height = best.get("height")
        res = f"{height}p" if height else "best"
        return Choice(
            label=f"Best available  {res}  {human_size(size)}",
            streams=streams,
            size=size,
        )

    if formats:
        best = formats[0]
        size = best.get("filesize") or best.get("filesize_approx")
        return Choice(
            label=f"Best available  {human_size(size)}",
            streams=[Stream(best, "av")],
            size=size,
        )
    raise YtdlpError("no downloadable formats found")


def guess_title(info: dict) -> str:
    return (
        info.get("title")
        or info.get("fulltitle")
        or info.get("id")
        or "video"
    )
