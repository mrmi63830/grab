"""Segmented, resumable HTTP downloader with per-chunk retries.

Design:
  * the remote file is cut into fixed-size chunks (bytes ranges)
  * each chunk keeps its own `done` counter, persisted to `<file>.grabjson`
  * N worker threads pull chunks in parallel
  * a failed / short chunk is retried from its own offset only - never the
    whole file and never from the beginning of the chunk
  * on restart only the chunks that are not complete are requested again
"""
from __future__ import annotations

import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path

from . import state as state_store
from .ui import Progress, color, DIM, YELLOW

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BLOCK = 256 * 1024


class RangeNotSupported(Exception):
    pass


class DownloadError(Exception):
    pass


def _headers(extra: dict | None) -> dict:
    h = {"User-Agent": UA, "Accept-Encoding": "identity"}
    if extra:
        for k, v in extra.items():
            if v:
                h[k] = v
    # ranges must be respected
    h["Accept-Encoding"] = "identity"
    return h


def build_opener(proxy: str | None = None) -> urllib.request.OpenerDirector:
    """An opener that sends every request through proxy when one is set."""
    if not proxy:
        return urllib.request.build_opener()
    handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    return urllib.request.build_opener(handler)


def probe(
    url: str,
    headers: dict | None = None,
    timeout: int = 30,
    proxy: str | None = None,
) -> tuple[int | None, bool]:
    """Return (total_size, supports_range)."""
    h = _headers(headers)
    h["Range"] = "bytes=0-0"
    req = urllib.request.Request(url, headers=h)
    try:
        with build_opener(proxy).open(req, timeout=timeout) as resp:
            supports = resp.status == 206
            total = None
            content_range = resp.headers.get("Content-Range") or ""
            if "/" in content_range:
                tail = content_range.rsplit("/", 1)[-1].strip()
                if tail.isdigit():
                    total = int(tail)
            if total is None:
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit() and resp.status == 200:
                    total = int(cl)
            return total, supports
    except urllib.error.HTTPError as exc:
        raise DownloadError(f"HTTP {exc.code} while probing stream: {exc}") from exc
    except DownloadError:
        raise
    except Exception as exc:  # noqa: BLE001 - DNS, proxy, TLS, timeouts
        raise DownloadError(f"could not reach the stream: {exc}") from exc


