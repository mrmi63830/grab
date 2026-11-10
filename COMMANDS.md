# grab — Complete Command Reference

Sab commands kisi bhi folder se chalti hain (global `grab` command).

---

## 1. Download

| Command | Kaam |
| --- | --- |
| `grab` | Platform list dikhata hai → link paste → quality select → download |
| `grab <link>` | Platform link se auto-detect hota hai |
| `grab -y <link>` | Koi menu nahi, seedha best quality |
| `grab --best <link>` | `-y` jaisa hi |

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

## 2. Manage

| Command | Kaam |
| --- | --- |
| `grab list` | Saare downloads + progress % |
| `grab resume` | Saare adhoore downloads continue |
| `grab resume <id>` | Sirf ek specific download continue |

`resume` ke baad wahi bytes continue hote hain jo pehle download ho chuke the —
zero se shuru nahi hota.

```powershell
grab list
grab resume
grab resume a1b2c3d4
```

---

## 3. Config

| Command | Kaam |
| --- | --- |
| `grab config` | Current settings dikhao |
| `grab config set connections 24` | Parallel connections (1–32, default 16) |
| `grab config set retries 8` | Chunk retry attempts (default 6) |
| `grab config set dest "D:\Videos"` | Save folder badlo |
| `grab config set cookies_from_browser chrome` | Browser cookies (chrome / edge / firefox / brave / opera) |

```powershell
grab config
grab config set connections 24
grab config set dest "D:\Videos"
grab config set cookies_from_browser chrome
```

---

## 4. Help

```powershell
grab --help
grab --version
```

---

## 5. Install / Reinstall

```powershell
powershell -ExecutionPolicy Bypass -File "C:\Users\meji1\Desktop\grab\install.ps1"
```

Install ke baad **naya terminal** kholna zaroori hai.

Requirements: `python`, `yt-dlp`, `ffmpeg`.

---

## 6. Behavior

| Site | Quality |
| --- | --- |
| YouTube (videos / shorts) | Arrow-key menu — 720p / 480p / 360p / audio / subtitles, sizes ke saath |
| Instagram, X, Threads, Facebook, TikTok, other | Highest quality, koi sawal nahi |

- **Ctrl+C** → download rukta hai, progress save ho jata hai.
- **PC band / net cut** → `grab resume` chalao, wahin se continue.
- **Subtitles** (`en`, `ur`, `hi`) available hon to `.srt` mein saath aati hain.
- Video + audio alag download ho kar **MP4** mein merge hote hain.

---

## 7. Files aur folders

| Cheez | Path |
| --- | --- |
| Downloaded videos | `C:\Users\meji1\Documents\Download vids` |
| Adhoore parts | `...\Download vids\.grab-tmp\` |
| Config + history | `%LOCALAPPDATA%\grab\` |
| Source code | `C:\Users\meji1\Desktop\grab` |
| Global command shim | `%LOCALAPPDATA%\grab\bin\grab.cmd` |

**Zaroori:** adhoore download ka `.grab-tmp` folder delete na karo, warna progress
khatam ho jayegi.

---

## 8. Git / GitHub (repo update)

```powershell
cd C:\Users\meji1\Desktop\grab
git status
git add -A
git commit -m "message"
git push
git log --oneline -5
```

Repo (private): https://github.com/mrmi63830/grab

---

## 9. Troubleshooting

| Masla | Hal |
| --- | --- |
| `grab` command not found | Naya terminal kholo, ya `install.ps1` dobara chalao |
| "Sign in to confirm you're not a bot" | `grab config set cookies_from_browser chrome` |
| Instagram/X login maang raha hai | `grab config set cookies_from_browser edge` |
| Speed slow | `grab config set connections 24` |
| Download atak gaya | Ctrl+C → `grab resume` |
| `ffmpeg not found` | ffmpeg PATH mein add karo |
| Stream expire ho gayi | `grab <link>` dobara chalao (naya download) |

---

## 10. How the engine works (short)

- Har stream 1–8 MB chunks mein tooti hai.
- 16 parallel connections (configurable) data laate hain.
- Har chunk apni progress `.grabjson` mein save karta hai.
- Failed/short chunk sirf apne hisse se dobara aata hai — poora file ya chunk
  shuru se nahi.
- Aakhir mein size verify hota hai, phir ffmpeg merge karta hai.
