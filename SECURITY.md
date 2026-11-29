# Security policy

## Supported versions

The latest release on `main` is supported. Fixes are shipped as a new tag;
older tags are not patched.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting:

https://github.com/mrmi63830/grab/security/advisories/new

Do not open a public issue. Include:

- grab version (`grab --version`) and operating system;
- steps to reproduce;
- impact and any suggested fix;
- whether the issue is in grab's code or in a third-party tool.

You will get an acknowledgement as soon as possible. Please give time for a fix
before disclosing publicly.

## Scope

In scope: `grab.py`, `ograb.py`, `grabcore/`, the installers, and
`grab setup`'s download and verification logic.

Out of scope: vulnerabilities in yt-dlp, ffmpeg, 7-Zip, Python, or the sites
being downloaded from. Report those upstream.

## Downloaded binaries

`grab setup` downloads yt-dlp from its official GitHub release and verifies the
SHA-256 from that release's `SHA2-256SUMS` file before installing. ffmpeg is
downloaded from the official gyan.dev build and checked with 7-Zip's archive
integrity test before extraction. Binaries live in `%LOCALAPPDATA%\grab\bin`
and are never run with elevated rights.
