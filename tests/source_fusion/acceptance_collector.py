"""Fresh collection from the historical extraction packs, then manual CLI dry runs."""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from itertools import groupby
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import cli, collector, publish

if __package__:
    from .acceptance_controlled_render import ROOT, FOCUS, corpus_paths, snapshot
    from .acceptance_provider import capability, require_controlled
    from .container_evidence import _track
else:
    from acceptance_controlled_render import ROOT, FOCUS, corpus_paths, snapshot
    from acceptance_provider import capability, require_controlled
    from container_evidence import _track


class HistoricalCollection(unittest.TestCase):
    def test_collection(self):
        base = Path(os.environ.get("KURINA_FONT_ROOT", ROOT.parent / "Font_Authority"))
        counts = Counter()
        providers = set()
        for directory in (ROOT, base):
            self.addCleanup(lambda d=directory, before=snapshot(directory): self.assertTrue(before == snapshot(d)))
        for folder, group in groupby(corpus_paths(ROOT), key=lambda p: p.parent):
            root = base / folder.name.replace(" ", "_")
            info = json.loads((root / "mkvmerge-identification.json").read_bytes())
            tracks = tuple(collector.Track(p, p.stem, p.stem.split()[0]) for p in group)
            for track in tracks:
                path = track.path
                pack = collector.Pack(root, int(_track(info["tracks"], path.stem)),
                                      root / "extracted-subtitles" / path.name,
                                      folder.name == "Bleach 01" and path.stem == "French Full")
                with TemporaryDirectory() as work, patch.object(
                        publish, "publish_candidate", side_effect=AssertionError("unexpected writer")):
                    dest = Path(work).resolve() / "bundle.json"
                    result = collector.collect(collector.Request(
                        track, folder.name, path.stem.split()[1], tuple(t for t in tracks if t != track),
                        FOCUS.get((folder.name, path.stem), ()), pack, output=dest))
                    providers.add(capability(result.provider))
                    self.assertEqual(sha256(dest.read_bytes()).hexdigest(), result.pin)
                    expected = "REVIEW" if folder.name == "Bleach 01" else "READY"
                    if result.provider == "coretext":
                        expected = "UNSUPPORTED"
                    self.assertEqual(result.verdict, expected, result.reasons)
                    with redirect_stdout(StringIO()) as out:
                        code = cli.main([str(path), "--evidence", str(dest),
                                         "--trusted-sha256", result.pin, "--json"])
                    self.assertEqual(code, {"READY": 0, "REVIEW": 2, "UNSUPPORTED": 5}[expected])
                    report = json.loads(out.getvalue())
                    self.assertEqual(report["readiness"], expected)
                    self.assertFalse(report["attempted"])
                    self.assertEqual(list(dest.parent.iterdir()), [dest])
                    counts[expected] += 1
                    print("3I", folder.name, path.stem, expected, flush=True)
                self.assertFalse(dest.parent.exists())
        self.assertEqual(sum(counts.values()), 11)
        require_controlled(providers)
        self.assertEqual(counts, {"READY": 8, "REVIEW": 3})
