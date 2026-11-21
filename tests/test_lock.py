"""Lock tests: own lock, live owner refused, stale lock taken over."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from grabcore import lock


class LockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / "grab.lock"

    def tearDown(self) -> None:
        lock.release(self.path, os.getpid())
        self.tmp.cleanup()

    def test_acquire_writes_pid_and_release_removes(self) -> None:
        lock.acquire(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), str(os.getpid()))

        lock.release(self.path, os.getpid())
        self.assertFalse(self.path.exists())

    def test_live_owner_is_refused(self) -> None:
        lock.acquire(self.path, pid=4242)
        with mock.patch("grabcore.lock._pid_alive", return_value=True):
            with self.assertRaises(lock.AlreadyRunning) as ctx:
                lock.acquire(self.path)
        self.assertEqual(ctx.exception.pid, 4242)
        self.assertIn("4242", str(ctx.exception))

    def test_stale_lock_is_taken_over(self) -> None:
        lock.acquire(self.path, pid=4242)
        with mock.patch("grabcore.lock._pid_alive", return_value=False):
            lock.acquire(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), str(os.getpid()))

    def test_release_does_not_remove_someone_elses_lock(self) -> None:
        lock.acquire(self.path, pid=4242)
        lock.release(self.path, os.getpid())
        self.assertTrue(self.path.exists())


if __name__ == "__main__":
    unittest.main()
