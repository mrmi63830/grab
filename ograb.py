#!/usr/bin/env python3
"""ograb - resumable Ollama model downloader.

Same engine as grab: every blob is split into chunks, progress is saved next to
the file, and an interrupted download continues from the missing bytes only.

Usage:
    ograb                    pick a model, download it
    ograb <model>[:tag]      download a specific model
    ograb list               installed + partial models
    ograb resume             continue partial downloads
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from grabcore import __version__, ui
from grabcore.engine import DownloadError, SegmentedDownloader, build_opener
from grabcore.ui import BOLD, CYAN, DIM, GREEN, GREY, Progress, RED, YELLOW, color
from grabcore.util import (
    APP_DIR,
    human_size,
    load_config,
    setup_console,
)

APP = "ograb"
REGISTRIES = ["https://registry.ollama.ai", "https://ollama.com"]
ACCEPT = "application/vnd.docker.distribution.manifest.v2+json"
WORK_DIR = APP_DIR / "ollama"

# curated shortlist shown in the menu
CURATED = [
    ("llama3.2:3b", "~2.0 GB", "balanced, fast, works on 8 GB RAM"),
    ("llama3.2:1b", "~1.3 GB", "very light, quick answers"),
    ("deepseek-r1:1.5b", "~1.1 GB", "reasoning, small"),
]

MORE = [
    ("qwen2.5:7b", "~4.7 GB", "strong general model"),
    ("qwen2.5:3b", "~1.9 GB", "good multilingual"),
    ("gemma2:2b", "~1.6 GB", "google, small"),
    ("phi3:mini", "~2.2 GB", "microsoft, 3.8B"),
    ("mistral:7b", "~4.1 GB", "classic 7B"),
    ("llava:7b", "~4.7 GB", "vision, can read images"),
    ("nomic-embed-text", "~274 MB", "embeddings only"),
]


# --------------------------------------------------------------------------
# registry helpers
# --------------------------------------------------------------------------
def http_get(
    url: str,
    headers: dict | None = None,
    timeout: int = 30,
    proxy: str | None = None,
) -> bytes:
    import urllib.request

    req = urllib.request.Request(url, headers=headers or {})
    with build_opener(proxy).open(req, timeout=timeout) as resp:
        return resp.read()


NAME_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def split_model(ref: str) -> tuple[str, str]:
    """llama3.2:3b -> (library/llama3.2, 3b)"""
    ref = ref.strip()
    if ":" in ref:
        name, tag = ref.rsplit(":", 1)
    else:
        name, tag = ref, "latest"
    if not name or not tag:
        raise DownloadError(f"invalid model name: {ref!r}")
    if "/" not in name:
        name = "library/" + name
    # name and tag become path segments under manifests/, so reject anything
    # that could escape the models directory or break the registry URL.
    if not all(NAME_PART.match(part) for part in name.split("/")):
        raise DownloadError(f"invalid model name: {ref!r}")
    if not NAME_PART.match(tag):
        raise DownloadError(f"invalid tag: {tag!r}")
    return name, tag


def fetch_manifest(
    name: str, tag: str, proxy: str | None = None
) -> tuple[str, dict]:
    last: Exception | None = None
    for host in REGISTRIES:
        for attempt in range(3):
            try:
                raw = http_get(
                    f"{host}/v2/{name}/manifests/{tag}",
                    {"Accept": ACCEPT, "User-Agent": "ograb/1.0"},
                    proxy=proxy,
                )
                return host, json.loads(raw)
            except urllib.error.HTTPError as exc:
                last = exc
                # a missing/forbidden model will not fix itself on retry;
                # move on to the next registry instead of sleeping
                if 400 <= exc.code < 500 and exc.code != 429:
                    break
            except Exception as exc:  # noqa: BLE001 - transient network errors
                last = exc
            if attempt < 2:
                time.sleep(attempt + 1)
    raise DownloadError(f"model '{name}:{tag}' not found on the registry ({last})")


def blob_rel(digest: str) -> str:
    return "sha256-" + digest.split(":", 1)[-1]


def bytes_on_disk(blobs_dir: Path, blobs: list[dict]) -> int:
    """Bytes of these blobs that are already safely on disk.

    A blob counts as complete when it has no `<blob>.grabjson` state file and
    its size matches the manifest. A blob with a state file contributes only
    the chunks it has finished.
    """
    total = 0
    for blob in blobs:
        dest = blobs_dir / blob_rel(blob["digest"])
        size = int(blob.get("size") or 0)
        if not dest.exists():
            continue
        state_file = Path(str(dest) + ".grabjson")
        if state_file.exists():
            try:
                st = json.loads(state_file.read_text(encoding="utf-8"))
                total += sum(int(c.get("done") or 0) for c in st.get("chunks") or [])
            except Exception:
                pass
        elif dest.stat().st_size == size:
            total += size
    return total


def sha256_file(path: Path, block: int = 4 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            data = fp.read(block)
            if not data:
                break
            h.update(data)
    return h.hexdigest()


def ollama_models_dir() -> Path:
    return Path.home() / ".ollama" / "models"


def short_name(name: str) -> str:
    """library/llama3.2 -> llama3.2; user/model stays user/model."""
    return name[len("library/"):] if name.startswith("library/") else name


def installed_models() -> list[str]:
    """Every installed model, including namespaced (user/model:tag) ones."""
    out: set[str] = set()
    models = ollama_models_dir()
    for root in (
        models / "manifests-v2" / "ollama.com",
        models / "manifests" / "registry.ollama.ai",
    ):
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            parts = path.relative_to(root).parts
            if len(parts) < 2:
                continue
            name = "/".join(parts[:-1])
            out.add(f"{short_name(name)}:{parts[-1]}")
    return sorted(out)


def manifest_paths(name: str, tag: str) -> list[Path]:
    models = ollama_models_dir()
    return [
        models / "manifests" / "registry.ollama.ai" / name / tag,
        models / "manifests-v2" / "ollama.com" / name / tag,
    ]


def manifest_digests(data: dict) -> set[str]:
    digests: set[str] = set()
    config = data.get("config") or {}
    if config.get("digest"):
        digests.add(str(config["digest"]))
    for layer in data.get("layers") or []:
        if layer.get("digest"):
            digests.add(str(layer["digest"]))
    return digests


def all_manifest_files():
    models = ollama_models_dir()
    for root in (
        models / "manifests" / "registry.ollama.ai",
        models / "manifests-v2" / "ollama.com",
    ):
        if root.exists():
            for path in root.rglob("*"):
                if path.is_file():
                    yield path


def manifest_size(name: str, tag: str) -> int:
    """Total bytes of every blob listed in an installed model's manifest."""
    for target in manifest_paths(name, tag):
        if not target.exists():
            continue
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except Exception:
            continue
        total = int((data.get("config") or {}).get("size") or 0)
        total += sum(int(b.get("size") or 0) for b in data.get("layers") or [])
        if total:
            return total
    return 0


