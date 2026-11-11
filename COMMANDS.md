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
C:\Users\meji1\Documents\Download vids\Me at the zoo.mp4  (521 KB)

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
```

---

## 6. Install / Reinstall

```powershell
powershell -ExecutionPolicy Bypass -File "C:\Users\meji1\Desktop\grab\install.ps1"
```

Open a **new terminal** after installing.

Requirements: `python`, `yt-dlp`, `ffmpeg`.

---

## 7. Behavior

| Site | Quality |
| --- | --- |
| YouTube (videos / shorts) | Arrow-key menu — 720p / 480p / 360p / audio / subtitles, with sizes |
| Instagram, X, Threads, Facebook, TikTok, other | Highest quality, no questions asked |

- **Ctrl+C** stops the download and saves progress.
- **PC off / network drop** → run `grab resume`, it continues where it stopped.
- **Subtitles** (`en`, `ur`, `hi`) are saved as `.srt` when available.
- Video and audio are downloaded separately and merged into **MP4**.

---

## 8. Files and folders

| Item | Path |
| --- | --- |
| Downloaded videos | `C:\Users\meji1\Documents\Download vids` |
| In-progress parts | `...\Download vids\.grab-tmp\` |
| Config + history | `%LOCALAPPDATA%\grab\` |
| Source code | `C:\Users\meji1\Desktop\grab` |
| Global command shim | `%LOCALAPPDATA%\grab\bin\grab.cmd` |

**Important:** do not delete the `.grab-tmp` folder of an unfinished download —
that removes the saved progress.

---

## 9. Troubleshooting

| Problem | Fix |
| --- | --- |
| `grab` command not found | Open a new terminal, or run `install.ps1` again |
| "Sign in to confirm you're not a bot" | `grab config set cookies_from_browser chrome` |
| Instagram / X asks for login | `grab config set cookies_from_browser edge` |
| Slow download | `grab config set connections 24` |
| Download stuck | Ctrl+C, then `grab resume` |
| `ffmpeg not found` | Add ffmpeg to PATH |
| Stream URL expired | Run `grab <link>` again (fresh download) |
| Wrong quality downloaded | Run `grab <link>` and pick again; choose "Download again" if asked |

---

## 10. How the engine works (short)

- Every stream is split into 1–8 MB chunks.
- 16 parallel connections (configurable) fetch the chunks.
- Each chunk saves its own progress to `.grabjson`.
- A failed or short chunk is retried from its own offset — never the whole
  file, never from the start of the chunk.
- File size is verified at the end, then ffmpeg merges video and audio.
