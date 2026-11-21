"""Engine tests: chunk-level resume and retry-from-offset against a real server."""
from __future__ import annotations

import http.server
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from grabcore.engine import SegmentedDownloader


class RangeHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    payload = b""
    ranges: list[tuple[int, int]] = []
    cut_once: tuple[int, int] | None = None
    cut_done = False

    def log_message(self, *args) -> None:  # keep test output clean
        pass

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        header = self.headers.get("Range", "")
        if not header.startswith("bytes="):
            start, end = 0, len(self.payload) - 1
            status = 200
        else:
            first, _, last = header[6:].partition("-")
            start = int(first)
            end = int(last) if last else len(self.payload) - 1
            end = min(end, len(self.payload) - 1)
            status = 206

        body = self.payload[start : end + 1]
        self.__class__.ranges.append((start, end))
        self.send_response(status)
        if status == 206:
            self.send_header(
                "Content-Range", f"bytes {start}-{end}/{len(self.payload)}"
            )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        cut = self.__class__.cut_once
        if cut and not self.__class__.cut_done and start == cut[0]:
            self.__class__.cut_done = True
            self.wfile.write(body[: cut[1]])
            self.wfile.flush()
            return
        self.wfile.write(body)


class Server:
    def __init__(self, payload: bytes) -> None:
        handler = type("TestHandler", (RangeHandler,), {})
        handler.payload = payload
        handler.ranges = []
        handler.cut_once = None
        handler.cut_done = False
        self.handler = handler
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/file.bin"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class EngineTests(unittest.TestCase):
    def test_resume_skips_completed_chunks(self) -> None:
        payload = bytes(range(256)) * (9 * 1024 * 1024 // 256)
        server = Server(payload)
        try:
            with TemporaryDirectory() as td:
                path = Path(td) / "file.bin"

                first = SegmentedDownloader(server.url, path, connections=4, timeout=10)
                first.prepare()
                self.assertGreater(len(first.chunks), 2)
                first.fp = open(path, "w+b")
                first.fp.truncate(first.total)

                half = len(first.chunks) // 2
                for chunk in first.chunks[:half]:
                    first._fetch_chunk(chunk)
                first._save()
                first.fp.close()
                first.fp = None

                boundary = first.chunks[half]["start"]
                server.handler.ranges.clear()

                second = SegmentedDownloader(server.url, path, connections=4, timeout=10)
                second.run()

                self.assertEqual(path.read_bytes(), payload)
                self.assertTrue(server.handler.ranges)
                starts = [start for start, _ in server.handler.ranges]
                self.assertTrue(
                    all(start >= boundary for start in starts),
                    f"re-downloaded a finished chunk: {server.handler.ranges[:5]}",
                )
        finally:
            server.close()

    def test_retry_continues_from_saved_offset(self) -> None:
        payload = os.urandom(2 * 1024 * 1024)
        server = Server(payload)
        try:
            with TemporaryDirectory() as td:
                path = Path(td) / "file.bin"
                downloader = SegmentedDownloader(
                    server.url, path, connections=1, retries=2, timeout=10
                )
                downloader.prepare()

                first_end = downloader.chunks[0]["end"]
                server.handler.cut_once = (0, 120_000)
                server.handler.cut_done = False
                server.handler.ranges.clear()

                with mock.patch("grabcore.engine.time.sleep"):
                    downloader.run()

                self.assertEqual(path.read_bytes(), payload)
                starts = [start for start, _ in server.handler.ranges]
                self.assertIn(0, starts)
                retries = [start for start in starts if 0 < start < first_end]
                self.assertTrue(
                    retries, f"retry restarted at zero: {server.handler.ranges}"
                )
        finally:
            server.close()

    def test_single_stream_when_server_has_no_ranges(self) -> None:
        class PlainHandler(http.server.BaseHTTPRequestHandler):
            payload = b"plain-download" * 1000

            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Length", str(len(self.payload)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                self.wfile.write(self.payload)

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PlainHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            host, port = httpd.server_address[:2]
            with TemporaryDirectory() as td:
                path = Path(td) / "plain.bin"
                SegmentedDownloader(
                    f"http://{host}:{port}/plain.bin", path, timeout=10
                ).run()
                self.assertEqual(path.read_bytes(), PlainHandler.payload)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