def work_file(name: str, tag: str) -> Path:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    return WORK_DIR / f"{name.replace('/', '_')}__{tag}.json"


def load_work(name: str, tag: str) -> dict | None:
    try:
        return json.loads(work_file(name, tag).read_text(encoding="utf-8"))
    except Exception:
        return None


def save_work(name: str, tag: str, data: dict) -> None:
    wf = work_file(name, tag)
    tmp = wf.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(wf)


# --------------------------------------------------------------------------
# install
# --------------------------------------------------------------------------
def install(name: str, tag: str, cfg: dict, record: dict | None = None) -> None:
    host, manifest = fetch_manifest(name, tag, cfg.get("proxy"))
    blobs = []
    if manifest.get("config"):
        blobs.append(manifest["config"])
    blobs.extend(manifest.get("layers") or [])

    total = sum(int(b.get("size") or 0) for b in blobs)
    short = name.replace("library/", "")
    blobs_dir = ollama_models_dir() / "blobs"
    blobs_dir.mkdir(parents=True, exist_ok=True)

    # how much of this model is already on disk (complete blobs + partial ones)
    already = bytes_on_disk(blobs_dir, blobs)
    need = max(0, total - already)
    free = shutil.disk_usage(blobs_dir).free
    if need > free:
        raise DownloadError(
            f"not enough free disk space for {short}:{tag}: "
            f"need {human_size(need)} more, only {human_size(free)} free "
            f"in {blobs_dir.parent}"
        )

    print()
    print(color(f"  {short}:{tag}", BOLD))
    print(color(f"  {len(blobs)} blobs, {human_size(total)} total  |  {host}", DIM))
    if already:
        print(
            color(
                f"  resuming: {already / max(1, total) * 100:.1f}% already on disk"
                f" ({human_size(already)})",
                DIM,
            )
        )
    print()

    record = record or {
        "name": name,
        "tag": tag,
        "host": host,
        "status": "downloading",
        "blobs": [{"digest": b["digest"], "size": b["size"]} for b in blobs],
    }
    record["status"] = "downloading"
    save_work(name, tag, record)

    started = time.time()
    prog = Progress(total, label=f"downloading 1/{len(blobs)}")
    prog.done = already
    prog.start()

    try:
        for idx, blob in enumerate(blobs, start=1):
            digest = blob["digest"]
            size = int(blob["size"])
            dest = blobs_dir / blob_rel(digest)
            prog.set_label(f"downloading {idx}/{len(blobs)}")

            state_file = Path(str(dest) + ".grabjson")
            complete = (
                dest.exists()
                and dest.stat().st_size == size
                and not state_file.exists()
            )

            if complete:
                if blob.get("mediaType", "").endswith("image.model"):
                    actual = sha256_file(dest)
                    if actual == digest.split(":", 1)[-1]:
                        continue
                    dest.unlink(missing_ok=True)
                    prog.add(-size)  # counted as already-on-disk above
                else:
                    continue

            url = f"{host}/v2/{name}/blobs/{digest}"
            dl = SegmentedDownloader(
                url=url,
                path=dest,
                total=size,
                connections=cfg["connections"],
                retries=cfg["retries"],
                progress=prog,
                proxy=cfg.get("proxy"),
            )
            dl.run()

            if dest.stat().st_size != size:
                raise DownloadError(f"blob {digest[:19]} size mismatch")
            actual = sha256_file(dest)
            if actual != digest.split(":", 1)[-1]:
                dest.unlink(missing_ok=True)
                raise DownloadError(
                    f"blob {digest[:19]} checksum failed - run ograb resume to retry"
                )

        prog.stop()

        write_manifests(name, tag, manifest)
        record["status"] = "done"
        save_work(name, tag, record)
        elapsed = int(time.time() - started)
        took = f"{elapsed // 60}m {elapsed % 60}s" if elapsed >= 60 else f"{elapsed}s"
        print(
            color(f"  installed  {short}:{tag}", GREEN + BOLD)
            + color(f"   {human_size(total)}   {len(blobs)} blobs verified in {took}", DIM)
        )
        print(color(f"  try:  ollama run {short}:{tag}", DIM))
        print()

    except KeyboardInterrupt:
        prog.stop()
        record["status"] = "incomplete"
        save_work(name, tag, record)
        print(color("  stopped - progress saved", YELLOW))
        print(color("  continue with:  ograb resume", DIM))
        raise SystemExit(130)
    except Exception as exc:
        prog.stop()
        record["status"] = "error"
        record["error"] = str(exc)
        save_work(name, tag, record)
        print(color(f"  failed: {exc}", RED))
        print(color("  continue with:  ograb resume", DIM))
        raise


