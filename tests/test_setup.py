"""Setup tests: skip installed tools, atomic update, refresh and update command."""
from __future__ import annotations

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

        def fake_download(url: str, target: Path, label: str) -> Path:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"new")
            return target

        with mock.patch("grabcore.setup._download", side_effect=fake_download):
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
            "grabcore.setup._download", side_effect=DownloadError("network down")
        ):
            with self.assertRaises(setup.SetupError):
                setup.install_ytdlp(force=True)

        self.assertEqual(dest.read_bytes(), b"old")

    def test_update_rejects_unknown_target(self) -> None:
        self.assertEqual(setup.run_update("browser"), 2)

    def test_update_ytdlp_calls_force_install(self) -> None:
        with mock.patch("grabcore.setup.install_ytdlp") as install:
            self.assertEqual(setup.run_update("yt-dlp"), 0)
        install.assert_called_once_with(force=True)

    def test_ffmpeg_update_on_posix_prints_hint(self) -> None:
        with mock.patch("grabcore.setup.os.name", "posix"):
            with mock.patch("grabcore.setup.install_ffmpeg") as install:
                self.assertEqual(setup.run_update("ffmpeg"), 0)
        install.assert_not_called()

    def test_refresh_updates_ytdlp_even_when_everything_is_present(self) -> None:
        tools = {"python": "3.12", "yt-dlp": "/bin/yt-dlp", "ffmpeg": "/bin/ffmpeg"}
        with mock.patch("grabcore.setup.check_tools", return_value=tools):
            with mock.patch("grabcore.setup.install_ytdlp") as install:
                self.assertEqual(setup.run_setup(refresh=True), 0)
        install.assert_called_once_with(force=True)


if __name__ == "__main__":
    unittest.main()
