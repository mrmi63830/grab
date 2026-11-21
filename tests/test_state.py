"""State tests: history cap, updates, reusable entries, chunk-state roundtrip."""
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from grabcore import state


class StateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.history = self.root / "history.json"
        self.patches = [
            mock.patch.object(state, "HISTORY_PATH", self.history),
            mock.patch.object(state, "app_dir", lambda: self.root),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def test_history_is_capped_at_300(self) -> None:
        items = [{"id": str(i)} for i in range(305)]
        state.save_history(items)
        saved = state.load_history()
        self.assertEqual(len(saved), 300)
        self.assertEqual(saved[0]["id"], "5")

    def test_update_entry_changes_only_the_target(self) -> None:
        one = state.add_entry({"id": "one", "url": "u1", "status": "downloading"})
        state.add_entry({"id": "two", "url": "u2", "status": "done"})
        state.update_entry(one["id"], status="done", path="/tmp/a.mp4")

        updated = state.get_entry("one")
        self.assertEqual(updated["status"], "done")
        self.assertEqual(updated["path"], "/tmp/a.mp4")
        self.assertEqual(state.get_entry("two")["status"], "done")
        self.assertIsNone(state.get_entry("missing"))

    def test_find_reusable_matches_url_and_formats(self) -> None:
        state.add_entry(
            {
                "id": "a",
                "url": "https://example.com/v",
                "status": "incomplete",
                "streams": [{"format_id": "137"}, {"format_id": "140"}],
            }
        )
        state.add_entry(
            {
                "id": "b",
                "url": "https://example.com/v",
                "status": "done",
                "streams": [{"format_id": "137"}, {"format_id": "140"}],
            }
        )

        found = state.find_reusable(
            "https://example.com/v", ["140", "137"]
        )
        self.assertIsNotNone(found)
        self.assertEqual(found["id"], "a")
        self.assertIsNone(
            state.find_reusable("https://example.com/other", ["137", "140"])
        )

    def test_chunk_state_roundtrip_and_drop(self) -> None:
        target = self.root / "video.mp4"
        data = {"version": 1, "total": 1024, "chunks": [{"i": 0, "done": 512}]}

        self.assertIsNone(state.load_state(target))
        state.save_state(target, data)
        self.assertEqual(state.load_state(target), data)

        state.drop_state(target)
        self.assertIsNone(state.load_state(target))


if __name__ == "__main__":
    unittest.main()