def _plan_chunks(total: int) -> list[dict]:
    # aim for ~64 chunks so resume granularity stays small, but keep them
    # at least 1 MB and at most 8 MB
    chunk = max(1024 * 1024, min(8 * 1024 * 1024, total // 64 or total))
    chunks = []
    start = 0
    idx = 0
    while start < total:
        end = min(total, start + chunk)
        chunks.append({"i": idx, "start": start, "end": end, "done": 0})
        start = end
        idx += 1
    return chunks


class SegmentedDownloader:
    def __init__(
        self,
        url: str,
        path: Path,
        total: int | None = None,
        headers: dict | None = None,
        connections: int = 16,
        retries: int = 6,
        timeout: int = 30,
        label: str = "",
        progress: "Progress | None" = None,
        proxy: str | None = None,
    ) -> None:
        self.url = url
        self.path = Path(path)
        self.total = total
        self.headers = headers or {}
        self.connections = max(1, min(32, connections))
        self.retries = max(1, retries)
        self.timeout = timeout
        self.label = label
        self.progress = progress
        self.proxy = proxy
        self._opener = build_opener(proxy)
        self._own_progress = progress is None

        self.chunks: list[dict] = []
        self.lock = threading.Lock()
        self.fp = None
        self._range_ok = True
        self._abort = threading.Event()

    # ------------------------------------------------------------------ prep
    def prepare(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        saved = state_store.load_state(self.path)
        if saved and self.path.exists():
            self.total = saved.get("total") or self.total
            self.chunks = saved.get("chunks") or []
            done = sum(c["done"] for c in self.chunks)
            if done and self._own_progress:
                print(
                    color(
                        f"  resuming: {done / max(1, self.total) * 100:.1f}% already on disk",
                        DIM,
                    )
                )
            return

        if self.total is None:
            self.total, supports = probe(
                self.url, self.headers, self.timeout, self.proxy
            )
            self._range_ok = supports
        if not self.total or not self._range_ok:
            return  # plain single-stream download

        self.chunks = _plan_chunks(self.total)
        state_store.save_state(
            self.path,
            {"version": 1, "total": self.total, "url": self.url, "chunks": self.chunks},
        )

    # ------------------------------------------------------------------ save
    def _save(self) -> None:
        if not self.chunks:
            return
        with self.lock:
            snapshot = {
                "version": 1,
                "total": self.total,
                "url": self.url,
                "chunks": [dict(c) for c in self.chunks],
            }
        state_store.save_state(self.path, snapshot)

    # ------------------------------------------------------------------ worker
    def _fetch_chunk(self, chunk: dict) -> None:
        fail_streak = 0
        while chunk["done"] < (chunk["end"] - chunk["start"]):
            if self._abort.is_set():
                return
            offset = chunk["start"] + chunk["done"]
            last = chunk["end"] - 1
            headers = _headers(self.headers)
            headers["Range"] = f"bytes={offset}-{last}"
            before = chunk["done"]
            try:
                req = urllib.request.Request(self.url, headers=headers)
                with self._opener.open(req, timeout=self.timeout) as resp:
                    if resp.status == 200 and offset > 0:
                        raise RangeNotSupported("server ignored byte range")
                    while chunk["done"] < (chunk["end"] - chunk["start"]):
                        if self._abort.is_set():
                            return
                        block = resp.read(BLOCK)
                        if not block:
                            break
                        remaining = (chunk["end"] - chunk["start"]) - chunk["done"]
                        if len(block) > remaining:
                            block = block[:remaining]
                        with self.lock:
                            self.fp.seek(chunk["start"] + chunk["done"])
                            self.fp.write(block)
                            chunk["done"] += len(block)
                        if self.progress:
                            self.progress.add(len(block))
                if chunk["done"] < (chunk["end"] - chunk["start"]):
                    raise DownloadError(
                        f"chunk {chunk['i']} short: {chunk['done']}/"
                        f"{chunk['end'] - chunk['start']}"
                    )
            except RangeNotSupported:
                raise
            except Exception as exc:  # noqa: BLE001 - network errors are expected
                if chunk["done"] > before:
                    fail_streak = 0
                else:
                    fail_streak += 1
                if fail_streak > self.retries:
                    raise DownloadError(
                        f"chunk {chunk['i']} failed after {self.retries} retries: {exc}"
                    ) from exc
                time.sleep(min(16, 2 ** max(0, fail_streak)))

    # ------------------------------------------------------------------ single
    def _single_stream(self) -> None:
        headers = _headers(self.headers)
        with self._opener.open(
            urllib.request.Request(self.url, headers=headers), timeout=self.timeout
        ) as resp, open(self.path, "wb") as fp:
            while True:
                block = resp.read(BLOCK)
                if not block:
                    break
                fp.write(block)
                if self.progress:
                    self.progress.add(len(block))

    def _verify_size(self) -> None:
        if not self.total:
            return
        size = self.path.stat().st_size if self.path.exists() else 0
        if size != self.total:
            raise DownloadError(f"size mismatch: got {size}, expected {self.total}")

    # ------------------------------------------------------------------ run
    def run(self) -> Path:
        self.prepare()

        # ---- fallback: unknown size or no range support -> plain download
        if not self.chunks or not self.total:
            if self._own_progress:
                self.progress = Progress(None, self.label)
                self.progress.start()
            try:
                self._single_stream()
            except DownloadError:
                raise
            except Exception as exc:  # noqa: BLE001 - network errors are expected
                raise DownloadError(f"single-stream download failed: {exc}") from exc
            finally:
                if self._own_progress:
                    self.progress.stop()
            self._verify_size()
            return self.path

        existing = self.path if self.path.exists() else None
        if existing:
            mode = "r+b"
        else:
            mode = "w+b"
        self.fp = open(self.path, mode)
        if mode == "w+b":
            self.fp.truncate(self.total)
        else:
            # keep file length correct if it was pre-allocated
            self.fp.seek(0, os.SEEK_END)
            if self.fp.tell() < self.total:
                self.fp.truncate(self.total)

        pending = [c for c in self.chunks if c["done"] < (c["end"] - c["start"])]
        already = self.total - sum(
            c["end"] - c["start"] - c["done"] for c in self.chunks
        )
        if self._own_progress:
            self.progress = Progress(self.total, self.label)
            self.progress.done = already
            self.progress.start()

        try:
            if pending:
                self._run_parallel(pending)
        except RangeNotSupported:
            self._abort.set()
            self.fp.close()
            self.fp = None
            self.path.unlink(missing_ok=True)
            state_store.drop_state(self.path)
            print(color("  server does not support ranges - using single stream", YELLOW))
            if self._own_progress:
                self.progress.stop()
                self.progress = Progress(self.total, self.label)
                self.progress.start()
            try:
                self._single_stream()
            except DownloadError:
                raise
            except Exception as exc:  # noqa: BLE001 - network errors are expected
                raise DownloadError(f"single-stream download failed: {exc}") from exc
            finally:
                if self._own_progress:
                    self.progress.stop()
            self._verify_size()
            return self.path
        except KeyboardInterrupt:
            self._abort.set()
            self._save()
            if self._own_progress:
                self.progress.stop()
            raise
        finally:
            if self.fp:
                try:
                    self.fp.close()
                except Exception:
                    pass
                self.fp = None

        if self._own_progress:
            self.progress.stop()

        self._verify_size()
        state_store.drop_state(self.path)
        return self.path

    def _run_parallel(self, pending: list[dict]) -> None:
        workers = min(self.connections, len(pending))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self._fetch_chunk, chunk) for chunk in pending}
            last_save = time.time()
            while futures:
                done, futures = wait(
                    futures, timeout=2.0, return_when=FIRST_COMPLETED
                )
                for fut in done:
                    exc = fut.exception()
                    if exc:
                        self._abort.set()
                        raise exc
                if time.time() - last_save > 2:
                    self._save()
                    last_save = time.time()
        self._save()
