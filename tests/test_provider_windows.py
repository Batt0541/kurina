"""Synthetic release observations with deliberately uninformative provider labels."""
from unittest import TestCase
from unittest.mock import patch

import test_scoped_order as scoped
from kurina.application.integrity import Selection
from kurina.engine import runtime as r


class WindowTests(TestCase):
    setUp = scoped.ScopeTests.setUp
    files = scoped.ScopeTests.files
    provider = scoped.ScopeTests.provider
    infer = scoped.ScopeTests.infer
    accept = scoped.ScopeTests.accept
    plan_file = scoped.ScopeTests.plan_file
    summary = scoped.ScopeTests.summary

    def generic(self, counts=(100, 1, 1, 1, 1, 1, 13, 13, 51, 46)):
        db = self.provider(counts, special=True)
        db.season_names = {s: f"Season {s}" for s in range(1, len(counts)+1)}
        return db

    def test_native_shape(self):
        for canonical in (True, False):
            paths, db = self.files(canonical=canonical), self.generic()
            batch = self.infer(paths, db)
            self.assertEqual(len(batch.translation.coordinates), 97)
            self.assertEqual(batch.auto_count, 0)
            self.accept(batch)
            selection = Selection(paths)
            selection.inference = batch
            plans = [self.plan_file(p, batch, db) for p in paths]
            for plan in plans:
                selection.bind(plan)
            self.assertEqual([plans[n-1].coordinate.canonical for n in (1, 51, 52, 97)],
                             [(9, 1), (9, 51), (10, 1), (10, 46)])
            outcome = self.summary(plans, selection=selection)
            self.assertEqual((outcome.planned, outcome.verified, outcome.complete), (97, 97, True))
            self.assertIn("PROVIDER WINDOW SEARCH", str(outcome.details))
            self.assertIn("Numbering translation: PASS", str(outcome.lines))
            again = self.infer(paths[::-1], db)
            with patch("builtins.input") as ask:
                r.confirm_episode_mapping(again, previous=batch)
                ask.assert_not_called()
            self.assertTrue(again.translation.confirmed)

    def test_tied_windows(self):
        paths = self.files()
        batch = self.infer(paths, self.generic((100, 51, 46, 120, 51, 46)))
        self.assertFalse(batch.translation.coordinates)
        self.assertEqual(batch.auto_count, 0)
        for label in ("S02–S03", "S05–S06"):
            self.assertIn(label, str(batch.translation.diagnostics()))

    def test_canonical_folders_break_tie(self):
        paths = self.files(canonical=True)
        db = self.generic((100, 51, 46, 120, 1, 1, 13, 13, 51, 46))
        self.assertEqual(self.infer(paths, db).translation.coordinates[paths[0]].canonical, (9, 1))

    def test_different_boundaries(self):
        paths = self.files()
        db = self.generic((100, 40, 57))
        self.assertEqual(self.infer(paths, db).translation.coordinates[paths[50]].canonical, (3, 11))

    def test_different_group_counts(self):
        for sizes, counts, last in [((40, 40), (100, 1, 1, 20, 30, 30), (6, 30)),
                                    ((15, 15, 20), (100, 1, 1, 1, 1, 1, 50), (7, 50))]:
            self.collection = self.root / "Example - Horizon"
            paths = []
            for group, size in enumerate(sizes, 1):
                for _ in range(size):
                    paths.append(self.collection / f"Horizon.S{group:02}.WEB" / f"{len(paths)+1}.mkv")
            batch = self.infer(paths, self.generic(counts))
            self.assertEqual(batch.translation.coordinates[paths[-1]].canonical, last)

    def test_reset(self):
        paths = self.files("The Lost Canvas")
        decision = self.infer(paths, self.generic()).translation
        self.assertEqual(decision.scope.mode, "season-relative")
        self.assertEqual(decision.coordinates[paths[13]].canonical, (8, 1))

    def test_no_labels_gap(self):
        paths, db = self.files(), self.generic()
        db.season_names.clear()
        paths.pop(51)
        self.assertEqual(self.infer(paths, db).translation.coordinates[paths[51]].canonical, (10, 2))

    def test_partial_not_rebased(self):
        self.assertFalse(self.infer(self.files()[51:60], self.generic()).translation.coordinates)

    def test_title_contradiction(self):
        paths = self.files()
        paths[0] = paths[0].with_name("01 - Story 1.mkv")
        self.assertFalse(self.infer(paths, self.generic()).translation.coordinates)

    def test_no_automatic_series_start(self):
        paths = self.files()
        self.assertFalse(self.infer(paths, self.generic((51, 46, 100))).translation.coordinates)

    def test_partial_label(self):
        paths, db = self.files(), self.generic((100, 51, 46, 120, 51, 46))
        db.season_names[5] = "Omega"
        batch = self.infer(paths, db)
        self.assertEqual(batch.translation.coordinates[paths[51]].canonical, (6, 1))

    def test_anchored_subset(self):
        paths, db = self.files()[51:60], self.generic()
        db.season_names.update({9: "Omega A", 10: "Omega B"})
        batch = self.infer(paths, db)
        self.assertEqual(batch.translation.coordinates[paths[-1]].canonical, (10, 9))

    def test_title_breaks_tie(self):
        paths = self.files()
        paths[0] = paths[0].with_name("01 - Story 101.mkv")
        db = self.generic((100, 51, 46, 120, 51, 46))
        self.assertEqual(self.infer(paths, db).translation.coordinates[paths[0]].canonical, (2, 1))

    def test_invalid_identity(self):
        paths, db = self.files(), self.generic()
        db.episode_ids.pop((9, 2))
        self.assertFalse(self.infer(paths, db).translation.coordinates)

    def test_declined(self):
        paths, db = self.files(), self.generic()
        batch = self.infer(paths, db)
        self.accept(batch, "n")
        self.assertFalse(batch.translation.confirmed)
        self.assertEqual(batch.auto_count, 0)
        self.assertTrue(self.plan_file(paths[0], batch, db).numbering_issue)

    def test_flat_distinct_collection_is_not_series_start(self):
        files = self.files()
        batch = self.infer([self.collection / path.name for path in files], self.generic())
        self.assertEqual(batch.auto_count, 0)

    def test_count_only_without_scope_cue(self):
        paths = self.files(canonical=True)
        self.collection = self.root / "Example"
        paths = [self.collection / p.parent.name / p.name for p in paths]
        batch = self.infer(paths, self.generic())
        self.assertFalse(batch.translation.coordinates)
