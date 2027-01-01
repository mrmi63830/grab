"""P2 feature tests: filename templates, proxy, update check, playlist, ograb rm."""
from __future__ import annotations

import io
import json
import sys
import threading
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import unittest

import grab
import ograb
from grabcore import updatecheck, util
from grabcore.engine import SegmentedDownloader
from grabcore.sources import _ytdlp_flags, entry_video_url, playlist_entries


class FilenameTemplateTests(unittest.TestCase):
    def test_default_is_title(self) -> None:
        info = {"title": "My Video", "id": "abc"}
        self.assertEqual(util.render_filename("{title}", info), "My Video")

    def test_placeholders_and_upload_date(self) -> None:
        info = {
            "title": "My Video",
            "id": "abc",
            "uploader": "Channel",
            "upload_date": "20261123",
            "height": 1080,
        }
        name = util.render_filename(
            "{date} - {uploader} - {title} [{id}] {height}p", info, "YouTube"
        )
        self.assertEqual(name, "2026-11-23 - Channel - My Video [abc] 1080p")

    def test_unsafe_characters_are_stripped(self) -> None:
        info = {"title": 'a/b:c*?"<>|d'}
        self.assertEqual(util.render_filename("{title}", info), "abcd")

    def test_unknown_placeholder_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            util.validate_filename_template("{title} {nope}")
        with self.assertRaises(ValueError):
            util.validate_filename_template("   ")

    def test_bad_template_falls_back_to_title(self) -> None:
        info = {"title": "Safe title"}
        self.assertEqual(util.render_filename("{unknown}", info), "Safe title")


class ProxyTests(unittest.TestCase):
    def test_downloader_builds_a_proxy_opener(self) -> None:
        with TemporaryDirectory() as tmp:
            dl = SegmentedDownloader(
                "http://example.com/f", Path(tmp) / "f.bin", proxy="http://127.0.0.1:8888"
            )
        proxies = [
            h.proxies
            for h in dl._opener.handlers
            if isinstance(h, urllib.request.ProxyHandler)
        ]
        self.assertEqual(proxies, [{"http": "http://127.0.0.1:8888", "https": "http://127.0.0.1:8888"}])

    def test_ytdlp_flags_include_proxy_and_cookies(self) -> None:
        flags = _ytdlp_flags("chrome", "http://127.0.0.1:8888")
        self.assertEqual(
            flags,
            ["--cookies-from-browser", "chrome", "--proxy", "http://127.0.0.1:8888"],
        )
        self.assertEqual(_ytdlp_flags(None, None), [])


