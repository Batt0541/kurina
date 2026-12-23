"""Scoped numeric releases against a catalogue with a plausible wrong prefix."""
from unittest import TestCase
from unittest.mock import patch

import test_episode_order as orders
from kurina.application.episode_identity import season_context_for_path
from kurina.application.integrity import Selection
from kurina.engine import runtime as r


class ScopeTests(TestCase):
    setUp = orders.OrderTests.setUp
    provider = orders.OrderTests.provider
    accept = orders.OrderTests.accept
    plan_file = orders.OrderTests.plan_file
    summary = orders.OrderTests.summary

    def catalogue(self):
        db = self.provider((100, 1, 1, 1, 1, 1, 13, 13, 51, 46), special=True)
        db.season_names = {1: "Original", 7: "The Lost Canvas I", 8: "The Lost Canvas II",
                           9: "Omega - Part One", 10: "Omega - Part Two"}
        return db

    def files(self, name="Omega", canonical=False):
        reset = name == "The Lost Canvas"
        start = (7 if reset else 9) if canonical else 1
        groups = [range(1, 14)]*2 if reset else [range(1, 52), range(52, 98)]
        self.collection = self.root / ("Example - " + name)
        paths = []
        for s, group in enumerate(groups, start):
            folder = f"Season {s:02}" if canonical else f"Example.{name}.S{s:02}.MULTI.1080p-WEB"
            paths.extend(self.collection / folder / f"{n:02}.mkv" for n in group)
        return paths

    def infer(self, paths, db):
        return r.build_episode_identity_inference(self.root, self.collection, paths, self.profile, db)

    def test_embedded(self):
        for label in ("Some.Show.S02.MULTI.1080p-BLAH", "Series - S02 - BluRay"):
            self.assertEqual(season_context_for_path(self.root / label / "01.mkv", self.root), 2)

    def test_continuous(self):
        for canonical in (True, False):
            paths, db = self.files(canonical=canonical), self.catalogue()
            batch = self.infer(paths[::-1], db)
            self.assertEqual(batch.auto_count, 0)
            self.accept(batch)
            selection = Selection(paths)
            selection.inference = batch
            plans = [self.plan_file(p, batch, db) for p in paths]
            for plan in plans:
                selection.bind(plan)
            self.assertEqual([p.coordinate.canonical for p in plans],
                             [(9, n) for n in range(1, 52)] + [(10, n) for n in range(1, 47)])
            result = self.summary(plans, selection=selection)
            self.assertEqual((result.planned, result.verified, result.complete), (97, 97, True))
            self.assertIn("scoped absolute", str(result.details))
            self.assertIn("Omega", str(result.details))

    def test_no_whole_series_fallback(self):
        files, db = self.files(), self.catalogue()
        db.season_names.clear()
        self.assertEqual(self.infer(files, db).auto_count, 0)

    def test_reset(self):
        paths, db = self.files("The Lost Canvas"), self.catalogue()
        batch = self.infer(paths, db)
        self.accept(batch)
        self.assertIn("season-relative", str(batch.translation.diagnostics()))
        self.assertEqual([batch.translation.coordinates[p].canonical for p in paths],
                         [(s, n) for s in (7, 8) for n in range(1, 14)])

    def test_canonical_reset(self):
        paths = self.files("The Lost Canvas", True)
        batch = self.infer(paths, self.catalogue())
        self.assertIsNone(batch.translation)
        self.assertEqual(batch.auto_count, 26)

    def test_partial(self):
        paths, db = self.files()[51:70], self.catalogue()
        batch = self.infer(paths, db)
        self.accept(batch)
        self.assertEqual(batch.translation.coordinates[paths[-1]].canonical, (10, 19))
        db.season_names.clear()
        self.assertEqual(self.infer(paths, db).auto_count, 0)

    def test_gap(self):
        paths = self.files()
        paths.pop(51)
        batch = self.infer(paths, self.catalogue())
        self.accept(batch)
        self.assertEqual(batch.translation.coordinates[paths[51]].canonical, (10, 2))

    def test_duplicate(self):
        paths = self.files()
        paths.append(paths[-1].with_name("096.mkv"))
        self.assertEqual(self.infer(paths, self.catalogue()).auto_count, 0)

    def test_special(self):
        paths = self.files()
        special = self.collection / "Season 00" / "01.mkv"
        batch = self.infer(paths+[special], self.catalogue())
        self.assertEqual(len(batch.translation.coordinates), 97)
        self.assertNotIn(special, batch.translation.sources)

    def test_reuse(self):
        paths, db = self.files(), self.catalogue()
        prior = self.infer(paths, db)
        self.accept(prior)
        current = self.infer(paths, db)
        with patch("builtins.input") as ask:
            r.confirm_episode_mapping(current, previous=prior)
            ask.assert_not_called()
        self.assertTrue(current.translation.confirmed)

    def test_numeric_continuity_alone(self):
        self.collection = self.root / "Download"
        paths = [self.collection / f"Season {s}" / f"{n:02}.mkv"
                 for s, start in ((1, 1), (2, 51)) for n in range(start, start+50)]
        batch = self.infer(paths, self.provider((100, 100, 50, 50)))
        self.assertEqual(batch.auto_count, 0)
        self.assertFalse(batch.translation.coordinates)

    def test_two_valid_offsets(self):
        paths = self.files()[51:70]
        db = self.provider((100, 51, 100))
        db.season_names = {2: "Omega A", 3: "Omega B"}
        self.assertFalse(self.infer(paths, db).translation.coordinates)

    def test_title_contradiction(self):
        paths = self.files()
        paths[51] = paths[51].with_name("52 - Story 1.mkv")
        batch = self.infer(paths, self.catalogue())
        self.assertFalse(batch.translation.coordinates)

    def test_localised_titles_and_provenance(self):
        paths = [p.with_name(p.stem + " - Titre en français.mkv") for p in self.files()]
        batch = self.infer(paths, self.catalogue())
        self.accept(batch)
        mapping = batch.mapping_for(paths[51])
        self.assertEqual(mapping.identity.episode, 1)
        self.assertIn("S02E52", str(mapping.resolution.evidence))
        self.assertEqual(mapping.interpretation.value, "scoped-absolute")

    def test_scope_must_not_silently_disappear(self):
        paths = [self.collection / p.name for p in self.files()]
        batch = self.infer(paths, self.catalogue())
        self.assertEqual(batch.auto_count, 0)

    def test_changed_scope_requires_new_confirmation(self):
        paths, db = self.files(), self.catalogue()
        prior = self.infer(paths, db)
        self.accept(prior)
        db.season_names[9] = "Omega - revised"
        current = self.infer(paths, db)
        with patch("builtins.input", return_value="n") as ask:
            r.confirm_episode_mapping(current, previous=prior)
            ask.assert_called_once()
        self.assertFalse(current.translation.confirmed)

    def test_explicit_special_does_not_disable_scope(self):
        paths = self.files()
        batch = self.infer(paths + [self.collection / "Example S00E01.mkv"], self.catalogue())
        self.assertEqual(len(batch.translation.coordinates), 97)

    def test_unknown_provider_id(self):
        db = self.catalogue()
        db.episode_ids.pop((10, 2))
        self.assertFalse(self.infer(self.files(), db).translation.coordinates)

    def test_provider_boundaries_are_dynamic(self):
        paths = self.files()
        db = self.provider((100, 1, 51, 46))
        db.season_names = {3: "Omega A", 4: "Omega B"}
        batch = self.infer(paths, db)
        self.assertEqual(batch.translation.coordinates[paths[51]].canonical, (4, 1))

    def test_conflicting_subseries(self):
        paths = self.files()
        paths[-1] = self.collection / "The Lost Canvas S02" / "97.mkv"
        self.assertFalse(self.infer(paths, self.catalogue()).translation.coordinates)
