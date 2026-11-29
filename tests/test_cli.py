"""CLI smoke tests: no network, isolated config folder."""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from grabcore import __version__

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["LOCALAPPDATA"] = self.tmp.name
        self.env["PYTHONIOENCODING"] = "utf-8"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "grab.py"), *args],
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    def test_version(self) -> None:
        result = self.run_cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn(f"grab {__version__}", result.stdout)

    def test_help_lists_update_command(self) -> None:
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("grab update", result.stdout)
        self.assertIn("setup --refresh", result.stdout)
        self.assertIn("grab doctor", result.stdout)

    def test_doctor_runs_without_network(self) -> None:
        result = self.run_cli("doctor")
        self.assertEqual(result.returncode, 0)
        self.assertIn("doctor", result.stdout)
        self.assertIn("python", result.stdout)

    def test_invalid_config_is_rejected(self) -> None:
        result = self.run_cli("config", "set", "connections", "99")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("between 1 and 32", result.stdout + result.stderr)

    def test_update_rejects_unknown_target(self) -> None:
        result = self.run_cli("update", "browser")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown target", result.stdout + result.stderr)

    def test_second_instance_is_refused(self) -> None:
        app = Path(self.tmp.name) / "grab"
        app.mkdir()
        # the parent test process is alive, so the child must treat it as
        # another running download and exit before touching the network.
        (app / "grab.lock").write_text(str(os.getpid()), encoding="utf-8")

        result = self.run_cli("update", "yt-dlp")
        self.assertEqual(result.returncode, 1)
        self.assertIn("already running", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
