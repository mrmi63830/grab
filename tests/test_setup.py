"""Setup tests: skip installed tools, atomic update, checksum, refresh, POSIX."""
from __future__ import annotations

import hashlib
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from grabcore import setup
from grabcore.engine import DownloadError


class SetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.bin = Path(self.tmp.name) / "bin"
        self.patches = [
            mock.patch("grabcore.setup._bin_dir", return_value=self.bin),
            mock.patch("grabcore.setup._verify"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def _dest(self) -> Path:
        return self.bin / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")

    def _sums(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        return f"{digest}  {self._dest().name}\n"

    def test_installed_ytdlp_is_not_downloaded_again(self) -> None:
        dest = self._dest()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"old")

        with mock.patch("grabcore.setup._download") as download:
            with mock.patch("grabcore.setup._tool_version", return_value="1.0"):
                path = setup.install_ytdlp()
        download.assert_not_called()
        self.assertEqual(path, str(dest))

    def test_force_update_swaps_the_binary(self) -> None:
        dest = self._dest()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"old")

        def fake_download(url: str, target: Path, label: str, proxy=None) -> Path:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"new")
            return target

        with mock.patch("grabcore.setup._download", side_effect=fake_download):
            with mock.patch("grabcore.setup._fetch_text", return_value=self._sums(b"new")):
                with mock.patch(
                    "grabcore.setup._tool_version", side_effect=["1.0", "2.0"]
                ):
                    setup.install_ytdlp(force=True)

        self.assertEqual(dest.read_bytes(), b"new")
        self.assertFalse(
            dest.with_name(dest.name + ".new").exists(),
            "temporary binary was not cleaned up",
        )

    def test_failed_update_keeps_the_working_binary(self) -> None:
        dest = self._dest()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"old")

        with mock.patch(
            "grabcore.setup._fetch_text", return_value=self._sums(b"new")
        ):
            with mock.patch(
                "grabcore.setup._download", side_effect=DownloadError("network down")
            ):
                with self.assertRaises(setup.SetupError):
                    setup.install_ytdlp(force=True)

        self.assertEqual(dest.read_bytes(), b"old")

    def test_checksum_mismatch_removes_the_partial_download(self) -> None:
        dest = self._dest()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"old")

        def fake_download(url: str, target: Path, label: str, proxy=None) -> Path:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"evil")
            return target

        with mock.patch("grabcore.setup._download", side_effect=fake_download):
            with mock.patch(
                "grabcore.setup._fetch_text",
                return_value="0" * 64 + f"  {dest.name}\n",
            ):
                with self.assertRaises(setup.SetupError):
                    setup.install_ytdlp(force=True)

        self.assertEqual(dest.read_bytes(), b"old")
        self.assertFalse(dest.with_name(dest.name + ".new").exists())

    def test_checksum_parser_accepts_gnu_and_star_formats(self) -> None:
        digest = "a" * 64
        self.assertEqual(
            setup._expected_sha256(f"{digest}  yt-dlp.exe\n", "yt-dlp.exe"), digest
        )
        self.assertEqual(
            setup._expected_sha256(f"{digest} *yt-dlp\n", "yt-dlp"), digest
        )
        self.assertIsNone(setup._expected_sha256(f"{digest}  other\n", "yt-dlp"))

    def test_missing_checksum_entry_aborts_before_download(self) -> None:
        with mock.patch("grabcore.setup._fetch_text", return_value="nothing here"):
            with mock.patch("grabcore.setup._download") as download:
                with self.assertRaises(setup.SetupError):
                    setup.install_ytdlp(force=True)
        download.assert_not_called()

    def test_update_rejects_unknown_target(self) -> None:
        self.assertEqual(setup.run_update("browser"), 2)

    def test_update_ytdlp_calls_force_install(self) -> None:
        with mock.patch("grabcore.setup.install_ytdlp") as install:
            self.assertEqual(setup.run_update("yt-dlp"), 0)
        install.assert_called_once_with(force=True, proxy=None)

    def test_ffmpeg_update_on_posix_prints_hint(self) -> None:
        with mock.patch("grabcore.setup.can_install_ffmpeg", return_value=False):
            with mock.patch("grabcore.setup.install_ffmpeg") as install:
                self.assertEqual(setup.run_update("ffmpeg"), 0)
        install.assert_not_called()

    def test_refresh_updates_ytdlp_even_when_everything_is_present(self) -> None:
        tools = {"python": "3.12", "yt-dlp": "/bin/yt-dlp", "ffmpeg": "/bin/ffmpeg"}
        with mock.patch("grabcore.setup.check_tools", return_value=tools):
            with mock.patch("grabcore.setup.install_ytdlp") as install:
                self.assertEqual(setup.run_setup(refresh=True), 0)
        install.assert_called_once_with(force=True, proxy=None)

    def test_posix_setup_does_not_try_to_install_ffmpeg(self) -> None:
        tools = {"python": "3.12", "yt-dlp": "/bin/yt-dlp", "ffmpeg": None}
        with mock.patch("grabcore.setup.check_tools", return_value=tools):
            with mock.patch("grabcore.setup.can_install_ffmpeg", return_value=False):
                with mock.patch("grabcore.setup.install_ffmpeg") as install:
                    self.assertEqual(setup.run_setup(assume_yes=True), 0)
        install.assert_not_called()

    def test_posix_setup_still_installs_ytdlp(self) -> None:
        first = {"python": "3.12", "yt-dlp": None, "ffmpeg": None}
        final = {"python": "3.12", "yt-dlp": "/bin/yt-dlp", "ffmpeg": None}
        with mock.patch(
            "grabcore.setup.check_tools", side_effect=[first, final]
        ):
            with mock.patch("grabcore.setup.can_install_ffmpeg", return_value=False):
                with mock.patch("grabcore.setup.install_ytdlp") as ytdlp:
                    with mock.patch("grabcore.setup.install_ffmpeg") as ffmpeg:
                        self.assertEqual(setup.run_setup(assume_yes=True), 0)
        ytdlp.assert_called_once()
        ffmpeg.assert_not_called()


if __name__ == "__main__":
    unittest.main()
