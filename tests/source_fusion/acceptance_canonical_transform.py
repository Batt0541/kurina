"""Opt-in structural candidate checks. No ASS files or reports are created."""
from collections import Counter
import hashlib
from itertools import groupby
import unittest

from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_models import State
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.semantics import Role, analyse

if __package__:
    from .acceptance_ass_document import ROOT, corpus_paths
else:
    from acceptance_ass_document import ROOT, corpus_paths


class CandidateAcceptance(unittest.TestCase):
    def test_historical_corpus(self):
        paths = corpus_paths(ROOT)
        self.assertEqual(len(paths), 11)
        before = {p: hashlib.sha256(p.read_bytes()).digest() for p in paths}
        inventory = set(ROOT.rglob("*"))
        totals = Counter()
        for folder, group in groupby(paths, key=lambda p: p.parent):
            files = list(group)
            episode = analyse(*(parse_ass(p.read_text(encoding="utf-8-sig"), source=p.stem,
                                          language=p.stem.split()[0]) for p in files))
            for path, analysis in zip(files, episode.tracks):
                doc = parse_document(path.read_bytes())
                plan = plan_document(doc, analysis)
                result = transform(doc, plan)
                parsed = parse_document(result.candidate)
                replay = transform(parsed, plan, original=doc)
                self.assertTrue(replay.replayed and replay.candidate == result.candidate)
                self.assertEqual(result.aliases_inserted, len(plan.aliases))
                self.assertEqual(result.references_changed, plan.counts[State.ELIGIBLE])
                totals.update(plan.counts)
                records = [r for r in parsed.records if r.identity.kind in ("dialogue", "comment")]
                self.assertEqual(len(records), len(plan.events))
                styles = {r.identity.style_name: r for r in parsed.records if r.identity.kind == "style"}
                self.assertEqual(len(styles), len(plan.styles) + len(plan.aliases))
                for style in plan.styles:
                    self.assertTrue(styles[style.identity.style_name].raw == doc.records[style.identity.line-1].raw)
                for e, record in zip(plan.events, records):
                    source = doc.records[e.identity.line-1]
                    if e.state == State.ELIGIBLE:
                        self.assertEqual(record.field("Style").strip(), e.mapping.alias)
                        self.assertTrue(source.field("Text") == record.field("Text"))
                    else:
                        self.assertTrue(record.raw == source.raw)
                events = {e.identity.line: e for e in plan.events}
                if folder.name == "Bleach 01":
                    blocked = {"English Full": {537, 538}, "English Forced": {243, 244},
                               "French Full": {3983}}
                    self.assertEqual({n for n, e in events.items() if e.state == State.BLOCKED},
                                     blocked[path.stem])
                    self.assertTrue({r for r in Role if r.value.startswith(("KRN.OP.", "KRN.ED."))}
                                    <= {a.role for a in plan.aliases})
                    if path.stem == "English Full":
                        for n in (*range(102, 162), *range(232, 236)):
                            self.assertEqual(events[n].mapping.role, Role.EXTRA)
                        self.assertNotEqual(events[102].planned_name, events[232].planned_name)
                    if path.stem == "French Full":
                        for start in (3887, 3890, 3894):
                            for n in range(start, start+3):
                                self.assertEqual(events[n].mapping.role, Role.EXTRA)
                if folder.name == "Bleach 12" and path.stem == "English Full":
                    self.check_pair(events[170], events[373], "Default top", Role.SECONDARY, Role.EXTRA)
                if folder.name == "Bleach 13" and path.stem == "English Full":
                    self.check_pair(events[360], events[361], "Default", Role.PRIMARY, Role.SPECIAL)
                    self.assertEqual(events[348].mapping.role, Role.PRIMARY)
                    self.assertEqual(sum(bool(e.mapping and e.mapping.role == Role.SPECIAL and
                                              e.evidence.transferred) for e in plan.events), 13)
                    jitter = next(m for m in analysis.moments if m.role == Role.EXTRA and len(m.events) == 7)
                    self.assertEqual(len({events[e.line].identity for e in jitter.events
                                          if events[e.line].mapping.role == Role.EXTRA}), 7)
                print(folder.name, path.stem, len(result.candidate), result.aliases_inserted,
                      *(plan.counts[state] for state in State))
        self.assertEqual(totals, Counter({State.ELIGIBLE: 44737, State.REVIEW_REQUIRED: 1974,
                                          State.BLOCKED: 5, State.UNCHANGED: 873}))
        self.assertTrue(inventory == set(ROOT.rglob("*")))
        self.assertTrue(all(hashlib.sha256(p.read_bytes()).digest() == before[p] for p in paths))

    def check_pair(self, left, right, name, first, second):
        self.assertEqual(left.original_name, name)
        self.assertEqual(left.source, right.source)
        self.assertEqual((left.mapping.role, right.mapping.role), (first, second))
        self.assertNotEqual(left.planned_name, right.planned_name)
