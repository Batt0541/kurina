from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class KurinaV06Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name
        import kurina.storage.database as dbmod
        dbmod._default_db = None

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        self.tmp.cleanup()

    def test_present_listed_future_episode_is_promoted_to_valid_release_evidence(self):
        from kurina.engine import runtime
        expected = {(2, 4): runtime.ExpectedEpisode(2, 4, "Episode 4", "2026-08-27", 204)}
        future = {(2, 5): runtime.ExpectedEpisode(2, 5, "Episode 5", "2026-09-10", 205)}
        promoted = runtime.reconcile_present_episode_release((2, 5), expected, future)
        self.assertIsNotNone(promoted)
        self.assertIn((2, 5), expected)
        self.assertNotIn((2, 5), future)
        self.assertEqual(expected[(2, 5)].tvdb_id, 205)

    def test_adults_style_complete_library_counts_present_provider_future_episodes_as_valid(self):
        from kurina.engine import runtime
        expected = {}
        # Season 1 plus the first half of Season 2 are provider-released.
        for season, count in ((1, 8), (2, 4)):
            for episode in range(1, count + 1):
                expected[(season, episode)] = runtime.ExpectedEpisode(season, episode, f"S{season}E{episode}", "2026-08-27", season * 100 + episode)
        # Provider schedule is stale for the locally present second half.
        future = {
            (2, episode): runtime.ExpectedEpisode(2, episode, f"S2E{episode}", "2026-09-10", 200 + episode)
            for episode in range(5, 9)
        }
        local_pairs = [(1, e) for e in range(1, 9)] + [(2, e) for e in range(1, 9)]
        for pair in local_pairs:
            runtime.reconcile_present_episode_release(pair, expected, future)
        found = {pair for pair in local_pairs if pair in expected}
        self.assertEqual(len(expected), 16)
        self.assertEqual(len(found), 16)
        self.assertEqual(future, {})

    def test_unseen_future_episode_remains_future_and_is_not_invented_as_released(self):
        from kurina.engine import runtime
        expected = {}
        future = {(2, 5): runtime.ExpectedEpisode(2, 5, "Episode 5", "2099-01-01", 205)}
        self.assertIsNone(runtime.reconcile_present_episode_release((2, 4), expected, future))
        self.assertNotIn((2, 5), expected)
        self.assertIn((2, 5), future)

    def test_general_policy_requires_only_original_audio_and_makes_subtitles_optional(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        profile["media_policy"] = "general"
        profile["original_language"] = "en"
        general = runtime.apply_media_policy(profile)
        self.assertEqual(general["audio"]["required"], ["en"])
        self.assertEqual(general["audio"]["preferred"], [])
        self.assertEqual(general["subtitles"]["required_full"], [])
        self.assertEqual(general["subtitles"]["preferred_full"], [])

        data = {
            "tracks": [
                {"id": 0, "type": "video", "codec": "AVC", "properties": {"language": "und", "track_name": ""}},
                {"id": 1, "type": "audio", "codec": "AAC", "properties": {
                    "language": "eng", "language_ietf": "en", "track_name": "English",
                    "audio_channels": 2, "default_track": True, "forced_track": False,
                }},
            ]
        }
        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "general.mkv")
        runtime.classify_tracks(data, general, plan)
        self.assertFalse(any("French" in x or "subtitle" in x.lower() for x in plan.reviews + plan.incomplete))
        self.assertIn("audio:en", plan.roles)

    def test_existing_anime_profiles_preserve_richer_language_preferences(self):
        from kurina.engine import runtime
        profile = runtime.apply_media_policy(runtime.load_profile(ROOT / "profiles" / "Naruto.json"))
        self.assertEqual(runtime.media_policy_name(profile), "anime")
        self.assertEqual(profile["audio"]["required"], ["ja"])
        self.assertIn("fr", profile["audio"]["preferred"])
        self.assertIn("fr", profile["subtitles"]["preferred_full"])

    def test_media_discovery_includes_common_non_mkv_containers(self):
        from kurina.engine import runtime
        folder = Path(self.tmp.name) / "media"
        folder.mkdir()
        for name in ("one.mkv", "two.mp4", "three.m4v", "four.mov", "notes.txt"):
            (folder / name).write_bytes(b"x")
        found = {p.name for p in runtime.discover_media_files(folder)}
        self.assertEqual(found, {"one.mkv", "two.mp4", "three.m4v", "four.mov"})

    def test_movie_filename_guess_strips_release_metadata(self):
        from kurina.engine import runtime
        title, year = runtime._movie_filename_guess(Path("Spirited.Away.2001.1080p.BluRay.x265.mkv"))
        self.assertEqual((title, year), ("Spirited Away", "2001"))

    def test_movie_metadata_selects_anime_or_general_policy_and_original_audio(self):
        from kurina.engine import runtime

        def fake_http(path, *, token=None, **_kwargs):
            if path == "/movies/100/extended?meta=translations":
                return {"data": {"id": 100, "name": "Spirited Away", "year": 2001,
                                 "originalLanguage": "jpn", "genres": [{"name": "Anime"}, {"name": "Fantasy"}]}}
            if path == "/movies/200/extended?meta=translations":
                return {"data": {"id": 200, "name": "American Example", "year": 2000,
                                 "originalLanguage": "eng", "genres": [{"name": "Drama"}]}}
            raise AssertionError(path)

        with patch.object(runtime, "tvdb_http", side_effect=fake_http):
            anime = runtime.create_movie_profile(ROOT, "token", {"_movie_id": 100, "name": "Spirited Away", "year": "2001"})
            general = runtime.create_movie_profile(ROOT, "token", {"_movie_id": 200, "name": "American Example", "year": "2000"})
        self.assertEqual((anime["media_kind"], anime["media_policy"], anime["original_language"]), ("movie", "anime", "ja"))
        self.assertEqual((general["media_kind"], general["media_policy"], general["original_language"]), ("movie", "general", "en"))
        general = runtime.apply_media_policy(general)
        self.assertEqual(general["audio"]["required"], ["en"])
        self.assertEqual(general["subtitles"]["preferred_full"], [])

    def test_assessment_report_exposes_policy_and_provider_date_override(self):
        source = (ROOT / "kurina" / "engine" / "runtime.py").read_text(encoding="utf-8")
        self.assertIn("KURINA · ASSESSMENT", source)
        self.assertIn("Original audio", source)
        self.assertIn("Provider date override", source)
        self.assertIn("Optional — retained when present", source)


    def test_movie_search_is_language_neutral_and_uses_filename_year(self):
        from kurina.engine import runtime
        captured = []

        def fake_http(path, *, token=None, **_kwargs):
            captured.append(path)
            return {"data": [{"tvdb_id": "370", "type": "movie", "name": "崖の上のポニョ", "year": "2008"}]}

        with patch.object(runtime, "tvdb_http", side_effect=fake_http):
            runtime.tvdb_search_movies("token", "Ponyo", "2008")
        self.assertTrue(captured)
        self.assertIn("type=movie", captured[0])
        self.assertIn("year=2008", captured[0])
        self.assertIn("limit=50", captured[0])
        self.assertNotIn("language=eng", captured[0])

    def test_movie_search_retries_without_year_when_provider_year_filter_returns_nothing(self):
        from kurina.engine import runtime
        captured = []

        def fake_http(path, *, token=None, **_kwargs):
            captured.append(path)
            if "year=2008" in path:
                return {"data": []}
            return {"data": [{"tvdb_id": "370", "type": "movie", "name": "崖の上のポニョ", "year": "2008"}]}

        with patch.object(runtime, "tvdb_http", side_effect=fake_http):
            results = runtime.tvdb_search_movies("token", "Ponyo", "2008")
        self.assertEqual(len(results), 1)
        self.assertEqual(len(captured), 2)
        self.assertIn("year=2008", captured[0])
        self.assertNotIn("year=", captured[1])

    def test_movie_search_retries_without_year_when_year_results_are_only_fuzzy_noise(self):
        from kurina.engine import runtime
        captured = []

        def fake_http(path, *, token=None, **_kwargs):
            captured.append(path)
            if "year=2008" in path:
                return {"data": [
                    {"tvdb_id": "113091", "type": "movie", "name_translated": "Pony Post", "year": "1940"},
                    {"tvdb_id": "359726", "type": "movie", "name_translated": "How Ponyo Was Born", "year": "2009"},
                ]}
            return {"data": [
                {"tvdb_id": "370", "type": "movie", "name": "崖の上のポニョ", "name_translated": "Ponyo", "year": "2008"}
            ]}

        with patch.object(runtime, "tvdb_http", side_effect=fake_http):
            results = runtime.tvdb_search_movies("token", "Ponyo", "2008")
        self.assertEqual(len(captured), 2)
        self.assertIn("year=2008", captured[0])
        self.assertNotIn("year=", captured[1])
        self.assertTrue(any(x.get("_movie_id") == 370 for x in results))

    def test_implausible_fuzzy_movie_results_are_not_presented_as_choices(self):
        from kurina.engine import runtime
        noise = [
            {"_movie_id": 113091, "name_translated": "Pony Post", "year": "1940"},
            {"_movie_id": 339797, "name_translated": "War Pony", "year": "2023"},
            {"_movie_id": 89567, "name_translated": "Pit Pony", "year": "1997"},
            {"_movie_id": 359726, "name_translated": "How Ponyo Was Born", "year": "2009"},
            {"_movie_id": 71422, "name_translated": "Pony Soldier", "year": "1952"},
        ]
        with patch("builtins.input", return_value="0"), patch("builtins.print") as printer:
            chosen = runtime._choose_movie_result(noise, "Ponyo", "2008")
        self.assertIsNone(chosen)
        rendered = "\n".join(" ".join(str(a) for a in call.args) for call in printer.call_args_list)
        self.assertIn("discarded 5 unrelated fuzzy result", rendered)
        self.assertNotIn("Pony Post (1940)", rendered)
        self.assertNotIn("War Pony (2023)", rendered)


    def test_no_match_screen_accepts_tvdb_id_directly_and_fetches_exact_movie(self):
        from kurina.engine import runtime

        def fake_http(path, *, token=None, **_kwargs):
            self.assertEqual(path, "/movies/370/extended?meta=translations")
            return {"data": {
                "id": 370,
                "name": "崖の上のポニョ",
                "year": 2008,
                "translations": [{"language": "eng", "name": "Ponyo"}],
            }}

        # First input is the direct ID at the no-match prompt; second confirms it.
        with patch.object(runtime, "tvdb_http", side_effect=fake_http), \
             patch("builtins.input", side_effect=["370", ""]):
            chosen = runtime._choose_movie_result([], "Ponyo", "2008", token="token")
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["_movie_id"], 370)
        self.assertEqual(chosen["_display_name"], "Ponyo")

    def test_movie_workflow_has_no_undefined_yellow_colour_helper(self):
        source = (ROOT / "kurina" / "engine" / "runtime.py").read_text(encoding="utf-8")
        self.assertNotIn("yellow(", source)
        self.assertIn("orange(", source)

    def test_movie_ranking_finds_exact_ponyo_beyond_first_twelve(self):
        from kurina.engine import runtime
        junk = [
            {"_movie_id": 1000 + i, "name": f"Pomo Example {i}", "year": "2012"}
            for i in range(18)
        ]
        correct = {"_movie_id": 370, "name": "崖の上のポニョ", "name_translated": "Ponyo", "year": "2008"}
        with patch("builtins.input", side_effect=AssertionError("exact movie should auto-select")):
            chosen = runtime._choose_movie_result([*junk, correct], "Ponyo", "2008")
        self.assertEqual(chosen["_movie_id"], 370)
        self.assertEqual(chosen["_display_name"], "Ponyo")

    def test_single_high_confidence_movie_match_is_automatic(self):
        from kurina.engine import runtime
        result = {"_movie_id": 858, "name": "コクリコ坂から", "name_translated": "From Up on Poppy Hill", "year": "2011"}
        with patch("builtins.input", side_effect=AssertionError("single clear result should auto-select")):
            chosen = runtime._choose_movie_result([result], "From Up on Poppy Hill", "2011")
        self.assertEqual(chosen["_movie_id"], 858)

    def test_same_title_different_years_remains_reviewable(self):
        from kurina.engine import runtime
        results = [
            {"_movie_id": 111, "name_translated": "Grave of the Fireflies", "name": "火垂るの墓", "year": "1988"},
            {"_movie_id": 222, "name_translated": "Grave of the Fireflies", "name": "Grave of the Fireflies", "year": "2005"},
        ]
        with patch("builtins.input", return_value="1") as ask:
            chosen = runtime._choose_movie_result(results, "Grave of the Fireflies", "")
        ask.assert_called_once()
        self.assertEqual(chosen["_movie_id"], 111)

    def test_movie_profile_prefers_english_title_and_japanese_animation_is_anime(self):
        from kurina.engine import runtime

        def fake_http(path, *, token=None, **_kwargs):
            self.assertEqual(path, "/movies/2298/extended?meta=translations")
            return {"data": {
                "id": 2298,
                "name": "紅の豚",
                "year": 1992,
                "originalLanguage": "jpn",
                "genres": [{"name": "Adventure"}, {"name": "Animation"}, {"name": "Comedy"}],
                "translations": [{"language": "eng", "name": "Porco Rosso"}],
                "companies": {"studio": [{"name": "Studio Ghibli"}]},
            }}

        result = {"_movie_id": 2298, "name": "紅の豚", "name_translated": "Porco Rosso", "year": "1992"}
        with patch.object(runtime, "tvdb_http", side_effect=fake_http):
            profile = runtime.create_movie_profile(ROOT, "token", result)
        self.assertEqual(runtime.display_series_name(profile), "Porco Rosso")
        self.assertEqual(profile["media_policy"], "anime")
        self.assertEqual(profile["original_language"], "ja")
        self.assertEqual(profile["metadata"]["provider_title"], "紅の豚")

    def test_movie_report_uses_shared_assessment_visual_language(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        profile["library_name"] = "Example Movie"
        profile["show_name"] = "Example Movie"
        profile["media_kind"] = "movie"
        profile["media_policy"] = "general"
        profile["original_language"] = "en"
        profile.setdefault("metadata", {}).update({"movie_id": 123, "year": "2020"})
        profile = runtime.apply_media_policy(profile)
        source = Path(self.tmp.name) / "Example Movie (2020).mkv"
        plan = runtime.EpisodePlan(source=source, source_json={"tracks": []}, output=Path(self.tmp.name) / "out.mkv")
        out = Path(self.tmp.name) / "report.html"
        runtime.write_movie_assessment_html(out, profile, plan)
        html = out.read_text(encoding="utf-8")
        self.assertIn("KURINA · ASSESSMENT", html)
        self.assertIn("At a glance", html)
        self.assertIn("What needs attention", html)
        self.assertIn("Technical evidence", html)
        self.assertIn("class=\"policy\"", html)
        self.assertIn("class=\"issue-card", html)

    def test_movie_workflow_has_per_item_recovery_message(self):
        source = (ROOT / "kurina" / "engine" / "runtime.py").read_text(encoding="utf-8")
        self.assertIn("Movie assessment failed for", source)
        self.assertIn("No source was modified; Kurina will continue with the next movie.", source)


if __name__ == "__main__":
    unittest.main()

class KurinaV062SeriesIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name
        import kurina.storage.database as dbmod
        dbmod._default_db = None

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        self.tmp.cleanup()

    def test_sugar_filename_provides_series_title_and_year(self):
        from kurina.engine import runtime
        hint = runtime.series_identity_from_filename(Path(
            "Sugar (2024) - S02E01 - Home Away from Home (1080p ATV WEB-DL x265 Ghost).mkv"
        ))
        self.assertIsNotNone(hint)
        self.assertEqual((hint.title, hint.year), ("Sugar", "2024"))

    def test_batch_filename_consensus_outranks_misleading_folder_names(self):
        from kurina.engine import runtime
        season = Path(self.tmp.name) / "Mega" / "Season 2"
        season.mkdir(parents=True)
        for ep, title in [(1, "Home Away from Home"), (2, "Downer Town"), (3, "Watch Face")]:
            (season / f"Sugar (2024) - S02E{ep:02d} - {title}.mkv").write_bytes(b"x")
        hint = runtime.infer_series_identity_from_media(season)
        self.assertIsNotNone(hint)
        self.assertEqual((hint.title, hint.year, hint.matches, hint.total), ("Sugar", "2024", 3, 3))
        self.assertGreaterEqual(hint.confidence, 0.98)

    def test_season_alias_rules_do_not_participate_in_series_identity(self):
        from kurina.engine import runtime
        profile = {
            "profile_name": "Dragon Ball Z",
            "show_name": "Dragon Ball Z",
            "episode_detection": {"show_tokens": ["Dragon Ball Z", "DBZ"]},
            "detection_aliases": ["Dragon Ball Z"],
            "season_alias_rules": [{"match_any": ["Season 2", "S02"]}],
        }
        aliases = runtime.profile_detection_aliases(profile)
        normal = {runtime.normalise_text(x) for x in aliases}
        self.assertIn("dragon ball z", normal)
        self.assertNotIn("season 2", normal)
        self.assertNotIn("s02", normal)

    def test_folder_fallback_skips_season_and_downloads_then_prompts(self):
        from kurina.engine import runtime
        folder = Path(self.tmp.name) / "Downloads" / "Season 2"
        folder.mkdir(parents=True)
        hints = runtime.series_folder_identity_candidates(folder)
        self.assertEqual(hints, [])

    def test_folder_fallback_can_use_series_parent_above_season(self):
        from kurina.engine import runtime
        folder = Path(self.tmp.name) / "Sugar (2024)" / "Season 2"
        folder.mkdir(parents=True)
        hints = runtime.series_folder_identity_candidates(folder)
        self.assertTrue(hints)
        self.assertEqual((hints[0].title, hints[0].year), ("Sugar", "2024"))

    def test_unique_exact_tvdb_title_and_year_auto_resolves(self):
        from kurina.engine import runtime
        hint = runtime.SeriesIdentityHint("Sugar", "2024", "filename-consensus", 8, 8, .995)
        results = [
            {"_series_id": 999, "name": "Sugar Rush", "year": "2005"},
            {"_series_id": 421070, "name": "Sugar", "year": "2024", "aliases": ["Sugar (2023)"]},
            {"_series_id": 123, "name": "Sugar", "year": "1978"},
        ]
        chosen = runtime.choose_tvdb_series_from_identity(results, hint)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["_series_id"], 421070)


