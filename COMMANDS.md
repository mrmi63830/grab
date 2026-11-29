# grab — Complete Command Reference

Every command works from any folder (global `grab` command).

---

## 1. Download

| Command | Description |
| --- | --- |
| `grab` | Show platform list → paste link → choose quality → download |
| `grab <link>` | Platform is detected from the link |
| `grab -y <link>` | No menus, best quality |
| `grab --best <link>` | Same as `-y` |

### Examples

```powershell
grab
grab "https://www.youtube.com/watch?v=PO5OOi1kWqo"
grab "https://youtube.com/shorts/XXXXXXX"
grab "https://www.instagram.com/reel/XXXXXXX/"
grab "https://x.com/user/status/XXXXXXX"
grab "https://www.threads.net/@user/post/XXXXXXX"
grab "https://fb.watch/XXXXXXX"
grab "https://vm.tiktok.com/XXXXXXX"
grab -y "https://www.youtube.com/watch?v=XXXXXXX"
```

---

## 2. Duplicate link check

`grab` remembers every link it has seen in `%LOCALAPPDATA%\grab\history.json`.

When you pass a link that is already in history:

**Already finished**

```
already downloaded:
Me at the zoo
C:\Users\<you>\Documents\Download vids\Me at the zoo.mp4  (521 KB)

What do you want?
> Show in Explorer
  Download again
  Cancel
```

**Partially downloaded**

```
this link was already started:
Big Buck Bunny 60fps 4K - Official Blender Foundation Short Film
progress: 20%  (138 MB / 679 MB)
last active: 11 Nov 2026 20:11

What do you want?
> Resume from 20%
  Start over (delete partial data)
  Cancel
```

With `-y` (or when not running interactively) it resumes automatically
without asking. Use `grab list` to review everything.

---

## 3. Manage

| Command | Description |
| --- | --- |
| `grab list` | All downloads with progress % |
| `grab resume` | Continue every unfinished download |
| `grab resume <id>` | Continue one specific download |

Resume continues from the bytes already on disk. Nothing restarts from zero.

```powershell
grab list
grab resume
grab resume a1b2c3d4
```

---

## 4. Config

| Command | Description |
| --- | --- |
| `grab config` | Show current settings |
| `grab config set connections 24` | Parallel connections (1–32, default 16) |
| `grab config set retries 8` | Chunk retry attempts (default 6) |
| `grab config set dest "D:\Videos"` | Change save folder |
| `grab config set cookies_from_browser chrome` | Browser cookies (chrome / edge / firefox / brave / opera) |

```powershell
grab config
grab config set connections 24
grab config set dest "D:\Videos"
grab config set cookies_from_browser chrome
```

---

## 5. Help

```powershell
grab --help
grab --version
grab doctor       # versions, tool paths, lock state, last errors
```

---

## 6. Install / Update

**First-time setup** — checks Python, `yt-dlp` and `ffmpeg`, downloads what is
missing into `%LOCALAPPDATA%\grab\bin`:

```powershell
grab setup          # asks before downloading
grab setup --yes    # no prompt
```

**Updating tools** — sites change, so `yt-dlp` needs refreshing now and then:

```powershell
grab update          # yt-dlp (the usual fix when a link stops working)
grab update ffmpeg   # Windows: replace the ffmpeg build
grab update all      # both
grab setup --refresh # update yt-dlp while checking every requirement
```

An interrupted update keeps the old working binary; run the same command again
to resume. On macOS/Linux, `grab update ffmpeg` prints the package-manager
command instead.

`yt-dlp` is checked against the SHA-256 published in the same release before it
replaces the working copy. A mismatch deletes the bad download and stops.

**Doctor** — one screen with versions, tool paths, config, lock state and the
last errors. It makes no network calls:

```powershell
grab doctor
```

Paste its output into a bug report; the issue template asks for it.

Then install the global commands.

**Windows** (from the repository folder):

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

**macOS / Linux** (from the repository folder):

```sh
chmod +x install.sh
./install.sh
```

Open a **new terminal** after installing.

Requirements: `python` 3.10+, `yt-dlp`, `ffmpeg`. `grab setup` installs
`yt-dlp` (all platforms) and `ffmpeg` (Windows) without admin rights; other
platforms use their package manager. Details: [REQUIREMENTS.md](REQUIREMENTS.md).

---

## 7. Behavior

| Site | Quality |
| --- | --- |
| YouTube (videos / shorts) | Arrow-key menu — 720p / 480p / 360p / audio / subtitles, with sizes |
| Instagram, X, Threads, Facebook, TikTok, other | Highest quality, no questions asked |
| Playlist link | First video only — grab downloads one video at a time |
| Live stream | Warns, then records until Ctrl+C; upcoming streams are refused |

- **Ctrl+C** stops the download and saves progress.
- **Subtitles** (`en`, `ur`, `hi`) are saved as `.srt` when available.
- Video and audio are downloaded separately and merged into **MP4**.
- A pure playlist is fetched with `--playlist-items 1`; if the first entry has
  no formats yet, grab fetches that one video before asking for quality.

