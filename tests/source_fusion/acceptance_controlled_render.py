"""Private F3 acceptance. Each episode supplies its own complete attachment bundle."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from itertools import groupby
import os
from pathlib import Path
import unittest

from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.controlled_render import Verdict, validate
from kurina.source_fusion.font_assets import inventory
from kurina.source_fusion.semantics import analyse

if __package__:
    from .acceptance_ass_document import ROOT, corpus_paths
    from .acceptance_render_validation import FOCUS
    from .container_evidence import association, evidence
else:
    from acceptance_ass_document import ROOT, corpus_paths
    from acceptance_render_validation import FOCUS
    from container_evidence import association, evidence


def snapshot(root):
    return {p.relative_to(root): sha256(p.read_bytes()).digest()
            for p in root.rglob("*") if p.is_file()}


def report(label, result, plan):
    rgb = result.comparison
    print("DOC", label, result.verdict.value, result.reason, result.isolated, result.equal_traces,
          len(rgb.samples) if rgb else 0, len(rgb.mismatches) if rgb else 0,
          len(rgb.covered_aliases) if rgb else 0, len(plan.aliases))
    print("digests", result.source_digest, result.candidate_digest,
          "container", result.provenance[0].container, "track", result.provenance[0].track,
          "requests", result.requested)
    if rgb:
        print("renderer", rgb.renderer, "canvas", rgb.canvas, "aliases", rgb.covered_aliases)
    seen = {}
    for side, batches in (("original", result.original), ("candidate", result.candidate)):
        for batch in batches:
            ids = []
            for choice in batch.choices:
                s = choice.selected
                if choice not in seen:
                    seen[choice] = len(seen)
                    sources = [(p.path, p.uid) for p in result.provenance if p.recovered_digest == s.digest]
                    print("selection", seen[choice], s.family, s.weight, s.slant, s.file,
                          s.digest, s.index, s.reported_name, s.face.families, choice.fallback, sources)
                ids.append(seen[choice])
            print(side, batch.timestamps, ids, "diagnostics by selection position", Counter(batch.diagnostics))
    print("GLYPHS", label, Counter(msg for batch in result.original for _, msg in batch.diagnostics))
    print("TRACE", label, " ".join(
        f"{c.selected.family}/{c.selected.weight}/{c.selected.slant}="
        f"{c.selected.reported_name}[{c.selected.index}]{'*' if c.fallback else ''}" for c in seen))


class ControlledAcceptance(unittest.TestCase):
    def test_historical(self):
        base = Path(os.environ.get("KURINA_FONT_ROOT", ROOT.parent / "Font_Authority"))
        self.addCleanup(self.assert_snapshot, ROOT, snapshot(ROOT))
        totals = Counter()
        for folder, group in groupby(corpus_paths(ROOT), key=lambda p: p.parent):
            paths = list(group)
            bundle = base / folder.name.replace(" ", "_")
            self.addCleanup(self.assert_snapshot, bundle, snapshot(bundle))
            root = bundle / "attachments"
            assets = inventory(root)
            self.assertEqual(len(assets), 166)
            revision = ROOT / "Bleach 01/French Full.ass"
            proofs = evidence(bundle, assets, [p for p in paths if p != revision])
            episode = analyse(*(parse_ass(p.read_text(encoding="utf-8-sig"), source=p.stem,
                                          language=p.stem.split()[0]) for p in paths))
            for path, analysis in zip(paths, episode.tracks):
                with self.subTest(path=path.name, episode=folder.name):
                    data = path.read_bytes()
                    doc = parse_document(data)
                    plan = plan_document(doc, analysis)
                    if path == revision:
                        other = parse_document((bundle / "extracted-subtitles" / path.name).read_bytes())
                        with self.assertRaises(ValueError):
                            association(doc, other)
                        pins = tuple(replace(p, documents=(), track="", extraction="", notes="Pack only")
                                     for p in next(iter(proofs.values())))
                    else:
                        pins = proofs[path.name]
                    focus = FOCUS.get((folder.name, path.stem), ())
                    result = validate(data, transform(doc, plan), plan, root, pins, focus=focus)
                    report(str(path.relative_to(ROOT)), result, plan)
                    self.assertTrue(result.isolated, result.reason)
                    self.assertTrue(result.equal_traces)
                    self.assertEqual(result.associated, path != revision)
                    self.assertNotIn(result.verdict, (Verdict.BLOCKED, Verdict.CONTROLLED_MISMATCH))
                    self.assertEqual(result.verdict == Verdict.PROVENANCE_UNVERIFIED, path == revision)
                    rgb = result.comparison
                    self.assertFalse(rgb.mismatches)
                    self.assertEqual(len(rgb.samples), 96)
                    self.assertEqual(len(rgb.covered_aliases), len(plan.aliases))
                    totals[result.verdict.value] += 1
                    totals["pairs"] += len(rgb.samples)
                    totals["aliases"] += len(rgb.covered_aliases)
        print("TOTAL", totals)
        self.assertEqual((totals["pairs"], totals["aliases"]), (1056, 102))

    def assert_snapshot(self, root, before):
        self.assertTrue(before == snapshot(root), "Private evidence changed")
