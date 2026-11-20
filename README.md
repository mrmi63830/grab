# grab

A resumable, segmented downloader for videos — and for Ollama models.

`grab` works with YouTube, Instagram, X (Twitter), Threads, Facebook, TikTok
and any other site supported by [yt-dlp](https://github.com/yt-dlp/yt-dlp).
`ograb` uses the same engine to install Ollama models.

If the connection drops, the PC sleeps, or you press Ctrl+C, the next run
continues from the exact byte that was saved — never from zero.

## Features

- **Parallel chunks** — files are split into 1–8 MB chunks and fetched with
  16 connections by default (configurable 1–32).
- **Chunk-level resume** — `grab resume` / `ograb resume`; finished chunks are
  never downloaded again.
- **YouTube quality menu** — 720p / 480p / 360p / audio only / subtitles, with
  file sizes. Every other site gets the best quality automatically.
- **Duplicate link detection** — offers resume, download again, or open the
  file that was already downloaded.
- **Subtitles** — `en`, `ur`, `hi` are saved as `.srt` when available.
- **One MP4** — video and audio are merged with ffmpeg.
- **Ollama models** — every blob is SHA-256 verified and the manifest is
  written, so the model shows up in `ollama list` immediately.
- **Single-line progress** — the line updates in place instead of scrolling.

## Requirements

| Tool | Used by | Notes |
| --- | --- | --- |
| Python 3.10+ | both | standard library only — no `pip install` needed |
| `yt-dlp` on PATH | `grab` | fetches metadata and stream URLs |
| `ffmpeg` on PATH | `grab` | merges video + audio into one MP4 |
| Ollama | optional | `ograb` stores models without it; needed to run them |

Windows is the main target (the installer creates `.cmd` shims); the Python
code itself is cross-platform.

## Install

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

The script writes `grab.cmd` and `ograb.cmd` into
`%LOCALAPPDATA%\grab\bin` and adds that folder to your user PATH. Open a
**new** terminal afterwards.

## Quick start

```powershell
grab                              # platform menu → paste link → quality
grab "https://youtu.be/XXXX"      # platform detected from the link
grab -y "https://youtu.be/XXXX"   # no menus, best quality
grab list                         # downloads and progress
grab resume                       # continue every unfinished download
ograb llama3.2:3b                 # install an Ollama model
```

## Documentation

| Document | Contents |
| --- | --- |
| **[COMMANDS.md](COMMANDS.md)** | Every command, config key, troubleshooting row and file path |
| **[STRUCTURE.md](STRUCTURE.md)** | Project layout, what each file does, data flow, state files |

## Project layout (short)

```
grab/
├─ grab.py        video downloader CLI
├─ ograb.py       Ollama model downloader CLI
├─ grabcore/      shared engine and helpers
├─ install.ps1    creates the global commands
├─ COMMANDS.md    complete command reference
└─ STRUCTURE.md   architecture and file map
```

Which module does what, where downloads are stored, what a `.grabjson` file
contains and how a download flows end to end: see **[STRUCTURE.md](STRUCTURE.md)**.
