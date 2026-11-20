# grab

Resumable, segmented downloader for YouTube, Instagram, X, Threads, Facebook,
TikTok and any other site `yt-dlp` supports. Ships **`ograb`**, the same engine
for Ollama models.

**Install, commands, config, files, troubleshooting and engine details:
[COMMANDS.md](COMMANDS.md).**

## Project structure

| Path | What it is |
| --- | --- |
| `grab.py` | Video CLI: menus, duplicate check, download flow, `list` / `resume` / `config` |
| `ograb.py` | Ollama model CLI built on the same download engine |
| `grabcore/engine.py` | Segmented parallel downloader with per-chunk resume |
| `grabcore/sources.py` | Platform detection, yt-dlp metadata, quality choices |
| `grabcore/state.py` | Download history and chunk-state helpers |
| `grabcore/ui.py` | Colors, arrow-key menus, single-line progress bar |
| `grabcore/util.py` | Config, paths, sizes, console setup |
| `install.ps1` | Installs the global `grab` / `ograb` shims |
