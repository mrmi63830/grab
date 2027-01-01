# Project structure

`grab` is two command-line tools built on one shared library:

- **`grab`** — video and audio downloads from any site `yt-dlp` supports.
- **`ograb`** — Ollama model downloads.

Both use the same segmented download engine, the same state format and the
same progress display.

## Tree

```
grab/
├─ grab.py              video downloader CLI
├─ ograb.py             Ollama model downloader CLI
├─ grabcore/            shared library used by both CLIs
│  ├─ __init__.py       version string
│  ├─ doctor.py         `grab doctor` - local diagnostics, no network
│  ├─ engine.py         segmented downloader + resume engine
│  ├─ lock.py           single-instance lock (one download at a time)
│  ├─ setup.py          requirement check + yt-dlp / ffmpeg install/update
│  ├─ sources.py        platform detection, yt-dlp, quality choices
│  ├─ state.py          download history + per-chunk state helpers
│  ├─ ui.py             colors, arrow-key menus, single-line progress
│  ├─ updatecheck.py    weekly startup hint for a newer yt-dlp
│  └─ util.py           config, default paths, size formatting, filename templates
├─ tests/               stdlib unittest suite
├─ .github/workflows/   CI: Windows + macOS + Linux, Python 3.10 and 3.13
├─ .github/ISSUE_TEMPLATE/  bug report form + security contact link
├─ install.ps1          Windows installer (PowerShell)
├─ install.sh           macOS / Linux installer (POSIX sh)
├─ docs/preview.svg     terminal preview used in the README
├─ CONTRIBUTING.md      dev setup, tests, style, PR rules
├─ SECURITY.md          private vulnerability reporting and scope
├─ LICENSE              MIT license
├─ README.md            overview, install, quick start
├─ REQUIREMENTS.md      dependencies, grab setup, manual install
├─ STRUCTURE.md         this file
└─ COMMANDS.md          complete command reference
```

## Entry points

### `grab.py`

The video CLI. It owns everything the user sees:

- parses `grab`, `grab <url>`, `grab setup`, `grab update`, `grab list`,
  `grab resume`, `grab config`, `grab doctor`, plus `--proxy URL`, `--json`
  and `--playlist` anywhere on the command line;
- takes the single-instance lock before anything that downloads or installs
  tools, so two terminals cannot race the same file;
- before a download, checks `yt-dlp` / `ffmpeg` and offers to install what is
  missing (`grab setup`, or automatic with `-y`);
- prints a one-line update hint at startup from the weekly-cached check;
- shows the platform menu and asks for a link;
- fetches metadata through `grabcore.sources`;
- builds the YouTube quality menu (720p / 480p / 360p / audio / subtitles) or
  picks the best video + audio for every other site;
- checks `history.json` for the same link and offers resume / download again /
  show in Explorer;
- runs `preflight()` before downloading: `yt-dlp` must exist, and `ffmpeg`
  must exist when video and audio have to be merged;
- downloads each stream through `grabcore.engine`;
- renders the output name from the configured `filename` template, merges
  video + audio with ffmpeg, saves subtitles;
- in playlist mode (`--playlist` or "Download all videos"), lists the playlist
  flat, then repeats the single-video flow per entry at best quality, skipping
  finished videos, resuming partial ones and collecting failures;
- emits JSON instead of human text for `--json` on `list`, `doctor` and downloads (human logs redirected to stderr, one document on stdout);
- writes the final status and path to history.

### `ograb.py`

The Ollama CLI. It talks to the Ollama registry instead of yt-dlp:

- parses `ograb`, `ograb <model>[:tag]`, `ograb list`, `ograb resume`,
  `ograb rm <model>[:tag]`, plus `--proxy URL` and `--json` (for `list`);
- fetches the manifest from `registry.ollama.ai`, falling back to
  `ollama.com` (three attempts per host on transient network errors; HTTP 4xx
  except 429 moves straight to the next host);
- downloads every blob (config + layers) with the shared engine;
- verifies each blob against its SHA-256 digest;
- writes the manifest atomically (temp file + replace) to both layouts Ollama
  uses (`manifests/registry.ollama.ai/...` and `manifests-v2/ollama.com/...`);
- `ograb rm` deletes the model's manifests in both layouts, scans every
  remaining manifest and deletes only blobs no other model references;
