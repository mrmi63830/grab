"""Doctor tests: diagnostics stay local and report the right state."""
from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from grabcore import doctor


class DoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(
                doctor,
                "load_config",
                return_value={
                    "dest": str(self.root / "videos"),
                    "connections": 16,
                    "retries": 6,
                    "cookies_from_browser": None,
                },
            ),
            mock.patch.object(
                doctor,
                "tool_path",
                side_effect=lambda name: f"/bin/{name}" if name == "yt-dlp" else None,
            ),
            mock.patch.object(
                doctor,
                "_tool_version",
                side_effect=lambda name, exe: "2026.10.26" if name == "yt-dlp" else "",
            ),
            mock.patch.object(
                doctor.state,
                "load_history",
                return_value=[
                    {"id": "ok", "status": "done"},
                    {"id": "bad", "status": "error", "error": "connection reset"},
                ],
            ),
            mock.patch.object(doctor, "APP_DIR", self.root / "app"),
        ]
        for patch in self.patches:
            patch.start()
        (self.root / "app").mkdir()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def test_collect_reports_tools_and_history(self) -> None:
        data = doctor.collect()
        self.assertEqual(data["yt-dlp"]["version"], "2026.10.26")
        self.assertEqual(data["ffmpeg"]["path"], None)
        self.assertEqual(data["history"]["total"], 2)
        self.assertEqual(data["history"]["error_count"], 1)
        self.assertEqual(data["history"]["unfinished"], 1)
        self.assertFalse(data["lock"]["held"])

    def test_run_doctor_prints_a_report(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            doctor.run_doctor()
        text = buffer.getvalue()
        self.assertIn("doctor", text)
        self.assertIn("yt-dlp", text)
        self.assertIn("connection reset", text)

    def test_live_lock_is_reported(self) -> None:
        (self.root / "app" / "grab.lock").write_text("4242", encoding="utf-8")
        with mock.patch.object(doctor, "_pid_alive", return_value=True):
            data = doctor.collect()
        self.assertTrue(data["lock"]["held"])
        self.assertEqual(data["lock"]["pid"], 4242)


if __name__ == "__main__":
    unittest.main()
