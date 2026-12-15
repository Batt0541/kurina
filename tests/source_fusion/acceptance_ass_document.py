"""Opt-in local corpus checks. Only aggregate counts and line numbers are reported."""
from collections import Counter
import hashlib
from pathlib import Path
import unittest

from kurina.source_fusion.ass import read_ass
from kurina.source_fusion.ass_document import parse_document


ROOT = Path(__file__).resolve().parents[2] / "local-fixtures/source-fusion/Subtitle_Fixtures"


class DocumentAcceptance(unittest.TestCase):
    def test_recovered_corpus(self):
        paths = sorted(ROOT.rglob("*.ass"))
        self.assertEqual(len(paths), 11)
        totals = Counter()
        clips = {("Bleach 01", "English Forced"): [243, 244],
                 ("Bleach 01", "English Full"): [537, 538],
                 ("Bleach 01", "French Full"): [3983]}
        for path in paths:
            with self.subTest(episode=path.parent.name, track=path.stem):
                data = path.read_bytes()
                doc = parse_document(data)
                self.assertTrue(doc.reconstruct() == data)
                self.assertEqual(doc.digest, hashlib.sha256(data).hexdigest())
                lines = data.splitlines(keepends=True)
                self.assertEqual(len(doc.records), len(lines))
                observed = Counter()
                for number, (line, record) in enumerate(zip(lines, doc.records), 1):
                    self.assertEqual(record.identity.line, number)
                    self.assertTrue(record.raw == line == data[record.start:record.stop])
                    kind = line.partition(b":")[0].lower()
                    if line.startswith(b"["):
                        self.assertEqual(record.identity.kind, "section")
                    if kind in (b"dialogue", b"comment", b"style"):
                        self.assertEqual(record.identity.kind, kind.decode())
                        observed[record.identity.kind] += 1
                        if kind == b"dialogue":
                            fields = line.split(b",", 3)
                            self.assertEqual(record.zero_duration, fields[1] == fields[2])
                            observed["zero"] += record.zero_duration
                expected = clips.get((path.parent.name, path.stem), [])
                self.assertEqual([(i.line, i.code) for i in doc.diagnostics],
                                 [(line, "empty_clip") for line in expected])
                track = read_ass(path, language=path.stem.split()[0])
                self.assertEqual(len(doc.phase2_identities(track)), observed["dialogue"])
                self.assertEqual(len(track.styles), observed["style"])
                self.assertTrue(path.read_bytes() == data)
                totals.update(observed)
                print(path.parent.name, path.stem, dict(observed))
        self.assertEqual(totals, Counter(dialogue=46716, comment=873, style=190, zero=1440))
