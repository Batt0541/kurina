"""Synthetic release taxonomies and selected-order provider records."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import test_selection_integrity as fixtures
from kurina.application.integrity import Selection
from kurina.engine import runtime as r


def pairs(counts):
    return [(s, e) for s, count in enumerate(counts, 1) for e in range(1, count+1)]


def code(pair):
    return "S%02dE%02d" % pair


class OrderTests(TestCase):
    setUp = fixtures.Integrity.setUp
    summary = fixtures.Integrity.summary

    def release(self, counts=(15, 16, 10, 32, 25, 16)):
        return [self.root / f"Season {s}" / f"Example {code((s, e))}.mkv" for s, e in pairs(counts)]

    def provider(self, counts=(73, 26, 15), alternate=None, order="official", special=False):
        import json
        rows = [dict(id=1000+i, seasonNumber=s, number=e, name=f"Story {i}")
                for i, (s, e) in enumerate(pairs(counts), 1)]
        if special:
            rows.insert(1, dict(id=909, seasonNumber=0, number=1, name=None))
        orders = {"official": rows}
        if alternate:
            orders["dvd"] = [dict(row, id=eid) for row, eid in zip(rows, alternate)]
        self.cache = self.root / "order.json"
        self.cache.write_text(json.dumps({"orders": orders, "season_names": {"official": {"3": "Final arc"}}}))
        return r.title_db_from_tvdb_cache(self.cache, order)

    def infer(self, paths, db):
        return r.build_episode_identity_inference(self.root, self.root, paths, self.profile, db)

    def accept(self, batch, answer="y"):
        with patch("builtins.input", return_value=answer) as prompt:
            r.confirm_episode_mapping(batch)
            r.confirm_episode_mapping(batch)
            prompt.assert_called_once()

    def plan_file(self, path, batch, db):
        return r.build_plan(path, {"tracks": [fixtures.stream(0, "video"), fixtures.stream(1)]},
                            self.profile, db, self.root / "managed", episode_inference=batch)

    def test_six_seasons_through_verification(self):
        paths, db = self.release(), self.provider()
        batch = self.infer(paths[::-1], db)
        self.assertEqual(batch.auto_count, 0)
        self.accept(batch)
        self.assertIn("EPISODE ORDER TRANSLATION", self.output.getvalue())
        self.assertIn("114/114", self.output.getvalue())
        self.assertLess(len(self.output.getvalue().splitlines()), 30)
        selection = Selection(paths)
        selection.inference = batch
        plans = [self.plan_file(p, batch, db) for p in paths]
        for plan in plans:
            selection.bind(plan)
        with patch("builtins.input", side_effect=AssertionError("repeat question")):
            plans = r.rebuild_plans_for_baseline_choice_review(plans, self.profile, db, self.root / "managed", batch)
        for pos, (plan, pair) in enumerate(zip(plans, pairs((73, 26, 15))), 1):
            self.assertEqual((plan.identity.season, plan.identity.episode), pair)
            self.assertEqual(plan.coordinate.position, pos)
            self.assertEqual(plan.coordinate.provider_id, 1000+pos)
            self.assertIn(code(pair).lower(), plan.output.name)
            self.assertFalse(plan.reviews)
        self.assertEqual(plans[99].coordinate.source, (6, 2))
        self.assertEqual(plans[99].coordinate.season_title, "Final arc")
        result = self.summary(plans, selection=selection)
        self.assertEqual((result.planned, result.verified, result.complete), (114, 114, True))
        self.assertIn("Numbering translation: PASS", str(result.lines))
        self.assertIn("S06E02 → sequence 100 → S03E01", str(result.details))

    def test_cross_boundary_and_different_provider_split(self):
        paths, db = self.release(), self.provider((60, 39, 15, 20))
        batch = self.infer(paths, db)
        self.accept(batch)
        self.assertEqual([batch.mapping_for(p).identity.season for p in paths[98:100]], [2, 3])
        self.assertEqual(batch.mapping_for(paths[72]).identity.season, 2)

    def test_literal_no_prompt(self):
        paths, db = self.release((3, 5)), self.provider((3, 5))
        batch = self.infer(paths, db)
        with patch("builtins.input") as ask:
            r.confirm_episode_mapping(batch)
            ask.assert_not_called()
        self.assertEqual(batch.auto_count, 8)

    def test_explicit_partial_literal(self):
        path = self.root / "Example S02E01.mkv"
        db = self.provider()
        batch = self.infer([path], db)
        self.assertEqual(self.plan_file(path, batch, db).identity.season, 2)

    def test_no_consent(self):
        paths, db = self.release(), self.provider()
        batch = self.infer(paths, db)
        self.accept(batch, "n")
        plans = [self.plan_file(p, batch, db) for p in paths]
        self.assertTrue(all(p.reviews and not p.output for p in plans))
        result = self.summary(plans, results={})
        self.assertFalse(result.complete)
        self.assertIn("Numbering translation: unresolved", str(result.lines))

    def test_gap_cannot_slide_later_episodes(self):
        paths, db = self.release(), self.provider()
        paths.pop(7)
        batch = self.infer(paths, db)
        self.assertEqual(batch.auto_count, 0)
        self.assertTrue(self.plan_file(paths[-1], batch, db).reviews)

    def test_missing_last_file_not_a_complete_prefix(self):
        self.assertEqual(self.infer(self.release()[:-1], self.provider()).auto_count, 0)

    def test_duplicate(self):
        paths = self.release()
        paths[8] = self.root / "Copy S01E08.mkv"
        self.assertEqual(self.infer(paths, self.provider()).auto_count, 0)

    def test_gapped_seasons(self):
        paths = [p for p in self.release() if "Season 2" not in p.parts]
        self.assertEqual(self.infer(paths, self.provider()).auto_count, 0)

    def test_unanchored_partial(self):
        paths = self.release()[50:61]
        self.assertEqual(self.infer(paths, self.provider()).auto_count, 0)

    def test_partial_unique_title_anchors(self):
        paths = [p.with_stem(p.stem + f" - Story {i}") for i, p in enumerate(self.release()[50:61], 51)]
        db = self.provider()
        batch = self.infer(paths, db)
        self.accept(batch)
        self.assertEqual(self.plan_file(paths[0], batch, db).coordinate.position, 51)

    def test_special_not_flattened(self):
        paths = self.release()
        special = self.root / "Example S00E01.mkv"
        db = self.provider(special=True)
        batch = self.infer([special, *paths], db)
        self.accept(batch)
        self.assertEqual(self.plan_file(paths[-1], batch, db).coordinate.position, 114)
        self.assertEqual(batch.mapping_for(special).identity.season, 0)

    def test_conflicting_order(self):
        db = self.provider(alternate=range(1114, 1000, -1))
        self.assertEqual(self.infer(self.release(), db).auto_count, 0)

    def test_count_only_wrong_series(self):
        paths = [p.with_name(p.name.replace("Example", "Another Series")) for p in self.release()]
        batch = self.infer(paths, self.provider())
        with patch("builtins.input") as ask:
            r.confirm_episode_mapping(batch)
            ask.assert_not_called()
        self.assertEqual(batch.auto_count, 0)

    def test_provider_identity_collision(self):
        db = self.provider()
        db.episode_ids[1, 2] = db.episode_ids[1, 1]
        self.assertEqual(self.infer(self.release(), db).auto_count, 0)

    def test_changed_evidence_does_not_replay(self):
        paths, db = self.release(), self.provider()
        batch = self.infer(paths, db)
        self.accept(batch)
        fresh = self.infer(paths, self.provider((60, 39, 15)))
        with patch("builtins.input", return_value="n") as ask:
            r.confirm_episode_mapping(fresh, previous=batch)
            ask.assert_called_once()
        self.assertEqual(fresh.auto_count, 0)

    def handoff(self):
        self.profile["show_name"] = "Example"
        root = self.root / "download"
        root.mkdir()
        files = [root / p.name for p in self.release((2, 2, 2))]
        for path in files:
            path.touch()
        db = self.provider((3, 3))
        selection = Selection(files)
        selection.inference = self.infer(files, db)
        self.accept(selection.inference)
        plans = [self.plan_file(p, selection.inference, db) for p in files]
        for plan in plans:
            selection.bind(plan)
        return selection, plans, db

    def test_remux_handoff_and_recheck(self):
        selection, plans, db = self.handoff()
        with patch.object(r, "load_titles", return_value=db), patch("builtins.input") as ask:
            for handoff in (True, False):
                self.assertIs(r._order_gate(self.root, selection, self.profile, db, plans,
                                            self.root / "report", handoff=handoff), db)
            ask.assert_not_called()

    def test_new_provider_order_reopens_at_handoff(self):
        selection, plans, db = self.handoff()
        fresh = self.provider((4, 2))
        with patch.object(r, "load_titles", return_value=fresh), patch("builtins.input", return_value="n") as ask:
            self.assertIsNone(r._order_gate(self.root, selection, self.profile, db, plans,
                                            self.root / "report", handoff=True))
            ask.assert_called_once()
        self.assertFalse(selection.outcome)

    def test_removed_source_blocks_writes(self):
        selection, plans, db = self.handoff()
        plans[1].source.unlink()
        self.assertIsNone(r._order_gate(self.root, selection, self.profile, db, plans, self.root / "report"))
        self.assertIn("Selected episode files changed", (self.root / "report").read_text())

    def test_catalogue_title_contradiction(self):
        files = self.release()
        files[8] = files[8].with_stem(files[8].stem + " - Story 107")
        batch = self.infer(files, self.provider())
        self.assertFalse(batch.translation.coordinates)

    def test_duplicate_valid_coordinates_are_not_flattened(self):
        files = self.release((2, 2))
        files.append(self.root / "Example S02E01.mkv")
        batch = self.infer(files, self.provider((2, 2)))
        self.assertEqual(batch.blocked_count, 2)
        self.assertIsNone(batch.translation)

    def test_provider_season_gap(self):
        db = self.provider()
        db.by_season_episode.pop((1, 25))
        self.assertFalse(self.infer(self.release(), db).translation.coordinates)

    def test_partial_inside_literal_season_title_contradiction(self):
        db = self.provider((5, 5, 5))
        files = [self.root / f"Example S03E0{i} - Story {i+5}.mkv" for i in (1, 2, 3)]
        batch = self.infer(files, db)
        self.assertEqual(batch.auto_count, 0)

    def test_changed_plan_cannot_use_confirmed_coordinates(self):
        selection, plans, db = self.handoff()
        plans[0].identity = plans[1].identity
        with patch.object(r, "load_titles", return_value=db):
            self.assertIsNone(r._order_gate(self.root, selection, self.profile, db, plans,
                                            self.root / "report"))
        self.assertIn("no longer matches", plans[0].numbering_issue)