class KurinaV0621NamingBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name
        import kurina.storage.database as dbmod
        dbmod._default_db = None

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        self.tmp.cleanup()

    def test_series_disambiguation_year_is_not_part_of_library_display_name(self):
        from kurina.engine import runtime
        profile = {
            "profile_name": "Sugar (2024)",
            "show_name": "Sugar (2024)",
            "library_name": "Sugar (2024)",
            "media_kind": "series",
            "metadata": {"generated": True, "media_kind": "series", "year": "2024"},
        }
        self.assertEqual(runtime.display_series_name(profile), "Sugar")

    def test_series_output_filename_uses_yearless_library_title(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        profile["profile_name"] = "Sugar (2024)"
        profile["show_name"] = "Sugar (2024)"
        profile["library_name"] = "Sugar (2024)"
        profile["media_kind"] = "series"
        profile.setdefault("metadata", {})["media_kind"] = "series"
        path = runtime.render_output_path(
            Path(self.tmp.name) / "Sugar", profile,
            runtime.EpisodeIdentity(season=2, episode=1, title="Home Away from Home")
        )
        self.assertIsNotNone(path)
        self.assertEqual(path.name, "Sugar s02e01 - Home Away from Home.mkv")
        self.assertNotIn("2024", str(path))

    def test_year_only_series_title_is_preserved(self):
        from kurina.engine import runtime
        self.assertEqual(runtime.canonical_series_library_name("1923"), "1923")

    def test_movie_display_name_is_not_affected_by_series_year_normalisation(self):
        from kurina.engine import runtime
        profile = {
            "profile_name": "Example (2024)",
            "show_name": "Example (2024)",
            "library_name": "Example (2024)",
            "media_kind": "movie",
            "metadata": {"media_kind": "movie"},
        }
        self.assertEqual(runtime.display_series_name(profile), "Example (2024)")
