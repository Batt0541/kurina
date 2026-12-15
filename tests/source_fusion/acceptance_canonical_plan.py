"""Opt-in historical Phase 3B checks, independent of additional local fixtures."""
from collections import Counter
import hashlib
from itertools import groupby
import unittest

from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_models import State
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.semantics import Role, analyse
if __package__:
    from .acceptance_ass_document import ROOT, corpus_paths
else:  # unittest discovery with tests/source_fusion as its root
    from acceptance_ass_document import ROOT, corpus_paths


class PlannerAcceptance(unittest.TestCase):
    def test_historical_tracks(self):
        paths = corpus_paths(ROOT)
        self.assertEqual(len(paths), 11)
        before = {p: hashlib.sha256(p.read_bytes()).digest() for p in paths}
        counts, diagnostics = Counter(), Counter()
        variants, roles = set(), set()
        aliases = 0
        for folder, group in groupby(paths, key=lambda p: p.parent):
            files = list(group)
            episode = analyse(*(parse_ass(p.read_text(encoding="utf-8-sig"), source=p.stem,
                                          language=p.stem.split()[0]) for p in files))
            for path, analysis in zip(files, episode.tracks):
                doc = parse_document(path.read_bytes())
                plan = plan_document(doc, analysis)
                self.assertTrue(plan == plan_document(doc, analysis))
                self.assertEqual(len(plan.events), sum(r.identity.kind in ("dialogue", "comment")
                                                       for r in doc.records))
                counts.update(plan.counts)
                diagnostics.update(i.code for i in plan.diagnostics)
                aliases += len(plan.aliases)
                variants.update(a.source.variant.digest for a in plan.aliases)
                roles.update(a.role for a in plan.aliases)
                events = {e.identity.line: e for e in plan.events}
                self.assertEqual({e.identity.line for e in plan.events if e.state == State.BLOCKED},
                                 {i.line for i in doc.diagnostics if i.code == "empty_clip"})
                for e in plan.events:
                    if e.state != State.ELIGIBLE:
                        self.assertIsNone(e.mapping)
                        self.assertEqual(e.planned_name, e.original_name)
                if folder.name == "Bleach 01" and path.stem == "English Full":
                    self.assertEqual(sum(bool(e.mapping and e.mapping.role == Role.SPECIAL and
                                              e.evidence.transferred) for e in plan.events), 2)
                    self.assertGreater(len({a.source.variant.digest for a in plan.aliases
                                            if a.role == Role.EXTRA}), 1)
                    for line in (*range(102, 162), *range(232, 236)):
                        self.assertEqual(events[line].mapping.role, Role.EXTRA)
                    self.assertTrue({r for r in Role if r.value.startswith(("KRN.OP.", "KRN.ED."))}
                                    <= {a.role for a in plan.aliases})
                if folder.name == "Bleach 01" and path.stem == "French Full":
                    for start in (3887, 3890, 3894):
                        for line in range(start, start + 3):
                            self.assertEqual(events[line].mapping.role, Role.EXTRA)
                if folder.name == "Bleach 12" and path.stem == "English Full":
                    self.check_pair(events[170], events[373], Role.SECONDARY, Role.EXTRA)
                if path.stem == "French Forced":
                    self.assertEqual(analysis.track_role, "DIALOGUE-ONLY")
                if folder.name == "Bleach 13" and path.stem == "English Full":
                    self.check_pair(events[360], events[361], Role.PRIMARY, Role.SPECIAL)
                    self.assertEqual(events[348].mapping.role, Role.PRIMARY)
                    self.assertEqual({line for line, e in events.items() if e.evidence and
                                      e.evidence.transferred and e.mapping and e.mapping.role == Role.SPECIAL},
                                     {332, 333, 334, 337, 338, 349, 351, 352, 361, 362, 363, 413, 414})
                    jitter = next(m for m in analysis.moments if m.role == Role.EXTRA and len(m.events) == 7)
                    self.assertEqual(len({events[e.line].identity for e in jitter.events
                                          if events[e.line].mapping.role == Role.EXTRA}), 7)
        self.assertTrue(all(hashlib.sha256(p.read_bytes()).digest() == before[p] for p in paths))
        print(counts, diagnostics, "aliases", aliases, "roles", len(roles), "mapped variants", len(variants))

    def check_pair(self, first, second, left, right):
        self.assertEqual(first.source, second.source)
        self.assertEqual((first.mapping.role, second.mapping.role), (left, right))
        self.assertNotEqual(first.planned_name, second.planned_name)