class _FakeProxy(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self.server.seen.append(self.path)  # type: ignore[attr-defined]
        data: bytes = self.server.payload  # type: ignore[attr-defined]
        header = self.headers.get("Range") or ""
        if header.startswith("bytes="):
            first, _, last = header[len("bytes="):].partition("-")
            start = int(first or 0)
            end = int(last) if last else len(data) - 1
            end = min(end, len(data) - 1)
            part = data[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.send_header("Content-Length", str(len(part)))
            self.end_headers()
            self.wfile.write(part)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class ProxyIntegrationTests(unittest.TestCase):
    def test_engine_downloads_through_configured_proxy(self) -> None:
        payload = bytes(range(256)) * 20000  # ~5 MB, multiple chunks
        server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeProxy)
        server.payload = payload  # type: ignore[attr-defined]
        server.seen = []  # type: ignore[attr-defined]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        proxy = f"http://127.0.0.1:{server.server_address[1]}"

        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "blob.bin"
            dl = SegmentedDownloader(
                "http://unreachable.invalid/video.bin",
                target,
                connections=4,
                label="proxy test",
                proxy=proxy,
            )
            dl.run()
            self.assertEqual(target.read_bytes(), payload)

        self.assertTrue(server.seen)  # type: ignore[attr-defined]
        self.assertTrue(
            all(url.startswith("http://unreachable.invalid/") for url in server.seen)  # type: ignore[attr-defined]
        )


class UpdateCheckTests(unittest.TestCase):
    def test_version_compare(self) -> None:
        self.assertTrue(updatecheck.is_newer("2026.12.21", "2026.11.23"))
        self.assertFalse(updatecheck.is_newer("2026.11.23", "2026.11.23"))
        self.assertFalse(updatecheck.is_newer("2026.10.26", "2026.11.23"))
        self.assertFalse(updatecheck.is_newer("", "2026.11.23"))

    def test_fresh_cache_skips_network(self) -> None:
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / "check.json"
            cache.write_text(
                json.dumps({"checked": 1000.0, "latest": "2026.12.21"}),
                encoding="utf-8",
            )
            with mock.patch.object(updatecheck, "latest_release") as fetch:
                latest = updatecheck.cached_latest(
                    now=1000.0 + 3600, cache_path=cache
                )
        fetch.assert_not_called()
        self.assertEqual(latest, "2026.12.21")

    def test_stale_cache_fetches_and_writes(self) -> None:
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / "check.json"
            with mock.patch.object(
                updatecheck, "latest_release", return_value="2026.12.21"
            ) as fetch:
                latest = updatecheck.cached_latest(now=5000.0, cache_path=cache)
            fetch.assert_called_once()
            saved = json.loads(cache.read_text(encoding="utf-8"))
        self.assertEqual(latest, "2026.12.21")
        self.assertEqual(saved["checked"], 5000.0)
        self.assertEqual(saved["latest"], "2026.12.21")

    def test_offline_failure_is_cached_not_raised(self) -> None:
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / "check.json"
            cache.write_text(
                json.dumps({"checked": 1.0, "latest": "2026.11.23"}),
                encoding="utf-8",
            )
            with mock.patch.object(
                updatecheck, "latest_release", side_effect=OSError("offline")
            ):
                latest = updatecheck.cached_latest(
                    now=updatecheck.CHECK_INTERVAL + 100, cache_path=cache
                )
            saved = json.loads(cache.read_text(encoding="utf-8"))
        self.assertEqual(latest, "2026.11.23")
        self.assertEqual(saved["checked"], updatecheck.CHECK_INTERVAL + 100)


class PlaylistTests(unittest.TestCase):
    def test_flat_youtube_entries_get_a_watch_url(self) -> None:
        info = {
            "webpage_url": "https://www.youtube.com/playlist?list=PL1",
            "entries": [
                {"id": "aaa", "title": "One", "_type": "url"},
                {"url": "https://youtu.be/bbb", "title": "Two"},
                {"_type": "playlist", "title": "nested"},
                None,
            ],
        }
        entries = playlist_entries(info)
        self.assertEqual(len(entries), 2)
        self.assertEqual(
            entry_video_url(entries[0], info["webpage_url"]),
            "https://www.youtube.com/watch?v=aaa",
        )
        self.assertEqual(entry_video_url(entries[1]), "https://youtu.be/bbb")

    def test_playlist_download_runs_each_entry_and_continues_on_error(self) -> None:
        flat = {
            "title": "Mix",
            "webpage_url": "https://www.youtube.com/playlist?list=PL1",
            "entries": [
                {"id": "aaa", "title": "One"},
                {"id": "bbb", "title": "Broken"},
            ],
        }
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name) / "one.mp4"
        calls = []

        def fake_run(url, info, choice, cfg, **kwargs):
            calls.append(url)
            if "bbb" in url:
                from grabcore.engine import DownloadError

                raise DownloadError("boom")
            out.write_bytes(b"video")
            return out

        with mock.patch.object(grab, "fetch_playlist", return_value=flat):
            with mock.patch.object(
                grab,
                "fetch_info_auto",
                return_value={"title": "One", "_type": "video"},
            ):
                with mock.patch.object(grab, "best_choice", return_value=object()):
                    with mock.patch.object(grab, "state") as fake_state:
                        fake_state.find_by_url.return_value = []
                        with mock.patch.object(grab, "run_choice", side_effect=fake_run):
                            with mock.patch.object(grab, "detect_platform", return_value="YouTube"):
                                files, failures = grab.download_playlist(
                                    "https://www.youtube.com/playlist?list=PL1", {}
                                )
        self.assertEqual(files, [out])
        self.assertEqual(len(failures), 1)
        self.assertIn("boom", failures[0]["error"])
        self.assertEqual(len(calls), 2)


class OgrabRmTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.models = self.root / "models"
        self.blobs = self.models / "blobs"
        self.blobs.mkdir(parents=True)
        self.work = self.root / "work"
        self.work.mkdir()
        self.patches = [
            mock.patch.object(ograb, "ollama_models_dir", return_value=self.models),
            mock.patch.object(ograb, "WORK_DIR", self.work),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def _write_model(
        self, model: str, tag: str, digests: list[str], both_layouts: bool = True
    ) -> None:
        manifest = {
            "config": {"digest": digests[0], "size": 10},
            "layers": [{"digest": d, "size": 10} for d in digests[1:]],
        }
        models = self.models
        targets = [
            models / "manifests" / "registry.ollama.ai" / model / tag,
            models / "manifests-v2" / "ollama.com" / model / tag,
        ]
        if not both_layouts:
            targets = targets[:1]
        for target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(manifest), encoding="utf-8")
        for d in digests:
            (self.blobs / ograb.blob_rel(d)).write_bytes(b"x" * 10)

    def test_rm_removes_manifests_and_unique_blobs_but_keeps_shared(self) -> None:
        self._write_model("library/llama3.2", "3b", ["sha256:aaa", "sha256:shared"])
        self._write_model("library/qwen2.5", "7b", ["sha256:bbb", "sha256:shared"])
        (self.work / "library_llama3.2__3b.json").write_text("{}", encoding="utf-8")

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = ograb.cmd_rm("llama3.2:3b", assume_yes=True)

        self.assertEqual(code, 0)
        self.assertFalse(
            (self.models / "manifests" / "registry.ollama.ai" / "library/llama3.2" / "3b").exists()
        )
        self.assertFalse(
            (self.models / "manifests-v2" / "ollama.com" / "library/llama3.2" / "3b").exists()
        )
        self.assertFalse((self.blobs / "sha256-aaa").exists())
        self.assertTrue((self.blobs / "sha256-shared").exists())
        self.assertTrue((self.blobs / "sha256-bbb").exists())
        self.assertTrue(
            (self.models / "manifests" / "registry.ollama.ai" / "library/qwen2.5" / "7b").exists()
        )
        self.assertFalse((self.work / "library_llama3.2__3b.json").exists())

    def test_rm_reports_not_installed(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = ograb.cmd_rm("missing:latest", assume_yes=True)
        self.assertEqual(code, 1)

    def test_rm_rejects_bad_name(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = ograb.cmd_rm("../evil:latest", assume_yes=True)
        self.assertEqual(code, 1)

    def test_rm_unions_digests_from_both_manifest_layouts(self) -> None:
        legacy = {
            "config": {"digest": "sha256:cfg", "size": 10},
            "layers": [
                {"digest": "sha256:aaa", "size": 10},
                {"digest": "sha256:shared", "size": 10},
            ],
        }
        v2 = {
            "config": {"digest": "sha256:cfg", "size": 10},
            "layers": [
                {"digest": "sha256:bbb", "size": 10},
                {"digest": "sha256:shared", "size": 10},
            ],
        }
        for layout, data in (
            ("manifests/registry.ollama.ai", legacy),
            ("manifests-v2/ollama.com", v2),
        ):
            path = self.models / layout / "library/tiny/1"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
        other = self.models / "manifests" / "registry.ollama.ai" / "library/other/1"
        other.parent.mkdir(parents=True, exist_ok=True)
        other.write_text(
            json.dumps({"layers": [{"digest": "sha256:shared", "size": 10}]}),
            encoding="utf-8",
        )
        for digest in ("cfg", "aaa", "bbb", "shared"):
            (self.blobs / f"sha256-{digest}").write_bytes(b"x" * 10)

        with redirect_stdout(io.StringIO()):
            code = ograb.cmd_rm("tiny:1", assume_yes=True)

        self.assertEqual(code, 0)
        for digest in ("cfg", "aaa", "bbb"):
            self.assertFalse((self.blobs / f"sha256-{digest}").exists(), digest)
        self.assertTrue((self.blobs / "sha256-shared").exists())
        self.assertFalse((self.models / "manifests" / "registry.ollama.ai" / "library/tiny").exists())
        self.assertFalse((self.models / "manifests-v2" / "ollama.com" / "library/tiny").exists())


class OgrabInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.models = self.root / "models"
        self.blobs = self.models / "blobs"
        self.work = self.root / "work"
        self.work.mkdir()
        self.patches = [
            mock.patch.object(ograb, "ollama_models_dir", return_value=self.models),
            mock.patch.object(ograb, "WORK_DIR", self.work),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def test_install_fails_fast_when_disk_is_full(self) -> None:
        manifest = {
            "config": {"digest": "sha256:cfg", "size": 1000},
            "layers": [
                {"digest": "sha256:layer", "size": 1000, "mediaType": "application/vnd.ollama.image.model"}
            ],
        }
        cfg = {"connections": 4, "retries": 2, "proxy": None}
        with mock.patch.object(
            ograb, "fetch_manifest", return_value=("https://registry.ollama.ai", manifest)
        ):
            with mock.patch.object(ograb.shutil, "disk_usage") as usage:
                usage.return_value = mock.Mock(free=500)
                with mock.patch.object(ograb, "SegmentedDownloader") as downloader:
                    with redirect_stdout(io.StringIO()):
                        with self.assertRaises(ograb.DownloadError) as ctx:
                            ograb.install("library/tiny", "1", cfg)

        self.assertIn("not enough free disk space", str(ctx.exception))
        self.assertIn("need 2.0 KB more", str(ctx.exception))
        downloader.assert_not_called()
        self.assertEqual(list(self.work.glob("*.json")), [])
        self.assertFalse(list(self.models.rglob("manifests")))

    def test_install_verifies_blobs_and_writes_both_manifests(self) -> None:
        import hashlib

        cfg_bytes = b'{"model":"tiny"}'
        layer_bytes = b"x" * 5000
        cfg_digest = "sha256:" + hashlib.sha256(cfg_bytes).hexdigest()
        layer_digest = "sha256:" + hashlib.sha256(layer_bytes).hexdigest()
        manifest = {
            "config": {"digest": cfg_digest, "size": len(cfg_bytes)},
            "layers": [
                {
                    "digest": layer_digest,
                    "size": len(layer_bytes),
                    "mediaType": "application/vnd.ollama.image.model",
                }
            ],
        }
        payloads = {cfg_digest: cfg_bytes, layer_digest: layer_bytes}
        downloads: list[str] = []

        class FakeDownloader:
            def __init__(self, url, path, total=None, connections=1, retries=1, progress=None, proxy=None):
                self.url = url
                self.path = path
                self.total = total
                self.progress = progress

            def run(self):
                digest = self.url.rsplit("/", 1)[-1]
                downloads.append(digest)
                data = payloads[digest]
                self.path.write_bytes(data)
                if self.progress:
                    self.progress.add(len(data))
                return self.path

        cfg = {"connections": 4, "retries": 2, "proxy": None}
        with mock.patch.object(
            ograb, "fetch_manifest", return_value=("https://registry.ollama.ai", manifest)
        ):
            with mock.patch.object(ograb.shutil, "disk_usage") as usage:
                usage.return_value = mock.Mock(free=10_000_000)
                with mock.patch.object(ograb, "SegmentedDownloader", FakeDownloader):
                    with redirect_stdout(io.StringIO()):
                        ograb.install("library/tiny", "1", cfg)

        self.assertEqual(downloads, [cfg_digest, layer_digest])
        self.assertEqual((self.blobs / ograb.blob_rel(cfg_digest)).read_bytes(), cfg_bytes)
        self.assertEqual((self.blobs / ograb.blob_rel(layer_digest)).read_bytes(), layer_bytes)
        for target in ograb.manifest_paths("library/tiny", "1"):
            self.assertTrue(target.is_file())
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), manifest)
        record = ograb.load_work("library/tiny", "1")
        self.assertEqual(record["status"], "done")


class OgrabNamespacedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.models = self.root / "models"
        self.blobs = self.models / "blobs"
        self.blobs.mkdir(parents=True)
        self.work = self.root / "work"
        self.work.mkdir()
        self.patches = [
            mock.patch.object(ograb, "ollama_models_dir", return_value=self.models),
            mock.patch.object(ograb, "WORK_DIR", self.work),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def _write_manifest(
        self, root: str, name: str, tag: str, digests: list[str]
    ) -> Path:
        data = {
            "config": {"digest": digests[0], "size": 10},
            "layers": [{"digest": d, "size": 10} for d in digests[1:]],
        }
        path = self.models / root / name / tag
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_installed_models_scans_namespaces_and_both_layouts(self) -> None:
        self._write_manifest(
            "manifests-v2/ollama.com", "library/llama3.2", "3b", ["sha256:x"]
        )
        self._write_manifest(
            "manifests/registry.ollama.ai", "user/model", "1", ["sha256:y"]
        )
        self._write_manifest(
            "manifests-v2/ollama.com", "org/team/model", "2", ["sha256:z"]
        )
        self.assertEqual(
            ograb.installed_models(),
            ["llama3.2:3b", "org/team/model:2", "user/model:1"],
        )
        self.assertEqual(ograb.split_model("user/model:1"), ("user/model", "1"))
        self.assertEqual(ograb.short_name("user/model"), "user/model")

    def test_list_json_shows_namespaced_model(self) -> None:
        self._write_manifest(
            "manifests/registry.ollama.ai",
            "user/model",
            "1",
            ["sha256:cfg", "sha256:layer"],
        )
        with redirect_stdout(io.StringIO()) as buffer:
            ograb.cmd_list(json_mode=True)
        data = json.loads(buffer.getvalue())
        self.assertEqual(data["installed"], [{"name": "user/model:1", "size": 20}])

    def test_rm_removes_namespaced_model(self) -> None:
        self._write_manifest(
            "manifests/registry.ollama.ai",
            "user/model",
            "1",
            ["sha256:cfg", "sha256:aaa", "sha256:shared"],
        )
        self._write_manifest(
            "manifests-v2/ollama.com",
            "user/model",
            "1",
            ["sha256:cfg", "sha256:aaa", "sha256:shared"],
        )
        self._write_manifest(
            "manifests/registry.ollama.ai", "library/other", "1", ["sha256:shared"]
        )
        for digest in ("cfg", "aaa", "shared"):
            (self.blobs / f"sha256-{digest}").write_bytes(b"x" * 10)

        with redirect_stdout(io.StringIO()) as buffer:
            code = ograb.cmd_rm("user/model:1", assume_yes=True)

        self.assertEqual(code, 0)
        self.assertIn("user/model:1", buffer.getvalue())
        for root in ("manifests/registry.ollama.ai", "manifests-v2/ollama.com"):
            self.assertFalse((self.models / root / "user" / "model").exists())
        self.assertFalse((self.blobs / "sha256-cfg").exists())
        self.assertFalse((self.blobs / "sha256-aaa").exists())
        self.assertTrue((self.blobs / "sha256-shared").exists())
        self.assertTrue(
            (self.models / "manifests/registry.ollama.ai/library/other/1").is_file()
        )


class HlsFallbackTests(unittest.TestCase):
    def test_ytdlp_stdout_goes_to_stderr_only_in_json_mode(self) -> None:
        with TemporaryDirectory() as tmp:
            out_tmpl = Path(tmp) / "video.%(ext)s"
            downloaded = Path(tmp) / "video.mp4"
            downloaded.write_bytes(b"x")
            with mock.patch.object(grab, "ytdlp_bin", return_value="yt-dlp"):
                with mock.patch.object(grab.subprocess, "run") as run:
                    run.return_value = mock.Mock(returncode=0)
                    with mock.patch.object(grab, "JSON_MODE", True):
                        got = grab.run_ytdlp_download(
                            "https://example.test/stream", "5", out_tmpl, {}
                        )
                    self.assertEqual(got, downloaded)
                    self.assertIs(run.call_args.kwargs.get("stdout"), sys.stderr)

                    run.reset_mock()
                    with mock.patch.object(grab, "JSON_MODE", False):
                        grab.run_ytdlp_download(
                            "https://example.test/stream", "5", out_tmpl, {}
                        )
                    self.assertNotIn("stdout", run.call_args.kwargs)

    def test_hls_stream_keeps_its_extension(self) -> None:
        from grabcore.sources import Choice, Stream

        class FakeState:
            def __init__(self) -> None:
                self.entries: dict[str, dict] = {}

            def find_reusable(self, url, format_ids):
                return None

            def new_id(self) -> str:
                return "eid123"

            def get_entry(self, eid):
                return self.entries.get(eid)

            def add_entry(self, entry):
                self.entries[entry["id"]] = dict(entry)
                return entry

            def update_entry(self, eid, **fields):
                self.entries.setdefault(eid, {}).update(fields)

        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "vids"
            cfg = {
                "dest": str(dest),
                "connections": 2,
                "retries": 1,
                "proxy": None,
                "filename": "{id} - {title}",
            }
            choice = Choice(
                label="av muxed",
                kind="av",
                streams=[
                    Stream(
                        fmt={"format_id": "4", "protocol": "m3u8_native", "ext": "mp4"},
                        kind="av",
                    )
                ],
            )
            templates: list[str] = []

            def fake_ytdlp(url, format_id, out_tmpl, cfg):
                templates.append(out_tmpl.name)
                got = out_tmpl.with_name(
                    out_tmpl.name.replace("%(ext)s", "mp4")
                )
                got.write_bytes(b"video-bytes")
                return got

            with mock.patch.object(grab, "preflight"), mock.patch.object(
                grab, "state", FakeState()
            ), mock.patch.object(grab, "run_ytdlp_download", side_effect=fake_ytdlp):
                with redirect_stdout(io.StringIO()):
                    out = grab.run_choice(
                        "https://example.test/w/abc",
                        {"id": "abc", "title": "Big Buck"},
                        choice,
                        cfg,
                        platform="Other",
                    )

            self.assertEqual(templates, ["av.%(ext)s"])
            self.assertEqual(out.name, "abc - Big Buck.mp4")
            self.assertEqual(out.read_bytes(), b"video-bytes")


class OgrabHelpTests(unittest.TestCase):
    def test_single_dash_help_shows_grouped_guide(self) -> None:
        buffer = io.StringIO()
        with mock.patch.object(ograb, "load_config", return_value={}):
            with redirect_stdout(buffer):
                ograb.main(["-help"])
        out = buffer.getvalue()
        for section in ("download:", "manage:", "help:"):
            self.assertIn(section, out)
        self.assertIn("ograb -help", out.lower())
        self.assertIn("ograb rm", out)


class OgrabManifestTests(unittest.TestCase):
    def test_fetch_manifest_retries_transient_failure(self) -> None:
        manifest = {"config": {"digest": "sha256:cfg", "size": 1}, "layers": []}
        calls: list[str] = []

        def fake_get(url, headers=None, timeout=30, proxy=None):
            calls.append(url)
            if len(calls) == 1:
                raise ConnectionResetError("remote closed")
            return json.dumps(manifest).encode("utf-8")

        with mock.patch.object(ograb, "http_get", side_effect=fake_get):
            with mock.patch.object(ograb.time, "sleep") as sleep:
                host, got = ograb.fetch_manifest("library/tiny", "1")

        self.assertEqual(host, "https://registry.ollama.ai")
        self.assertEqual(got, manifest)
        self.assertEqual(len(calls), 2)
        sleep.assert_called_once_with(1)

    def test_fetch_manifest_does_not_retry_404_on_same_host(self) -> None:
        calls: list[str] = []

        def fake_get(url, headers=None, timeout=30, proxy=None):
            calls.append(url)
            raise urllib.error.HTTPError(
                url, 404, "not found", {}, io.BytesIO(b"")
            )

        with mock.patch.object(ograb, "http_get", side_effect=fake_get):
            with mock.patch.object(ograb.time, "sleep") as sleep:
                with self.assertRaises(ograb.DownloadError):
                    ograb.fetch_manifest("library/missing", "1")

        self.assertEqual(len(calls), len(ograb.REGISTRIES))
        sleep.assert_not_called()

    def test_fetch_manifest_gives_up_after_retries(self) -> None:
        with mock.patch.object(
            ograb, "http_get", side_effect=OSError("offline")
        ) as get:
            with mock.patch.object(ograb.time, "sleep") as sleep:
                with self.assertRaises(ograb.DownloadError):
                    ograb.fetch_manifest("library/tiny", "1")
        self.assertEqual(get.call_count, 6)  # 3 attempts x 2 registries
        self.assertEqual(sleep.call_count, 4)


class OgrabAtomicManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.models = Path(self.tmp.name) / "models"
        self.patch = mock.patch.object(
            ograb, "ollama_models_dir", return_value=self.models
        )
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.tmp.cleanup()

    def test_write_manifests_writes_both_layouts_without_temp_files(self) -> None:
        manifest = {"config": {"digest": "sha256:x", "size": 1}, "layers": []}
        ograb.write_manifests("user/model", "1", manifest)
        for target in ograb.manifest_paths("user/model", "1"):
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")), manifest
            )
            self.assertEqual(list(target.parent.glob("*.tmp")), [])

    def test_failed_replace_keeps_old_manifest_and_cleans_temp(self) -> None:
        target = ograb.manifest_paths("library/tiny", "1")[0]
        target.parent.mkdir(parents=True, exist_ok=True)
        old = {"old": True}
        target.write_text(json.dumps(old), encoding="utf-8")

        with mock.patch.object(Path, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                ograb.write_manifests("library/tiny", "1", {"new": True})

        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), old)
        self.assertEqual(list(target.parent.glob("*.tmp")), [])


class OgrabListJsonTests(unittest.TestCase):
    def test_list_json_shape(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        models = root / "models"
        (models / "manifests" / "registry.ollama.ai" / "library" / "llama3.2").mkdir(parents=True)
        (models / "manifests" / "registry.ollama.ai" / "library" / "llama3.2" / "3b").write_text(
            json.dumps({"config": {"digest": "sha256:x", "size": 5}, "layers": []}),
            encoding="utf-8",
        )
        with mock.patch.object(ograb, "ollama_models_dir", return_value=models):
            with mock.patch.object(ograb, "WORK_DIR", root / "work"):
                buffer = io.StringIO()
                with redirect_stdout(buffer):
                    ograb.cmd_list(json_mode=True)
        data = json.loads(buffer.getvalue())
        self.assertEqual(data["installed"], [{"name": "llama3.2:3b", "size": 5}])
        self.assertEqual(data["partial"], [])


if __name__ == "__main__":
    unittest.main()
