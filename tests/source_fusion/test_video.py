"""End-to-end decoding of temporary, generated video without audio or subtitles."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kurina.source_fusion import Identity, ScanError, Timeline, compare


class InputTests(unittest.TestCase):
    def test_missing_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.mkv"
            with self.assertRaises(ScanError):
                compare(path, path)
            self.assertFalse(path.exists())


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed for generated media")
class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.base = cls.root / "Example 30.mkv"
        cls.offset = cls.root / "Example S02E03.mkv"
        cls.cut = cls.root / "cut.mkv"
        cls.drift = cls.root / "drift.mkv"

        def generate(*args):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args[:-1],
                            "-c:v", "ffv1", args[-1]], check=True, timeout=30)

        generate("-f", "lavfi", "-i", "testsrc2=size=128x96:rate=8:duration=32", cls.base)
        generate("-i", cls.base, "-vf", "tpad=start_duration=3", cls.offset)
        generate("-i", cls.base, "-vf", r"select=not(between(t\,12\,14)),setpts=N/8/TB", cls.cut)
        generate("-i", cls.base, "-vf", "setpts=1.01*PTS", cls.drift)

    def test_repeatable_no_files_written(self):
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.iterdir()}

        before = snapshot()
        with patch.dict(os.environ, {"FFREPORT": f"file={self.root}/unexpected.log"}):
            first = compare(self.base, self.offset)
        self.assertEqual(first, compare(self.base, self.offset))
        self.assertEqual(before, snapshot())
        self.assertEqual(first.base.episode, 30)
        self.assertEqual((first.donor.season, first.donor.episode), (2, 3))
        self.assertEqual(first.identity.verdict, Identity.LIKELY)
        self.assertEqual(first.timeline, Timeline.OFFSET)
        self.assertAlmostEqual(first.correction.delay, -3)

    def test_exact_visual_match(self):
        result = compare(self.base, self.base)
        self.assertEqual(result.timeline, Timeline.MATCH)
        self.assertTrue(result.safe_to_continue)

    def test_visual_drift(self):
        result = compare(self.base, self.drift)
        self.assertEqual(result.timeline, Timeline.DRIFT)
        self.assertAlmostEqual(result.fit.slope, 1.01, delta=0.002)

    def test_visual_cut(self):
        result = compare(self.base, self.cut)
        self.assertEqual(result.timeline, Timeline.CUT)
        self.assertFalse(result.safe_to_continue)
        self.assertIsNone(result.correction)

    def test_invalid_video(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.mkv"
            path.write_bytes(b"invalid")
            with self.assertRaises(ScanError):
                compare(path, self.base)
            self.assertEqual(path.read_bytes(), b"invalid")
