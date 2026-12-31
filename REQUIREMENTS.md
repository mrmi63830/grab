# Requirements

What `grab` needs, what `grab setup` installs for you, and what to do when a
download is blocked.

## At a glance

| Requirement | Needed by | Required? | Installed by `grab setup` |
| --- | --- | --- | --- |
| Python 3.10+ | both CLIs | yes | no — it is already running |
| `yt-dlp` | `grab` | yes | yes, on every platform |
| `ffmpeg` | `grab` | for HD merge and `.srt` subtitles | yes, on Windows |
| Ollama | `ograb` | only to run models | no |
| Browser login | `grab` on Instagram / X / YouTube bot check | optional | no |

`ograb` does not need Ollama to download a model: it writes blobs and the
manifest directly into `~/.ollama/models`. Ollama is only needed afterwards to
run the model.

No Python packages are required: both CLIs use the standard library only.

## One command

```powershell
grab setup
```

It prints one line per tool and downloads only what is missing:

- `yt-dlp.exe` from the official GitHub release (the Unix `yt-dlp` script on
  macOS / Linux);
- `ffmpeg` essentials from gyan.dev — the `.7z` archive plus the small
  official `7zr.exe` extractor (Windows only);
- files land in `%LOCALAPPDATA%\grab\bin` (`~/grab/bin` on macOS / Linux);
- every download uses the resumable chunk engine, so a dropped connection
  continues from the saved byte;
- `yt-dlp` is checked against the `SHA2-256SUMS` file published with the same
  release; a mismatch deletes the download and stops. `ffmpeg` is checked with
  7-Zip's archive integrity test before extraction;
- afterwards it runs `yt-dlp --version` and `ffmpeg -version` to prove the
  binaries work.

On macOS and Linux `grab setup` installs `yt-dlp` but leaves `ffmpeg` to the
package manager, printing the exact command (`brew install ffmpeg` or
`sudo apt install ffmpeg`). It exits 0, because a missing ffmpeg still allows
single-file downloads.

`grab` searches that private folder before PATH, so the tools work immediately —
even in a terminal that was opened before the install.

`grab setup --yes` skips the confirmation prompt. The Windows installer and
non-interactive shells use this form.

## Automatic checks

- `install.ps1` installs Python 3.12 with `winget` when `python` is missing,
  then runs `grab setup --yes`.
- `install.sh` also runs `grab setup --yes` after creating the launchers.
- The first `grab <url>` run checks the tools too: an interactive run asks
  before downloading; `grab -y <url>` installs without asking.
- `grab setup` is safe to run again — finished tools are skipped.
- `grab update` refreshes what `grab setup` already installed. This is the fix
  when a site changes and an extractor stops working; `grab setup --refresh`
  does the same while re-checking every requirement.
- `grab setup`, `grab update`, the installer downloads and the background check
  all honour the configured proxy (`grab config set proxy http://127.0.0.1:8080`).
- At startup `grab` asks GitHub for the latest `yt-dlp` release at most once
  every 7 days and prints a one-line hint when yours is older. The answer is
  cached in `%LOCALAPPDATA%\grab\update-check.json`; failures are cached too and
  never block a download. Turn it off with
  `grab config set check_updates false`. Nothing is installed automatically.

## Manual install

Windows:

```powershell
winget install Python.Python.3.12
winget install yt-dlp.yt-dlp
winget install Gyan.FFmpeg
```

macOS:

```sh
brew install python yt-dlp ffmpeg
```

Linux:

```sh
sudo apt install python3 ffmpeg
python3 -m pip install -U yt-dlp
```

## Sizes

| Item | Download | On disk |
| --- | --- | --- |
| Python 3.12 installer | 27 MB | ~141 MB |
| `yt-dlp` | 24 MB | 22 MB |
| `ffmpeg` essentials `.7z` + `7zr.exe` | ~38 MB | 210 MB (`ffmpeg.exe` + `ffprobe.exe`) |
| **Fresh Windows PC** | **~89 MB** | **~375 MB** |

`grab setup` temporarily needs ~345 MB free while it extracts the ffmpeg
archive; that folder is deleted afterwards.

Videos and Ollama models are separate. A merge needs about twice the final file
size while the video part, audio part and merged MP4 exist together.

## Verify

```powershell
grab doctor         # versions, paths, lock state, last errors (no network)
grab doctor --json  # same as JSON for scripts
grab setup          # shows where each tool was found
yt-dlp --version
ffmpeg -version
```

`grab doctor` is the fastest way to see what grab found and what failed. It is
also the output the bug report template asks for.

## When a download is blocked

`grab setup` keeps partial files. Fix the network and run it again; the engine
resumes the missing chunks. If the private copy is broken, delete
`%LOCALAPPDATA%\grab\bin` and run `grab setup` again.

If `ffmpeg` cannot be installed, `grab` still downloads YouTube videos as a
single file (usually 360p/720p) and audio-only files. Install `ffmpeg` for
merged 1080p+ video.
