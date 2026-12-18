"""Private in-memory gate evaluation. Only prior validators invoke FFmpeg."""
from collections import Counter
from dataclasses import replace
from itertools import groupby
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory

from kurina.source_fusion.publish import Status, publish_candidate

from kurina.source_fusion import controlled_render, render_validation
from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.fallback import Repeat
from kurina.source_fusion.font_assets import inventory
from kurina.source_fusion.font_authority import State
from kurina.source_fusion.publication import (
    Evidence, InventoryProof, Scope, Verdict, capture_receipt, evaluate_publication_readiness,
)
from kurina.source_fusion.semantics import analyse

if __package__:
    from .acceptance_controlled_render import ROOT, FOCUS, corpus_paths, snapshot
    from .container_evidence import evidence, association, _checksums
else:
    from acceptance_controlled_render import ROOT, FOCUS, corpus_paths, snapshot
    from container_evidence import evidence, association, _checksums


class PublicationAcceptance(unittest.TestCase):
    def test_corpus(self):
        base = Path(os.environ.get("KURINA_FONT_ROOT", ROOT.parent / "Font_Authority"))
        counts = Counter()
        repeated = Counter()
        qualified = Counter()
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
            # evidence() verified the complete identification against the
            # extraction, checksums and associated tracks. Retain the listing
            # independently of which fonts the renderer actually selected.
            info = (bundle / "mkvmerge-identification.json").read_bytes()
            checksums = bundle / "attachments.sha256"
            hashes = dict(_checksums(checksums))
            entries = tuple((str(a["id"]), str(a["properties"]["uid"]), a["file_name"],
                             a["size"], hashes[f"{a['id']:03d}_{a['file_name']}"])
                            for a in json.loads(info)["attachments"])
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
                groups = decision.rendering_inputs
                reviews = [c.code for c in decision.checks if c.state is Verdict.REVIEW]
                print("R1", folder.name, path.stem, decision.authority, result.verdict.value,
                      [(g.request.authored, [(d[:12], i) for d, i in g.faces], g.equivalent)
                       for g in groups], reviews, decision.verdict.value, flush=True)
                counts[decision.verdict] += 1
                target = folder.name in ("Bleach 12", "Bleach 13") and path.stem.startswith("English")
                if target:
                    self.assertIs(decision.authority, State.AMBIGUOUS)
                    self.assertIs(result.verdict, controlled_render.Verdict.CONTROLLED_EQUIVALENT)
                    self.assertEqual(len(groups), 1)
                    self.assertEqual(reviews, [])
                if path == revision:
                    self.assertFalse(result.associated)
                    self.assertIn("unverified_track_provenance", reviews)
                    self.assertFalse(groups)
                if folder.name == "Bleach 01" and path.stem.startswith("English"):
                    self.assertIn("missing_glyph", reviews)
                    self.assertIn("ambiguous_authority", reviews)
                    self.assertTrue(any(g.request.authored == "Candara" and not g.equivalent
                                        for g in groups))
                if result.verdict is controlled_render.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK:
                    self.assertIn("controlled_fallback", reviews)
                if path.stem == "French Forced":
                    self.assertIn("unknown_font_authority", reviews)
                if path != revision and path.stem != "French Forced":
                    group, = (g for g in groups if g.request.authored == "olivier")
                    self.assertTrue(group.equivalent, group.detail)
                    self.assertEqual(len({p.uid for p in group.attachments}), 2)
                    left, right = (root / p.path for p in group.attachments)
                    self.assertTrue(left.read_bytes() == right.read_bytes())
                    self.assertEqual(group.faces, ((group.attachments[0].recovered_digest, 0),))
                self.assertEqual(decision.verdict, Verdict.READY if target else Verdict.REVIEW,
                                 decision.checks)
                self.assertIn("freshness", {check.code for check in decision.checks})
                self.assertEqual(len(host.samples), 96)
                self.assertEqual(len(result.comparison.samples), 96)
                self.assertTrue(result.equal_traces)
                # Each call creates a new isolated font directory and fresh FFmpeg processes.
                second = controlled_render.validate(data, candidate, plan, root, pins, focus=focus)
                self.assertTrue(second == result, "Isolated F3 repeat differed")
                rerun = replace(bundle_data, repeat=Repeat("first", "second", second))
                fresh = capture_receipt(rerun)
                r2 = evaluate_publication_readiness(path.read_bytes(), candidate.candidate,
                                                    scope, rerun, fresh)
                repeated[r2.verdict] += 1
                reasons = {c.code for c in r2.checks if c.state is Verdict.REVIEW}
                print("R2", folder.name, path.stem, r2.authority, decision.verdict.value,
                      r2.verdict.value, sorted(reasons),
                      [(x.original.family, x.original.weight, x.original.slant,
                        x.original.digest[:12], x.original.index, x.deterministic, x.equivalent,
                        x.reason) for x in r2.fallbacks], flush=True)
                self.assertIs(r2.authority, decision.authority)
                self.assertEqual(r2.rendering_inputs, groups)
                self.assertIn("freshness", {check.code for check in r2.checks})
                if path.stem.startswith("French") and path != revision:
                    family = "Helvetica" if path.stem == "French Forced" else "Haettenschweiler"
                    self.assertEqual({x.original.family for x in r2.fallbacks}, {family})
                    self.assertTrue(all(x.equivalent and x.deterministic and x.original == x.candidate
                                        and x.original.reported_name == "XPZiba" for x in r2.fallbacks))
                    self.assertEqual(reasons, {"unknown_font_authority"} if family == "Helvetica" else set())
                else:
                    self.assertEqual(reasons, set(reviews))
                promoted = path.stem == "French Full" and path != revision
                self.assertIs(r2.verdict, Verdict.READY if promoted else decision.verdict)
                proof = InventoryProof(scope, sha256(info).hexdigest(),
                                       sha256(checksums.read_bytes()).hexdigest(), entries)
                complete = replace(rerun, inventory=proof)
                current_receipt = capture_receipt(complete)
                r3 = evaluate_publication_readiness(data, candidate.candidate, scope, complete,
                                                    current_receipt)
                qualified[r3.verdict] += 1
                print("R3", folder.name, path.stem, r3.authority, r3.verdict.value,
                      [c.code for c in r3.checks if c.state is not Verdict.READY], flush=True)
                self.assertIs(r3.authority, r2.authority)
                self.assertEqual(r3.fallbacks, r2.fallbacks)
                self.assertEqual(r3.rendering_inputs, r2.rendering_inputs)
                forced = path.stem == "French Forced"
                self.assertEqual("unknown_authority_confirmed_absence" in
                                 {c.code for c in r3.checks}, forced)
                self.assertIs(r3.verdict, Verdict.READY if forced else r2.verdict)
                if forced:
                    self.assertIs(r3.authority, State.UNKNOWN)
                    self.assertEqual({(x.original.weight, x.original.slant) for x in r3.fallbacks},
                                     {(700, 0), (700, 100)})
                if folder.name == "Bleach 01" and path.stem.startswith("English"):
                    self.assertIs(r3.verdict, Verdict.REVIEW)
                    self.assertIs(r3.authority, State.AMBIGUOUS)
                    self.assertTrue({"ambiguous_authority", "controlled_fallback",
                                     "missing_glyph", "glyph_fallback"} <= reasons)
                    self.assertEqual({(g.request.weight, g.request.italic) for g in groups
                                      if g.request.authored == "Candara" and not g.equivalent},
                                     {(400, False), (400, True)})
                    self.assertTrue(all(x.deterministic and not x.equivalent for x in r3.fallbacks))
                    selections = {(s.family, s.weight, s.slant, s.reported_name, s.index)
                                  for batch in result.original for c in batch.choices
                                  for s in (c.selected,) if s.family in ("Candara", "Tin Doghouse")}
                    times = [p.ms for p in result.comparison.points if 239260 <= p.ms < 241920]
                    issues = {msg for b in result.original for _, msg in b.diagnostics}
                    print("R4", path.stem, sorted(selections), times, sorted(issues), flush=True)
                with TemporaryDirectory() as work:
                    target = Path(work).resolve() / "published.ass"
                    execution = publish_candidate(path, candidate.candidate, r3, target,
                                                  evidence=complete, receipt=current_receipt)
                    print("3F", folder.name, path.stem, execution.status.value, execution.reason,
                          flush=True)
                    if r3.verdict is Verdict.READY:
                        self.assertIs(execution.status, Status.PUBLISHED, execution.reason)
                        self.assertTrue(execution.verified)
                        self.assertFalse(target.samefile(path))
                        self.assertTrue(target.read_bytes() == candidate.candidate)
                        self.assertEqual(execution.output_digest, candidate.candidate_digest)
                        self.assertEqual(list(target.parent.iterdir()), [target])
                    else:
                        self.assertIs(execution.status, Status.REFUSED)
                        self.assertEqual(execution.reason, "not_ready")
                        self.assertFalse(list(target.parent.iterdir()))
                    self.assertTrue(path.read_bytes() == data)
                self.assertFalse(target.parent.exists())
                pairs += len(host.samples)
                aliases += len(host.covered_aliases)
        print("TOTAL", counts, repeated, qualified)
        self.assertEqual(qualified, {Verdict.REVIEW: 3, Verdict.READY: 8})
        self.assertEqual(repeated, {Verdict.REVIEW: 5, Verdict.READY: 6})
        self.assertEqual(counts, {Verdict.REVIEW: 7, Verdict.READY: 4})
        self.assertEqual((pairs, aliases), (1056, 102))
