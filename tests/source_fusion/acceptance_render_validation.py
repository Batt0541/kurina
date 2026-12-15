"""Private sample evidence. UNVERIFIED is explicitly reported as a skip."""
from hashlib import sha256
from itertools import groupby
import unittest

from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.render_validation import State, validate
from kurina.source_fusion.semantics import analyse

if __package__:
    from .acceptance_ass_document import ROOT, corpus_paths
else:
    from acceptance_ass_document import ROOT, corpus_paths


FOCUS = {
    ("Bleach 01", "English Forced"): (243, 244),
    ("Bleach 01", "English Full"): (102, 106, 114, 232, 233, 234, 235, 513, 515, 525,
                                    527, 529, 537, 538, 555, 556, 557, 559),
    ("Bleach 01", "French Full"): (3887, 3890, 3894, 3983),
    ("Bleach 12", "English Full"): (170, 171, 172, 373),
    ("Bleach 13", "English Full"): (332, 333, 334, 337, 338, 348, 349, 351, 352, 360, 361,
                                    362, 363, 413, 414, *range(475, 482)),
}


class RenderAcceptance(unittest.TestCase):
    def test_historical_rendering(self):
        paths = corpus_paths(ROOT)
        self.assertEqual(len(paths), 11)
        inventory = set(ROOT.rglob("*"))
        before = {p: sha256(p.read_bytes()).hexdigest() for p in paths}
        results = []
        for folder, group in groupby(paths, key=lambda p: p.parent):
            files = list(group)
            episode = analyse(*(parse_ass(p.read_text(encoding="utf-8-sig"), source=p.stem,
                                          language=p.stem.split()[0]) for p in files))
            for path, analysis in zip(files, episode.tracks):
                data = path.read_bytes()
                doc = parse_document(data)
                plan = plan_document(doc, analysis)
                candidate = transform(doc, plan)
                focus = FOCUS.get((folder.name, path.stem), ())
                result = validate(data, candidate, plan, focus=focus)
                results.append(result)
                self.assertEqual(result.source_digest, before[path])
                self.assertEqual(sha256(candidate.candidate).hexdigest(), result.candidate_digest)
                if len(results) == 1:
                    print("Renderer", result.renderer)
                print(folder.name, path.stem, result.state.value, result.fonts.status.value,
                      result.fonts.same_selection, result.fonts.fallback, result.canvas,
                      "requested", len(result.points), "compared", len(result.samples),
                      "exact", len(result.samples)-len(result.mismatches), "different", len(result.mismatches),
                      "unverified", len(result.samples) if result.state == State.UNVERIFIED else 0,
                      "blocked", len(result.points)-len(result.samples), "alias coverage",
                      len(result.covered_aliases), len(plan.aliases), result.reasons,
                      result.source_digest, result.candidate_digest,
                      "unavailable", result.fonts.unavailable, "faces", result.fonts.selections)
                if result.state != State.BLOCKED:
                    self.assertEqual(len(result.points), len(result.samples))
                    self.assertEqual(len(result.covered_aliases), len(plan.aliases))
                    for line in focus:
                        self.assertTrue(any(f"line {line}" in p.reasons for p in result.points))
        self.assertTrue(set(ROOT.rglob("*")) == inventory)
        self.assertTrue(all(sha256(p.read_bytes()).hexdigest() == before[p] for p in paths))
        print("Source hashes and fixture inventory unchanged")
        self.assertFalse(any(r.state == State.BLOCKED or r.mismatches for r in results))
        unknown = sum(r.state == State.UNVERIFIED for r in results)
        if unknown:
            self.skipTest(f"{unknown} documents UNVERIFIED; see per-document font evidence")
        self.assertTrue(all(r.state == State.EQUIVALENT for r in results))
