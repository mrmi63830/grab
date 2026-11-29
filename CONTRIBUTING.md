# Contributing to grab

Thanks for helping. grab is a small, standard-library-only project: both CLIs
must run on Windows, macOS and Linux without pip packages.

## Development setup

1. Clone the repository.
2. From the repository folder:

   ```sh
   python grab.py --help
   python -m unittest discover -s tests -v
   ```

   Use `python3` on macOS/Linux. `grab setup` is only needed for real
   downloads (yt-dlp + ffmpeg); the test suite uses a local HTTP server and
   needs neither.

## Before opening a PR

- Add or update a test for every behaviour change.
- Run the full suite on your platform.
- Keep the diff small; one topic per PR.
- Update the matching document (`README.md`, `COMMANDS.md`,
  `REQUIREMENTS.md`, `STRUCTURE.md`).
- Do not add third-party Python dependencies. If a feature needs one, open an
  issue first.

## Code style

- Python 3.10+ syntax, type hints on public functions.
- Four spaces, no tabs; keep lines readable.
- Windows-first UI, but never break macOS/Linux: use `os.name` branches, not
  Windows-only imports at module level.
- Network errors are expected; wrap them in `DownloadError` / `YtdlpError`
  with a message a user can act on.

## Commit messages

Short imperative subject, then why:

```text
fix: retry a short chunk from its saved offset
```

## Reporting bugs

Use the bug report template. Run `grab doctor` first and paste its output; it
contains versions, paths and the last errors without any network calls.

## Security

Do not open a public issue for a vulnerability. See [SECURITY.md](SECURITY.md).