def write_manifests(name: str, tag: str, manifest: dict) -> None:
    raw = json.dumps(manifest).encode("utf-8")
    models = ollama_models_dir()
    targets = [
        models / "manifests" / "registry.ollama.ai" / name / tag,
        models / "manifests-v2" / "ollama.com" / name / tag,
    ]
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        # write beside the target, then swap in one step: a crash mid-write can
        # never leave a half-written manifest that Ollama would try to read.
        tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        try:
            tmp.write_bytes(raw)
            tmp.replace(target)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def check_ollama() -> bool:
    if shutil.which("ollama"):
        return True
    print(color("  warning: 'ollama' not found on PATH", YELLOW))
    print(color("  the model will still be stored in ~/.ollama/models", DIM))
    return False


def model_label(ref: str, size: str, note: str) -> str:
    return f"{ref:<22} {size:<10} {note}"


def menu(cfg: dict | None = None) -> None:
    cfg = cfg or load_config()
    check_ollama()
    options = [model_label(*m) for m in CURATED]
    options.append("More models...")
    options.append("Type a model name...")
    idx = ui.select("Which model do you want?", options)

    if idx < len(CURATED):
        ref = CURATED[idx][0]
    elif idx == len(CURATED):
        more = [model_label(*m) for m in MORE]
        j = ui.select("More models", more)
        ref = MORE[j][0]
    else:
        try:
            ref = input(color("  model name (e.g. qwen2.5:7b): ", CYAN)).strip()
        except EOFError:
            return
        if not ref:
            return

    name, tag = split_model(ref)
    known = installed_models()
    if f"{short_name(name)}:{tag}" in known:
        print(color(f"  {ref} is already installed", YELLOW))
        return
    install(name, tag, cfg)


