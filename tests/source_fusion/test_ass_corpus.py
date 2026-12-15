"""Exercise the private corpus selector with empty synthetic files only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .acceptance_ass_document import corpus_paths


class CorpusSelectionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.expected = []
        for episode, count in (("01", 3), ("12", 4), ("13", 4), ("122", 4), ("215", 3), ("221", 3)):
            folder = self.root / f"Bleach {episode}"
            folder.mkdir()
            for track in ("English Full", "English Forced", "French Full", "French Forced")[:count]:
                path = folder / f"{track}.ass"
                path.touch()
                if episode in ("01", "12", "13"):
                    self.expected.append(path)

    def test_selects_only_historical_tracks_among_21_files(self):
        self.assertEqual(corpus_paths(self.root), sorted(self.expected))
        (self.root / "Bleach 01" / "French Forced.ass").touch()
        self.assertEqual(corpus_paths(self.root), sorted(self.expected))

    def test_unrelated_tracks_cannot_replace_missing_fixture(self):
        (self.root / "Bleach 12" / "French Full.ass").unlink()
        with self.assertRaisesRegex(FileNotFoundError, "Bleach 12/French Full"):
            corpus_paths(self.root)
