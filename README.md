# grab

Resumable, segmented video downloader for YouTube, Instagram, X, Threads,
Facebook, TikTok and any other site `yt-dlp` supports.

It also ships **`ograb`**, the same resumable engine for Ollama models.

**All commands and usage: see [COMMANDS.md](COMMANDS.md).**

## Install

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

Then open a **new** terminal and run `grab` from anywhere.

Requirements (already on this machine): `python`, `yt-dlp`, `ffmpeg`.

## Usage

```powershell
grab                              # pick platform -> paste link -> pick quality
grab <url>                        # platform detected from the link
grab -y <url>                     # skip menus, best quality
grab list                         # downloads + progress
grab resume                       # continue every unfinished download
grab resume <id>                  # continue one specific download
grab config                       # show settings
grab config set connections 24    # more parallel connections
grab config set cookies_from_browser chrome
```

## ograb — Ollama models

```powershell
ograb                    # top 3 models, more models, or type a name
ograb llama3.2:3b        # download a specific model
ograb list               # installed + partial models
ograb resume             # continue partial downloads
```

`ograb` checks that Ollama is installed, downloads every blob in parallel
chunks straight into `~/.ollama/models`, verifies each blob with SHA-256, and
writes the manifest so the model shows up in `ollama list`. A download that
stops halfway continues from the exact byte it stopped at.

## Behaviour

| Site | Quality |
| --- | --- |
| YouTube (videos / shorts) | arrow-key menu, sizes shown, you pick |
| Instagram, X, Threads, Facebook, TikTok, other | highest quality, no prompts |

Video and audio are downloaded as separate streams and muxed into one MP4.
Subtitles (`en`, `ur`, `hi`) are saved as `.srt` when available.

## How the download engine works

* Every stream is split into fixed-size chunks (1–8 MB) and pulled with
  16 parallel range requests (configurable).
* Each chunk tracks how many of its own bytes are already on disk. State is
  written next to the file as `<name>.grabjson` every couple of seconds.
* If the network drops, the PC shuts down, or the process is killed, the next
  run requests **only the missing bytes**. Nothing restarts from zero and no
  healthy chunk is re-fetched.
* Chunks that come back short or fail are retried with backoff, always
  continuing from their own offset. After 6 failed attempts the download
  stops and the entry is marked `error` in `grab list`.

## Files

* Videos: `C:\Users\meji1\Documents\Download vids`
* In-progress parts: `...\Download vids\.grab-tmp\<id>\`
* State / history: `%LOCALAPPDATA%\grab\`
* Ollama blobs: `%USERPROFILE%\.ollama\models\blobs\`
* Ollama download records: `%LOCALAPPDATA%\grab\ollama\`

Do not delete `.grab-tmp` while a download is unfinished — that removes the
progress information. The same applies to a `<blob>.grabjson` file of a
partial model download.

## Notes

* YouTube stream URLs expire after a few hours. `grab resume` re-requests
  fresh URLs automatically, so just run it again.
* If the chosen formats no longer exist (e.g. a live stream that ended),
  start the download again with `grab <url>`.
* Instagram and X often require a logged-in session; set
  `cookies_from_browser` once and grab reads cookies straight from the browser.
