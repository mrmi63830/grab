"""CLI smoke tests: no network, isolated config folder."""
from __future__ import annotations

import json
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

    def test_doctor_json_is_machine_readable(self) -> None:
        result = self.run_cli("doctor", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIn("yt-dlp", data)
        self.assertIn("lock", data)

    def test_list_json_is_machine_readable(self) -> None:
        result = self.run_cli("list", "--json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), [])

    def test_help_lists_p2_flags(self) -> None:
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--playlist", result.stdout)
        self.assertIn("--json", result.stdout)
        self.assertIn("--proxy", result.stdout)

    def test_single_dash_help_shows_grouped_guide(self) -> None:
        result = self.run_cli("-help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for section in ("download:", "manage:", "setup and repair:", "help:"):
            self.assertIn(section, result.stdout)
        self.assertIn("grab -help", result.stdout.lower())

    def test_config_filename_template_is_validated_and_saved(self) -> None:
        bad = self.run_cli("config", "set", "filename", "{title} {nope}")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("unknown placeholder", bad.stdout + bad.stderr)

        good = self.run_cli("config", "set", "filename", "{date} {title} [{id}]")
        self.assertEqual(good.returncode, 0, good.stderr)
        shown = self.run_cli("config")
        self.assertIn("{date} {title} [{id}]", shown.stdout)

    def test_config_proxy_normalizes_host_port(self) -> None:
        result = self.run_cli("config", "set", "proxy", "127.0.0.1:8080")
        self.assertEqual(result.returncode, 0, result.stderr)
        shown = self.run_cli("config")
        self.assertIn("http://127.0.0.1:8080", shown.stdout)

    def test_config_check_updates_boolean(self) -> None:
        bad = self.run_cli("config", "set", "check_updates", "maybe")
        self.assertNotEqual(bad.returncode, 0)
        good = self.run_cli("config", "set", "check_updates", "false")
        self.assertEqual(good.returncode, 0, good.stderr)
        shown = self.run_cli("config")
        self.assertIn("check_updates", shown.stdout)
        self.assertIn("False", shown.stdout)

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
