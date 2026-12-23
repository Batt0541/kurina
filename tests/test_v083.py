"""Synthetic selection regressions. Provider responses are local test doubles."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.application.discovery import build_discovery_manifest
from kurina.application.episode_identity import build_episode_batch_inference
from kurina.application.media_identity import build_media_kind_inference, MediaKind
from kurina.application.provider_scope import index_order
from kurina.application.series import filename_candidates, filename_consensus, filename_hint
from kurina.domain.media import EpisodePlan, TitleDB
from kurina.engine import runtime as r


def catalogue(counts):
    pairs = {(s, e): f"Title {s}-{e}" for s, n in counts.items() for e in range(1, n + 1)}
    return TitleDB(by_season_episode=pairs,
                   by_absolute={i: (*p, pairs[p]) for i, p in enumerate(pairs, 1)})


class Selection(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = {"profile_name": "Example", "episode_detection": {"mode": "auto"},
                        "titles": {"required": True}, "media_policy": "general",
                        "metadata": {"provider": "TheTVDB", "series_id": 123}}

    def resolve(self, files, titles):
        manifest = build_discovery_manifest(files=files, selected_root=self.root)
        self.assertEqual(sorted(files), list(manifest.files))
        batch = build_episode_batch_inference(files=files, selected_root=self.root,
                                              titles=titles, profile=self.profile,
                                              discovery_manifest=manifest)
        plans = {}
        for path in files:
            plan = EpisodePlan(source=path)
            r.identify_episode(path, self.profile, titles, plan, batch)
            plans[path] = plan
        self.assertEqual(len(files), batch.candidate_file_count)
        return manifest, batch, plans

    def check_selection(self, expected, titles):
        manifest, batch, plans = self.resolve(list(expected), titles)
        self.assertEqual(batch.auto_count, len(expected), batch.summary_lines())
        self.assertEqual(build_media_kind_inference(files=list(expected), selected_root=self.root,
                         discovery_manifest=manifest).kind, MediaKind.SERIES)
        for path, plan in plans.items():
            self.assertFalse(plan.reviews + plan.metadata_issues, path)
            self.assertEqual((plan.identity.season, plan.identity.episode), expected[path])
            self.assertEqual(plan.identity.title, titles.by_season_episode[expected[path]])
        return manifest, batch, plans

    def test_hades_three_structural_seasons(self):
        counts = {4: 13, 5: 12, 6: 6}
        expected = {}
        for season, chapter in zip(counts, ("Sanctuary", "Inferno", "Elysion")):
            folder = self.root / f"Season {season} - Hades Chapter - {chapter}"
            name = "Sanctuaire" if season == 4 else chapter
            for n in range(1, counts[season] + 1):
                expected[folder / f"Saint Seiya Hades {name} - {n:02} [bdrip.vostfr.1080p.h265.aac]-Yomi.mkv"] = season, n
        manifest, _, _ = self.check_selection(expected, catalogue(counts))
        self.assertEqual([g.covered_files for g in manifest.episode_grammars], [13, 12, 6])
        self.assertEqual(manifest.grammar_coverage, 31)

    def test_mixed_partial_and_permuted(self):
        folder = self.root / "Season 2"
        paths = [folder / x for x in ("A - 02.mkv", "A - 04.mkv", "B.05.mkv", "B.09.mkv")]
        paths.extend(self.root / x for x in ("01.mkv", "Show_S02E07.mkv", "Show 2x10.mkv"))
        expected = {p: (2 if e != 1 else 1, e)
                    for p, e in zip(paths, (2, 4, 5, 9, 1, 7, 10))}
        db = catalogue({1: 10, 2: 12})
        m, b, _ = self.check_selection(expected, db)
        m2, b2, _ = self.check_selection(dict(reversed(expected.items())), db)
        self.assertEqual(m, m2)
        self.assertEqual(b.mappings, b2.mappings)

    def test_dbgt(self):
        self.profile["episode_detection"]["mode"] = "absolute"
        expected = {self.root / f"{n:02}.mkv": (1, n) for n in range(1, 65)}
        _, _, plans = self.check_selection(expected, catalogue({1: 64}))
        self.assertEqual([p.identity.absolute for p in plans.values()], list(range(1, 65)))

    def test_albator(self):
        self.profile["episode_detection"]["show_tokens"] = ["albator"]
        expected = {self.root / f"albator 84 E{n:02} Multi VF VOSTFR V2.mkv": (1, n)
                    for n in range(1, 23)}
        m, _, _ = self.check_selection(expected, catalogue({1: 22}))
        self.assertEqual(m.episode_grammar.number_slot, 1)
        self.assertEqual(filename_consensus(self.root, expected).title, "albator 84")

    def test_cyberpunk(self):
        files = {self.root / f"[Judas] Cyberpunk Edgerunners - S02E{n:02}.mkv": (2, n)
                 for n in range(1, 11)}
        for path in files:
            path.touch()
        hint = r.infer_series_identity_from_media(self.root)
        self.assertEqual(hint.title, "Cyberpunk Edgerunners")
        item = {"name": "Cyberpunk: Edgerunners", "aliases": None}
        self.assertEqual(r.choose_tvdb_series_from_identity([item], hint), item)
        for mode in ("absolute", "auto", "season_episode"):
            self.profile["episode_detection"]["mode"] = mode
            _, batch, _ = self.check_selection(files, catalogue({1: 10, 2: 10}))
            self.assertNotIn("ordinal = absolute", str(batch.summary_lines()))

    def test_candidates_and_year(self):
        path = self.root / "[Team][WEB] Show Name (2024) 1080p S01E01v2.mkv"
        hint = filename_hint(path)
        self.assertEqual((hint.title, hint.year), ("Show Name", "2024"))
        good = {"name": "Other", "aliases": [{"name": "Show Name"}], "year": 2024}
        bad = [dict(good, type="movie"), dict(good, year=2001),
               {"name": "Another", "episodeCount": 1}]
        self.assertIsNone(r.choose_tvdb_series_from_identity(bad, hint))
        self.assertEqual(r.choose_tvdb_series_from_identity(bad + [good], hint), good)
        self.assertIsNone(r.choose_tvdb_series_from_identity([good, dict(good, id=22)], hint))

    def test_competing_candidates(self):
        files = [self.root / f"{name} S01E01.mkv" for name in ("North", "South")]
        self.assertEqual(len(filename_candidates(self.root, files)), 2)
        self.assertIsNone(filename_consensus(self.root, files))

    def test_no_episode_claim(self):
        names = ["[Group] Movie Name 2024 [1080p]", "Movie Name 2023", "Movie Name 2022",
                 "Film 1", "Film 2", "Title 720p", "Title 1080p", "Bonus - 01", "Bonus - 02",
                 "Extras 01", "Extras 02", "2022", "2023", "720", "1080"]
        files = [self.root / (name + ".mkv") for name in names]
        manifest, batch, _ = self.resolve(files, catalogue({1: 10}))
        self.assertFalse(manifest.episode_grammars)
        self.assertFalse(batch.mappings)
        self.assertIsNone(filename_consensus(self.root, files))

    def test_conflicts_scoped_to_affected_claims(self):
        files = [self.root / (name + ".mkv") for name in
                 ("S01E01", "01", "Season 2/A S01E02", "A S01E03 S02E03", "S01E99", "S01E04")]
        _, batch, plans = self.resolve(files, catalogue({1: 5, 2: 5}))
        self.assertEqual(batch.auto_count, 1)
        for path in files[:-1]:
            self.assertTrue(plans[path].reviews, path)
        self.assertEqual(plans[files[-1]].identity.episode, 4)

    def ghost_cache(self, missing=None):
        rows = [dict(id=i, seasonNumber=1, number=i, name=None if i == missing else f"Episode {i}",
                     seasonName=None) for i in range(1, 11)]
        rows.append(dict(id=99, seasonNumber=0, number=1, name="特別編"))
        cache = self.root / "cache.json"

        def fetch(token, series, key, language):
            if key == "dvd":
                raise RuntimeError("Optional order unavailable")
            return rows if key == "official" else []

        with patch.object(r, "metadata_cache_path", return_value=cache), \
                patch.object(r, "tvdb_http", return_value={"data": {}}), \
                patch.object(r, "fetch_tvdb_order", side_effect=fetch), \
                patch.object(r, "fetch_tvdb_episode_presentation_title", return_value=""), \
                patch("kurina.storage.database.default_database"):
            r.update_profile_metadata(self.root, self.profile, "test")
        data = json.loads(cache.read_text())
        self.assertTrue(data["presentation_warnings"])
        self.assertEqual(data["orders"]["official"][-1]["_kurina_provider_name"], "特別編")
        return r.title_db_from_tvdb_cache(cache)

    def ghost_files(self):
        return {self.root / f"[Ironclad] THE GHOST IN THE SHELL S01E{n:02} [WEB 1080p AV1].mkv": (1, n)
                for n in range(1, 11)}

    def test_ghost_unselected_special(self):
        files = self.ghost_files()
        hint = filename_consensus(self.root, files)
        self.assertEqual(hint.title, "THE GHOST IN THE SHELL")
        db = self.ghost_cache()
        self.assertEqual(set(db.provider_issues), {(0, 1)})
        self.check_selection(files, db)

    def test_missing_selected_title_only(self):
        files = self.ghost_files()
        _, _, plans = self.resolve(list(files), self.ghost_cache(5))
        self.assertEqual([p.identity.episode for p in plans.values() if p.metadata_issues], [5])
        self.assertTrue(all(p.identity.season == 1 for p in plans.values()))

    def test_conflicting_absolute_only(self):
        rows = [dict(id=n, seasonNumber=1, number=n, name="Title") for n in (1, 2, 3)]
        db = index_order(rows, [dict(id=n, number=1) for n in (1, 2)], "test")
        a, b = self.root / "01.mkv", self.root / "S01E03.mkv"
        _, _, plans = self.resolve([a, b], db)
        self.assertTrue(plans[a].reviews)
        self.assertFalse(plans[b].reviews)

    def test_scoped_selected_order(self):
        cache = self.root / "legacy.json"
        cache.write_text(json.dumps({"orders": {"official": [
            dict(id=1, seasonNumber=1, number=1, name="Title"),
            dict(id=2, seasonNumber=0, number=1, name="特別編")]}}))
        with patch.object(r, "metadata_cache_path", return_value=cache), \
                patch.object(r, "selected_episode_order", return_value="auto") as order, \
                patch.object(r, "update_profile_metadata") as refresh, \
                patch("builtins.input", return_value="n") as prompt:
            self.assertTrue(r.ensure_profile_cache(self.root, self.profile))
            prompt.assert_not_called()
            order.return_value = "dvd"
            self.assertTrue(r.ensure_profile_cache(self.root, self.profile, require_selected_order=False))
            self.assertFalse(r.ensure_profile_cache(self.root, self.profile))
            refresh.assert_not_called()
        db = r.title_db_from_tvdb_cache(cache)
        self.assertEqual(db.by_season_episode[0, 1], "")
        _, _, plans = self.resolve([self.root / "S00E01.mkv"], db)
        self.assertTrue(next(iter(plans.values())).metadata_issues)

    def test_date_corroborated_by_ancestor(self):
        folder = self.root / "Example (2023) [Team]" / "Season 2"
        hint = filename_consensus(folder, [folder / "Example S02E01.mkv"])
        self.assertEqual((hint.title, hint.year), ("Example", "2023"))
        self.assertIsNone(filename_consensus(folder, [folder / "Example (2024) S02E01.mkv"]))

    def test_padded_prefix_continues_after_nine(self):
        files = {self.root / f"Collection {n:02}.mkv": (1, n) for n in range(1, 23)}
        self.check_selection(files, catalogue({1: 22}))

    def test_residual_inventory_and_singleton_season(self):
        extra = self.root / "Bonus - 01.mkv"
        episode = self.root / "Season 5" / "Collection - 12 [WEB].mkv"
        _, batch, plans = self.resolve([extra, episode], catalogue({5: 12}))
        self.assertEqual(batch.unresolved_files, (extra,))
        self.assertTrue(plans[extra].reviews)
        self.assertEqual(plans[episode].identity.episode, 12)

    def test_profile_season_counts_without_cache(self):
        self.profile["episode_detection"].update(season_counts=[10, 4], mode="absolute")
        self.profile["titles"]["required"] = False
        path = self.root / "Example E12.mkv"
        _, _, plans = self.resolve([path], TitleDB())
        self.assertFalse(plans[path].reviews)
        self.assertEqual((plans[path].identity.season, plans[path].identity.episode), (2, 2))

    def test_provider_order_collision_does_not_spread(self):
        rows = [dict(id=n, seasonNumber=1, number=e, name="Title")
                for n, e in ((1, 1), (2, 1), (3, 2), (3, 3), (4, 4))]
        db = index_order(rows, [None, {}, dict(id=99, number=1)], "test")
        self.assertEqual(set(db.provider_issues), {(1, 1), (1, 2), (1, 3)})
        self.assertFalse(db.by_absolute)
        self.check_selection({self.root / "S01E04.mkv": (1, 4)}, db)

    def test_provider_subset_only_corroborates_a_title(self):
        files = [self.root / f"Arcadia of My Youth Endless Orbit SSX S01E{n:02}.mkv" for n in (1, 4)]
        hint = filename_consensus(self.root, files)
        episodes = [dict(id=n, seasonNumber=1, number=n) for n in range(1, 6)]
        wrong = dict(name="Other", episodes=episodes)
        self.assertIsNone(r.choose_tvdb_series_from_identity([wrong], hint, files=files))
        item = dict(name="Arcadia of My Youth", aliases=["Endless Orbit SSX"], episodes=episodes)
        match = r.choose_tvdb_series_from_identity([wrong, item], hint, files=files)
        self.assertEqual(match["_identity_corroborated_pairs"], 2)

    def test_mixed_explicit_duplicates_and_unrelated_ordinal(self):
        paths = [self.root / name for name in ("[A] Name S01E01.mkv", "[B] Name 1x01.mkv", "03.mkv")]
        _, batch, plans = self.resolve(paths, catalogue({1: 4}))
        self.assertEqual(batch.blocked_count, 2)
        self.assertEqual(plans[paths[-1]].identity.episode, 3)

    def test_long_series_provider_corroborates_numeric_stem(self):
        files = {self.root / f"{n}.mkv": (1, n) for n in (719, 720, 721)}
        self.check_selection(files, catalogue({1: 721}))

    def test_optional_official_failure_when_dvd_selected(self):
        cache = self.root / "dvd.json"
        row = dict(id=45, seasonNumber=2, number=3, name="A title")
        with patch.object(r, "metadata_cache_path", return_value=cache), \
                patch.object(r, "resolved_episode_order", return_value="dvd"), \
                patch.object(r, "tvdb_http", return_value={"data": {}}), \
                patch.object(r, "fetch_tvdb_order", side_effect=lambda t, s, k, l: [row] if k == "dvd" else []), \
                patch("kurina.storage.database.default_database"):
            r.update_profile_metadata(self.root, self.profile, "test")
        self.assertEqual(r.title_db_from_tvdb_cache(cache, "dvd").by_season_episode, {(2, 3): "A title"})

    def test_release_group_marker_is_not_an_episode(self):
        file = self.root / "[S09E01][Group] Web Story [2024] - S02E03 [AV1].mkv"
        self.assertEqual(filename_hint(file).title, "Web Story")
        self.assertEqual(filename_hint(file).year, "2024")
        self.check_selection({file: (2, 3)}, catalogue({2: 3}))