- records progress in `%LOCALAPPDATA%\grab\ollama\`.

## Shared library

| Module | Responsibility | Change it when... |
| --- | --- | --- |
| `grabcore/engine.py` | Splits a stream into chunks, runs worker threads, persists offsets, retries failures, falls back to single stream, verifies the final size | transfer, retry or resume logic changes |
| `grabcore/doctor.py` | Collects version, tool paths, config, lock and last errors for `grab doctor`; never touches the network | diagnostics output changes |
| `grabcore/setup.py` | Checks Python / yt-dlp / ffmpeg, installs missing tools into `%LOCALAPPDATA%\grab\bin`, swaps updated binaries atomically, extracts ffmpeg | a download URL or install step changes |
| `grabcore/lock.py` | One PID lock for `grab` and `ograb`; a stale lock from a crashed process is taken over | the concurrency rule changes |
| `grabcore/sources.py` | Maps hosts to platform names, reads `yt-dlp -J` metadata, builds quality choices, lists subtitles, runs yt-dlp for streaming manifests | a new site or quality rule is needed |
| `grabcore/state.py` | Loads/saves `history.json` (last 300 entries) and `<file>.grabjson` chunk maps | the state format changes |
| `grabcore/ui.py` | ANSI colors, the `msvcrt` arrow-key selector, the single-line progress bar | output or menus look different |
| `grabcore/updatecheck.py` | Weekly-cached "newer yt-dlp available" check; never raises, never installs | the update hint or its interval changes |
| `grabcore/util.py` | Config defaults, `%LOCALAPPDATA%\grab` paths, `human_size`, filename sanitising and template rendering, Windows ANSI setup | defaults, template fields or platform paths change |

## Tests

No third-party test runner; `unittest` from the standard library:

```sh
python -m unittest discover -s tests -v
```

The engine tests start a local HTTP server and cover chunk-level resume, a retry
that must continue from the saved offset, the no-range single-stream fallback
and a download through a proxy. The rest cover state files, the single-instance
lock, setup/update swapping and checksum checks, the playlist helpers and
per-entry error handling, filename templates, the update-check cache, `ograb rm`
keeping shared blobs, `grab doctor` and CLI behaviour. CI runs the same command
on Windows, macOS and Linux with Python 3.10 and 3.13.

## How the engine works

1. `probe()` sends `Range: bytes=0-0` to learn the total size and whether the
   server supports byte ranges.
2. `_plan_chunks()` aims for about 64 chunks, each 1–8 MB:
   `{"i": 0, "start": 0, "end": 1048576, "done": 0}`.
3. Worker threads request `Range: bytes=<start+done>-<end-1>` and write each
   block at its own offset. Each chunk tracks its own `done` counter.
4. All chunks share one file handle; writes are guarded by a lock.
5. State is written to `<file>.grabjson` every two seconds.
6. A failed or short chunk retries with backoff (2, 4, 8 … up to 16 seconds),
   always from its own offset. After `retries` failures the download stops and
   the entry is marked `error`.
7. If the server ignores ranges, the engine switches to a plain single stream
   and still verifies the final size.
8. On success the `.grabjson` file is deleted and the size is checked against
   the expected total.

## State files

### `%LOCALAPPDATA%\grab\history.json`

A list of download records, newest last, capped at 300 entries. One record:

```json
{
  "id": "a1b2c3d4",
  "url": "https://youtu.be/XXXX",
  "title": "Video title",
  "platform": "YouTube",
  "status": "done",
  "path": "C:\\Users\\<you>\\Documents\\Download vids\\Video title.mp4",
  "size": 123456789,
  "streams": [
    {"kind": "video", "format_id": "137", "file": "..."},
    {"kind": "audio", "format_id": "140", "file": "..."}
  ],
  "created": 1763000000.0,
  "updated": 1763000123.0
}
```

`status` is `downloading`, `incomplete`, `error` or `done`.

### `<file>.grabjson`

Saved next to a partially downloaded file:

```json
{
  "version": 1,
  "total": 73400320,
  "url": "https://...",
  "chunks": [
    {"i": 0, "start": 0, "end": 1048576, "done": 1048576},
    {"i": 1, "start": 1048576, "end": 2097152, "done": 512000}
  ]
}
```

A file is complete only when this state file is gone. That is why deleting a
`.grabjson` file makes the download start over, and why a preallocated file
with the right size is not treated as finished.

### `%LOCALAPPDATA%\grab\ollama\library_<model>__<tag>.json`

The `ograb` work record: status, registry host, blob list (digest + size) and
the last error. `ograb list` uses it to show partial models.

### `%LOCALAPPDATA%\grab\update-check.json`

The weekly yt-dlp version cache: `{"checked": <unix time>, "latest": "<version>"}`.
One GitHub request per 7 days; an offline failure updates `checked` too, so the
next start does not wait again.

## Runtime data

| What | Where | Safe to delete? |
| --- | --- | --- |
| Downloaded videos | `C:\Users\<you>\Documents\Download vids` | yes |
| In-progress video parts | `<dest>\.grab-tmp\<id>\` | no — loses resume data |
| Config + history | `%LOCALAPPDATA%\grab\` | yes — resets settings/history |
| Update-check cache | `%LOCALAPPDATA%\grab\update-check.json` | yes — next start re-checks |
| Single-instance lock | `%LOCALAPPDATA%\grab\grab.lock` | yes — only when no download is running |
| Downloaded tools (`grab setup`) | `%LOCALAPPDATA%\grab\bin\` | yes — run `grab setup` to restore |
| Chunk progress | `<file>.grabjson` | no — loses resume data |
| Ollama blobs | `%USERPROFILE%\.ollama\models\blobs\` | no — breaks installed models |
| Ollama manifests | `%USERPROFILE%\.ollama\models\manifests*\` | no — hides models from `ollama list` |
| Ollama work records | `%LOCALAPPDATA%\grab\ollama\` | yes — only affects `ograb list` |

## End-to-end flow

### `grab <url>`

1. Detect the platform from the host name.
2. Check requirements: if `yt-dlp` or `ffmpeg` is missing, offer `grab setup`
   (`-y` installs without asking).
3. Ask `yt-dlp` for metadata (title, formats, sizes, subtitles, cookies). A
   playlist link asks: first video, all videos, or cancel; without a TTY or
   with `-y` it takes the first video, and `--playlist` always takes all. A
   live stream warns before recording, and an upcoming stream is refused.
4. Build the quality list. YouTube shows the arrow-key menu; other sites take
   the best video + audio automatically. With `--json` nothing waits for
   input: pair it with `-y` to pick the best quality.
5. Check history for the same URL.
6. Run preflight: `yt-dlp` must exist. If `ffmpeg` is missing, merge-only
   choices are hidden and only single-file formats are offered, so a download
   still works (usually 360p/720p on YouTube).
7. Create `.grab-tmp/<id>/` and download each stream with the engine.
8. Merge video + audio into one MP4 with ffmpeg (or move a single stream).
9. Save subtitles if `en`, `ur` or `hi` exist.
10. Move the result to the destination folder and update history.

In playlist mode, steps 2–4 for each entry become: skip if history has a done
file for that URL, fetch info for the entry, choose the best format, run the
same download path; any `YtdlpError` / `DownloadError` is recorded and the next
entry starts. The summary lists every failed entry with its error.

### `ograb <model>`

1. Fetch the manifest (registry.ollama.ai, then ollama.com, retrying transient
   network failures).
2. List every blob: config + model layers; check free disk space for the bytes
   not already on disk.
3. Download each blob into `~/.ollama/models/blobs/` with the engine.
4. Verify the SHA-256 digest.
5. Write the manifest atomically in both Ollama layouts.
6. Mark the work record `done` — the model now appears in `ollama list`.

## Where to change what

| Goal | File |
| --- | --- |
| Support a new site's host name | `grabcore/sources.py` → `PLATFORMS` |
| Change quality options or size labels | `grabcore/sources.py` → `build_youtube_choices` |
| Change chunk size, retries or backoff | `grabcore/engine.py` |
| Change proxy handling in the engine | `grabcore/engine.py` → `build_opener` |
| Change default connections, retries or save folder | `grabcore/util.py` → `DEFAULT_CONFIG` |
| Change filename template fields (or default template) | `grabcore/util.py` → `FILENAME_FIELDS` / `DEFAULT_CONFIG` |
| Change the update hint interval or endpoint | `grabcore/updatecheck.py` |
| Change dependency download URLs or install steps | `grabcore/setup.py` |
| Change what `grab doctor` reports | `grabcore/doctor.py` |
| Add a new `grab` subcommand | `grab.py` → `main()` |
| Change colors, menus or the progress line | `grabcore/ui.py` |
| Change Ollama registry hosts or manifest layout | `ograb.py` |

## Design constraints

- **Standard library only.** Both CLIs import nothing outside Python itself;
  `yt-dlp` and `ffmpeg` are external programs, not Python packages.
- **Windows-first.** Arrow-key menus use `msvcrt`; the installer writes
  `.cmd` shims. The Python code itself runs elsewhere.
- **Safe writes.** History, chunk state and Ollama manifests are written to a
  temporary file and then replaced, so a crash cannot leave half-written JSON.
- **One download at a time.** `grab` and `ograb` share a PID lock. A lock left
  by a crashed process is detected and reused instead of blocking forever.
- **Updates are atomic.** A new `yt-dlp` is downloaded beside the old one and
  swapped only after it runs; an interrupted update keeps the working copy.
- **Downloads are verified.** `yt-dlp` is checked against the SHA-256 in its
  release's `SHA2-256SUMS` before it is installed; ffmpeg passes 7-Zip's
  archive test before extraction. A bad download never replaces a good tool.
- **Playlists are sequential.** A playlist link is reduced to its first entry
  in single-video mode; `--playlist` (or the menu's "Download all videos")
  downloads one video at a time at best quality and keeps going past failures.
  Live streams are announced, upcoming ones refused.
- **Hints never block.** The weekly update check has a short timeout, is
  cached, and failures are silent; it never installs anything.
- **No silent restarts.** A download only starts from zero when there is no
  state file; otherwise it continues from the saved offsets.
- **Two manifest layouts.** Ollama versions differ in where they look for
  manifests, so `ograb` writes both.
