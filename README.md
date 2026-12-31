# grab

A resumable, segmented downloader for videos — and for Ollama models.

`grab` works with YouTube, Instagram, X (Twitter), Threads, Facebook, TikTok
and any other site supported by [yt-dlp](https://github.com/yt-dlp/yt-dlp).
`ograb` uses the same engine to install Ollama models.

If the connection drops, the PC sleeps, or you press Ctrl+C, the next run
continues from the exact byte that was saved — never from zero.

![grab terminal preview](docs/preview.svg)

*Preview — same text and layout the CLI prints.*

## Features

- **Parallel chunks** — files are split into 1–8 MB chunks and fetched with
  16 connections by default (configurable 1–32).
- **Chunk-level resume** — `grab resume` / `ograb resume`; finished chunks are
  never downloaded again.
- **YouTube quality menu** — 720p / 480p / 360p / audio only / subtitles, with
  file sizes. Every other site gets the best quality automatically.
- **Duplicate link detection** — offers resume, download again, or open the
  file that was already downloaded.
- **Full playlists** — `grab --playlist <link>` (or the playlist menu) saves
  every video at best quality, one after another; finished videos are skipped,
  partial ones resume, failures are listed at the end without stopping the run.
- **Custom filenames** — `grab config set filename "{date} - {title} [{id}]"`;
  fields: `{title}`, `{id}`, `{platform}`, `{uploader}`, `{date}`, `{height}`.
- **Proxy** — `grab config set proxy http://127.0.0.1:8080` (or `--proxy URL`
  for one command). Covers the engine, yt-dlp, setup/update and `ograb`.
- **Scriptable output** — `grab list --json`, `grab doctor --json` and
  `grab --json <link>`: logs go to stderr, one JSON document on stdout.
- **Update hint** — one quiet line at startup when a newer yt-dlp exists
  (checked at most once a week; `grab config set check_updates false` turns it
  off).
- **Subtitles** — `en`, `ur`, `hi` are saved as `.srt` when available.
- **One MP4** — video and audio are merged with ffmpeg.
- **Preflight checks** — a missing `yt-dlp` stops the command before the
  download starts, not after it finishes. Without `ffmpeg`, merge-only
  qualities are hidden and a single-file format is downloaded instead.
- **Ollama models** — every blob is SHA-256 verified and the manifest is
  written, so the model shows up in `ollama list` immediately. `ograb rm`
  removes a model and only the blobs no other model uses.
- **Single-line progress** — the line updates in place instead of scrolling.
- **Self-update** — `grab update` replaces `yt-dlp` when a site changes,
  without touching your config or downloads.
- **One instance** — a second download is refused instead of racing the same
  output file.
- **Honest limits** — a live stream warns before recording; upcoming streams
  are refused.
- **`grab doctor`** — versions, tool paths, lock state and the last errors in
  one screen, with no network calls. Paste it into a bug report.

## Requirements

`grab setup` checks everything and downloads what is missing:

- **Python 3.10+** — already running when you start grab
- **`yt-dlp`** — fetched automatically
- **`ffmpeg`** — fetched automatically on Windows; needed for HD merge
- **Ollama** — optional, only to run the models

Versions, manual commands, sizes and offline behaviour:
**[REQUIREMENTS.md](REQUIREMENTS.md)**.

## Install

### Get the code

- **Download the latest release** — open
  https://github.com/mrmi63830/grab/releases/latest and pick
  `Source code (zip)`, then unpack it.
- **Or clone** the repository:

  ```sh
  git clone https://github.com/mrmi63830/grab.git
  cd grab
  ```

The installers expect the repository folder (the one containing `grab.py`).

### Windows

From the repository folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### macOS / Linux

From the repository folder:

```sh
chmod +x install.sh
./install.sh
```

Both installers create global `grab` / `ograb` commands (`%LOCALAPPDATA%\grab\bin`
on Windows, `~/.local/bin` on macOS/Linux). Open a **new** terminal afterwards.
If `~/.local/bin` is not on your PATH, `install.sh` prints the single `export`
line to add.

You can also run the tools without installing:

```sh
python grab.py "https://youtu.be/XXXX"    # python3 on macOS/Linux
python ograb.py llama3.2:3b
```

## Quick start

```powershell
grab setup                        # check + install yt-dlp / ffmpeg
grab update                       # refresh yt-dlp when a site stops working
grab                              # platform menu → paste link → quality
grab "https://youtu.be/XXXX"      # platform detected from the link
grab -y "https://youtu.be/XXXX"   # no menus, best quality
grab --playlist "https://youtube.com/playlist?list=XXXX"  # every video
grab --json -y "https://youtu.be/XXXX"  # one JSON result on stdout
grab list                         # downloads and progress
grab resume                       # continue every unfinished download
grab doctor                       # versions, paths and last errors
grab config set filename "{date} - {title}"  # output name template
ograb llama3.2:3b                 # install an Ollama model
ograb rm llama3.2:3b              # remove it + blobs nothing else uses
```

## Documentation

| Document | Contents |
| --- | --- |
| **[REQUIREMENTS.md](REQUIREMENTS.md)** | What is needed, what `grab setup` installs, manual commands, sizes |
| **[COMMANDS.md](COMMANDS.md)** | Every command, config key, troubleshooting row and file path |
| **[STRUCTURE.md](STRUCTURE.md)** | Project layout, what each file does, data flow, state files |

## Project layout (short)

```
grab/
├─ grab.py          video downloader CLI
├─ ograb.py         Ollama model downloader CLI
├─ grabcore/        shared engine and helpers
├─ tests/           unittest suite, no third-party runner
├─ .github/         CI + bug report template
├─ install.ps1      Windows installer
├─ install.sh       macOS / Linux installer
├─ docs/preview.svg terminal preview used above
├─ CONTRIBUTING.md  dev setup, tests, style
├─ SECURITY.md      private vulnerability reporting
├─ REQUIREMENTS.md  dependencies and grab setup
├─ COMMANDS.md      complete command reference
└─ STRUCTURE.md     architecture and file map
```

Which module does what, where downloads are stored, what a `.grabjson` file
contains and how a download flows end to end: see **[STRUCTURE.md](STRUCTURE.md)**.

## Contributing

Bug reports and pull requests are welcome — see
**[CONTRIBUTING.md](CONTRIBUTING.md)**. Report security issues privately via
**[SECURITY.md](SECURITY.md)**.

## Legal

grab downloads publicly available media for personal use. Respect each site's
terms of service and the copyright of the content you download. grab does not
bypass DRM or paywalls. You are responsible for how you use it.

## License

MIT — see **[LICENSE](LICENSE)**.
