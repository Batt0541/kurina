"""Private in-memory gate evaluation. Only prior validators invoke FFmpeg."""
from collections import Counter
from dataclasses import replace
from itertools import groupby
import os
from pathlib import Path
import unittest

from kurina.source_fusion import controlled_render, render_validation
from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.font_assets import inventory
from kurina.source_fusion.publication import (
    Evidence, Scope, Verdict, capture_receipt, evaluate_publication_readiness,
)
from kurina.source_fusion.semantics import analyse

if __package__:
    from .acceptance_controlled_render import ROOT, FOCUS, corpus_paths, snapshot
    from .container_evidence import evidence, association
else:
    from acceptance_controlled_render import ROOT, FOCUS, corpus_paths, snapshot
    from container_evidence import evidence, association


class PublicationAcceptance(unittest.TestCase):
    def test_corpus(self):
        base = Path(os.environ.get("KURINA_FONT_ROOT", ROOT.parent / "Font_Authority"))
        counts = Counter()
        pairs = aliases = 0
        self.addCleanup(lambda before=snapshot(ROOT): self.assertTrue(before == snapshot(ROOT)))
        for folder, group in groupby(corpus_paths(ROOT), key=lambda path: path.parent):
            paths = tuple(group)
            bundle = base / folder.name.replace(" ", "_")
            self.addCleanup(lambda b=bundle, before=snapshot(bundle): self.assertTrue(before == snapshot(b)))
            root = bundle / "attachments"
            assets = inventory(root)
            self.assertEqual(len(assets), 166)
            revision = ROOT / "Bleach 01/French Full.ass"
            proofs = evidence(bundle, assets, [p for p in paths if p != revision])
            tracks = tuple(parse_ass(p.read_text(encoding="utf-8-sig"), source=p.stem,
                                     language=p.stem.split()[0]) for p in paths)
            for path, analysis in zip(paths, analyse(*tracks).tracks):
                data = path.read_bytes()
                doc = parse_document(data)
                if path == revision:
                    other = parse_document((bundle / "extracted-subtitles" / path.name).read_bytes())
                    with self.assertRaises(ValueError):
                        association(doc, other)
                    pins = tuple(replace(p, documents=(), track="", extraction="", notes="Pack only")
                                 for p in next(iter(proofs.values())))
                else:
                    pins = proofs[path.name]
                focus = FOCUS.get((folder.name, path.stem), ())
                scope = Scope(folder.name, pins[0].container, pins[0].track or None,
                              pins[0].extraction or None, doc.digest, focus)
                plan = plan_document(doc, analysis)
                candidate = transform(doc, plan)
                host = render_validation.validate(data, candidate, plan, focus=focus)
                result = controlled_render.validate(data, candidate, plan, root, pins, focus=focus)
                bundle_data = Evidence(scope, analysis, tuple(t for t in tracks if t != analysis.track),
                                       plan, candidate, host, assets, result)
                receipt = capture_receipt(bundle_data)
                decision = evaluate_publication_readiness(path.read_bytes(), candidate.candidate,
                                                          scope, bundle_data, receipt)
                print("GATE", folder.name, path.stem, decision.source_digest[:10],
                      decision.candidate_digest[:10], len(plan.aliases), len(host.samples),
                      len(host.mismatches), result.verdict.value, decision.authority,
                      decision.verdict.value, decision.checks[-1].detail, flush=True)
                counts[decision.verdict] += 1
                if path == revision:
                    self.assertFalse(result.associated)
                    self.assertEqual(decision.verdict, Verdict.REVIEW)
                self.assertEqual(decision.verdict, Verdict.REVIEW, decision.checks)
                self.assertIn("freshness", {check.code for check in decision.checks})
                self.assertEqual(len(host.samples), 96)
                self.assertEqual(len(result.comparison.samples), 96)
                self.assertTrue(result.equal_traces)
                pairs += len(host.samples)
                aliases += len(host.covered_aliases)
        print("TOTAL", counts)
        self.assertEqual(counts, {Verdict.REVIEW: 11})
        self.assertEqual((pairs, aliases), (1056, 102))