---

## 8. Files and folders

| Item | Path |
| --- | --- |
| Downloaded videos | `%USERPROFILE%\Documents\Download vids` |
| In-progress parts | `...\Download vids\.grab-tmp\` |
| Config + history | `%LOCALAPPDATA%\grab\` |
| Single-instance lock | `%LOCALAPPDATA%\grab\grab.lock` (deleted automatically) |
| Downloaded tools (`grab setup`) | `%LOCALAPPDATA%\grab\bin\` |
| Source code | this repository |
| Windows command shim | `%LOCALAPPDATA%\grab\bin\grab.cmd` |
| macOS/Linux command shim | `~/.local/bin/grab` |

**Important:** do not delete the `.grab-tmp` folder of an unfinished download —
that removes the saved progress.

---

## 9. Troubleshooting

| Problem | Fix |
| --- | --- |
| `grab` command not found | Open a new terminal, or run `install.ps1` / `install.sh` again |
| `grab` not found after `install.sh` | Add `~/.local/bin` to PATH: `export PATH="$HOME/.local/bin:$PATH"` |
| "Sign in to confirm you're not a bot" | `grab config set cookies_from_browser chrome` |
| Instagram / X asks for login | `grab config set cookies_from_browser edge` |
| Site suddenly stops working | `grab update` (refreshes the yt-dlp extractors) |
| "another grab/ograb download is already running" | Wait for it to finish; if it crashed, delete `%LOCALAPPDATA%\grab\grab.lock` |
| Slow download | `grab config set connections 24` |
| Download stuck | Ctrl+C, then `grab resume` |
| `ffmpeg not found` | Only single-file quality is offered until you install it (needed for 1080p video + audio merge) |
| Stream URL expired | Run `grab resume` — it fetches fresh URLs and continues from the saved bytes |
| Wrong quality downloaded | Run `grab <link>` and pick again; choose "Download again" if asked |
| `checksum mismatch` during setup/update | The corrupted download is removed automatically; run the same command again |
| Playlist link downloaded one video | Expected — grab handles one video at a time; open the video you want |

---

## 10. How the engine works (short)

- Every stream is split into 1–8 MB chunks.
- 16 parallel connections (configurable) fetch the chunks.
- Each chunk saves its own progress to `.grabjson`.
- A failed or short chunk is retried from its own offset — never the whole
  file, never from the start of the chunk.
- File size is verified at the end, then ffmpeg merges video and audio.

---

# ograb — Ollama model downloader

`ograb` uses the same engine as `grab` (section 10). Every blob is split into
parallel chunks and verified with SHA-256, then written into
`~/.ollama/models` together with its manifest, so the model appears in
`ollama list` immediately.

## 1. Download a model

| Command | Description |
| --- | --- |
| `ograb` | Arrow-key menu: top 3 models, more models, or type a name |
| `ograb <model>` | Download a specific model (default tag `latest`) |
| `ograb <model>:<tag>` | Download a specific tag |

```powershell
ograb
ograb llama3.2:3b
ograb qwen2.5:7b
ograb deepseek-r1:1.5b
ograb nomic-embed-text
```

Recommended shortlist:

| Model | Size | Good for |
| --- | --- | --- |
| `llama3.2:3b` | ~2.0 GB | balanced, runs on 8 GB RAM |
| `llama3.2:1b` | ~1.3 GB | very light, quick answers |
| `deepseek-r1:1.5b` | ~1.1 GB | small reasoning model |

## 2. Manage

| Command | Description |
| --- | --- |
| `ograb list` | Installed models + partial downloads with progress % |
| `ograb resume` | Continue every partial download |
| `ograb --help` | Usage |
| `ograb --version` | Version |

```powershell
ograb list
ograb resume
```

## 3. Run the model

```powershell
ollama run llama3.2:3b
```

## 4. Files and folders

| Item | Path |
| --- | --- |
| Model blobs | `%USERPROFILE%\.ollama\models\blobs\` |
| Model manifests | `%USERPROFILE%\.ollama\models\manifests\` and `manifests-v2\` |
| Download records | `%LOCALAPPDATA%\grab\ollama\` |
| Chunk progress | `<blob>.grabjson` next to the blob |
| Global command shim | `%LOCALAPPDATA%\grab\bin\ograb.cmd` |

Do not delete a `.grabjson` file of a partial download — that removes the
saved progress.

## 5. Troubleshooting

| Problem | Fix |
| --- | --- |
| `ograb` command not found | Open a new terminal, or run `install.ps1` / `install.sh` again |
| `'ollama' not found on PATH` | Install Ollama, or keep going — the model still gets stored |
| Model missing from `ollama list` | Run `ollama list` again; the manifest is written at the end |
| Download stopped halfway | `ograb resume` |
| Checksum failed | `ograb resume` re-downloads only that blob |
| `model not found on the registry` | Check the name/tag (e.g. `qwen2.5:7b`) |

## 6. Requirements

`python` + Ollama (optional, only for running the model). No extra Python
packages — everything is standard library.
