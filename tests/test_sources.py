"""Source tests: platform detection and playlist-to-first-video handling."""
from __future__ import annotations

import unittest

from grabcore.sources import (
    YtdlpError,
    detect_platform,
    first_video,
    guess_title,
    has_subtitles,
)


class SourcesTests(unittest.TestCase):
    def test_detect_platform(self) -> None:
        self.assertEqual(detect_platform("https://youtu.be/abc"), "YouTube")
        self.assertEqual(
            detect_platform("https://www.instagram.com/reel/abc/"), "Instagram"
        )
        self.assertEqual(detect_platform("https://x.com/user/status/1"), "X (Twitter)")
        self.assertEqual(detect_platform("https://example.com/v"), "Other")

    def test_first_video_passes_normal_info_through(self) -> None:
        info = {"id": "abc", "title": "one", "formats": [{"url": "u"}]}
        picked, note = first_video(info)
        self.assertIs(picked, info)
        self.assertIsNone(note)

    def test_first_video_takes_the_first_playlist_entry(self) -> None:
        entry = {"id": "first", "formats": [{"url": "u"}]}
        info = {
            "_type": "playlist",
            "title": "My mix",
            "playlist_count": 12,
            "entries": [entry, {"id": "second"}],
        }
        picked, note = first_video(info)
        self.assertIs(picked, entry)
        self.assertIn("My mix", note)
        self.assertIn("12", note)

    def test_empty_playlist_is_an_error(self) -> None:
        with self.assertRaises(YtdlpError):
            first_video({"_type": "playlist", "entries": []})

    def test_subtitles_and_title(self) -> None:
        self.assertTrue(has_subtitles({"subtitles": {"ur": [{}]}}))
        self.assertFalse(has_subtitles({"subtitles": {"fr": [{}]}}))
        self.assertEqual(guess_title({"title": "hello"}), "hello")
        self.assertEqual(guess_title({}), "video")


if __name__ == "__main__":
    unittest.main()