def cmd_list(json_mode: bool = False) -> None:
    models = installed_models()
    partial = []
    if WORK_DIR.exists():
        for wf in WORK_DIR.glob("*.json"):
            try:
                data = json.loads(wf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if data.get("status") != "done":
                partial.append(data)

    if json_mode:
        installed = []
        for m in models:
            name, tag = split_model(m)
            wf = load_work(name, tag)
            if wf:
                total = sum(int(b.get("size") or 0) for b in wf.get("blobs") or [])
            else:
                total = manifest_size(name, tag)
            installed.append({"name": m, "size": total})
        partial_out = []
        for p in partial:
            blobs = p.get("blobs") or []
            done = bytes_on_disk(ollama_models_dir() / "blobs", blobs)
            total = sum(int(b.get("size") or 0) for b in blobs)
            partial_out.append(
                {
                    "name": p["name"].replace("library/", "") + ":" + p["tag"],
                    "status": p.get("status"),
                    "done": done,
                    "total": total,
                }
            )
        print(json.dumps({"installed": installed, "partial": partial_out}, indent=2))
        return

    print()
    print(color(f"  {'INSTALLED':<32}SIZE", BOLD))
    print(color("  " + "-" * 60, GREY))
    if not models:
        print(color("  (none)", DIM))
    for m in models:
        size = ""
        name, tag = split_model(m)
        wf = load_work(name, tag)
        if wf:
            total = sum(int(b.get("size") or 0) for b in wf.get("blobs") or [])
            size = human_size(total)
        else:
            total = manifest_size(name, tag)
            if total:
                size = human_size(total)
        print(f"  {m:<32}{size}")

    if partial:
        print()
        print(color("  PARTIAL (resume with: ograb resume)", BOLD))
        for p in partial:
            blobs = p.get("blobs") or []
            done = bytes_on_disk(ollama_models_dir() / "blobs", blobs)
            total = sum(int(b.get("size") or 0) for b in blobs)
            pct = (done / total * 100) if total else 0
            print(
                f"  {p['name'].replace('library/', '') + ':' + p['tag']:<32}"
                f"{pct:.0f}%  {human_size(done)} / {human_size(total)}"
            )
    print()


def cmd_resume(cfg: dict | None = None) -> None:
    cfg = cfg or load_config()
    if not WORK_DIR.exists():
        print(color("  nothing to resume", DIM))
        return
    todo = []
    for wf in WORK_DIR.glob("*.json"):
        try:
            data = json.loads(wf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if data.get("status") != "done":
            todo.append(data)
    if not todo:
        print(color("  nothing to resume", DIM))
        return
    for rec in todo:
        install(rec["name"], rec["tag"], cfg, record=rec)


def cmd_rm(ref: str, assume_yes: bool = False) -> int:
    """Remove an installed model: both manifests, then unreferenced blobs."""
    try:
        name, tag = split_model(ref)
    except DownloadError as exc:
        print(color(f"\n  error: {exc}", RED))
        return 1
    short = f"{short_name(name)}:{tag}"
    targets = [p for p in manifest_paths(name, tag) if p.is_file()]
    if not targets:
        print(color(f"\n  {short} is not installed", YELLOW))
        return 1

    digests: set[str] = set()
    for target in targets:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            digests |= manifest_digests(data)
    blobs_dir = ollama_models_dir() / "blobs"
    own_size = sum(
        (blobs_dir / blob_rel(d)).stat().st_size
        for d in digests
        if (blobs_dir / blob_rel(d)).is_file()
    )

    print()
    print(color(f"  remove {short}", BOLD))
    print(color(f"  manifest: {len(targets)} file(s)   unique blobs: {len(digests)}", DIM))
    print(color(f"  size of this model's blobs: {human_size(own_size)}", DIM))
    if not assume_yes:
        if not sys.stdin.isatty():
            print(color("  run: ograb rm <model> --yes", YELLOW))
            return 1
        try:
            answer = input(color(f"  Remove {short}? [y/N] ", CYAN)).strip().lower()
        except EOFError:
            return 1
        if answer not in ("y", "yes"):
            print(color("  cancelled", DIM))
            return 1

    removed_manifests = 0
    for target in targets:
        try:
            target.unlink()
            removed_manifests += 1
        except OSError as exc:
            print(color(f"  could not remove {target}: {exc}", RED))
            return 1
        try:
            target.parent.rmdir()  # only removes it when no other tag is left
        except OSError:
            pass

    # keep every blob that any other remaining model still references
    still_used: set[str] = set()
    for path in all_manifest_files():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            still_used |= manifest_digests(data)

    removed_blobs = 0
    freed = 0
    for digest in sorted(digests):
        if digest in still_used:
            continue
        dest = blobs_dir / blob_rel(digest)
        if dest.is_file():
            freed += dest.stat().st_size
            try:
                dest.unlink()
                removed_blobs += 1
            except OSError as exc:
                print(color(f"  could not remove blob {digest[:19]}: {exc}", RED))
        Path(str(dest) + ".grabjson").unlink(missing_ok=True)

    try:
        wf = work_file(name, tag)
        wf.unlink(missing_ok=True)
    except OSError:
        pass

    shared = len(digests & still_used)
    print(
        color(f"  removed {short}", GREEN + BOLD)
        + color(
            f"   {removed_manifests} manifest(s), {removed_blobs} blob(s), "
            f"{human_size(freed)} freed",
            DIM,
        )
    )
    if shared > 0:
        print(color(f"  kept {shared} blob(s) shared with other models", DIM))
    print()
    return 0


def usage() -> None:
    print(
        f"""
  {APP} {__version__} - resumable Ollama model downloader

  usage: ograb <command> [options]

  download:
    ograb                    no model? pick one from the list
    ograb <model>[:tag]      download a model, e.g. ograb qwen2.5:7b
    ograb --proxy URL <model>  use this proxy for one command

  manage:
    ograb list [--json]      installed models + partial downloads
    ograb resume             continue partial downloads
    ograb rm <model>[:tag]   remove a model and its unused blobs (--yes skips prompt)

  help:
    ograb --help             show this guide (also: ograb -h, ograb -help, ograb help)
    ograb --version          show version number

  notes:
    Blobs go straight into ~/.ollama/models/blobs, so once a model finishes
    it shows up in 'ollama list' immediately. Interrupted downloads resume
    from the exact byte they stopped at. 'rm' keeps blobs shared with other
    models.
"""
    )


def guard_single_instance() -> None:
    """Refuse to start a second download or tool install at the same time."""
    from grabcore.lock import AlreadyRunning, acquire

    try:
        acquire()
    except AlreadyRunning as exc:
        print(
            color(
                f"\n  error: another grab/ograb download is already running "
                f"(pid {exc.pid}).",
                RED,
            )
        )
        print(color(f"  wait for it to finish, or delete: {exc.path}", DIM))
        raise SystemExit(1)


def main(argv: list[str]) -> None:
    setup_console()
    json_mode = False
    assume_yes = False
    cli_proxy = None
    args = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-y", "--yes"):
            assume_yes = True
        elif a == "--json":
            json_mode = True
        elif a == "--proxy":
            if i + 1 >= len(argv):
                print(color("\n  error: --proxy needs a URL\n", RED))
                raise SystemExit(2)
            i += 1
            cli_proxy = argv[i]
        elif a.startswith("--proxy="):
            cli_proxy = a.split("=", 1)[1]
        else:
            args.append(a)
        i += 1
    argv = args

    cfg = load_config()
    if cli_proxy:
        if "://" not in cli_proxy:
            cli_proxy = "http://" + cli_proxy
        if not cli_proxy.startswith(("http://", "https://")):
            print(
                color(
                    "\n  error: --proxy must be http:// or https:// "
                    "(e.g. http://127.0.0.1:8080)\n",
                    RED,
                )
            )
            raise SystemExit(2)
        cfg["proxy"] = cli_proxy

    if not argv:
        guard_single_instance()
        menu(cfg)
        return
    cmd = argv[0].lower()
    if cmd in ("-h", "--help", "-help", "help"):
        usage()
        return
    if cmd in ("-v", "--version"):
        print(f"{APP} {__version__}")
        return
    if cmd == "list":
        cmd_list(json_mode=json_mode)
        return
    if cmd == "resume":
        guard_single_instance()
        cmd_resume(cfg)
        return
    if cmd == "rm":
        guard_single_instance()
        if len(argv) < 2:
            print(color("\n  usage: ograb rm <model>[:tag] [--yes]\n", RED))
            raise SystemExit(2)
        raise SystemExit(cmd_rm(argv[1], assume_yes=assume_yes))

    guard_single_instance()
    name, tag = split_model(argv[0])
    install(name, tag, cfg)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        print(color("\n  cancelled", YELLOW))
        sys.exit(130)
    except DownloadError as exc:
        print(color(f"\n  error: {exc}\n", RED))
        sys.exit(1)
