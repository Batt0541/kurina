from __future__ import annotations

import ast
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class KurinaV05Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name
        # Reset singleton database between tests after HOME changes.
        import kurina.storage.database as dbmod
        dbmod._default_db = None

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        self.tmp.cleanup()

    def test_series_registry_defaults_one_piece_to_auto(self):
        from kurina.adapters import EngineAdapter
        from kurina.services import LifecycleService
        from kurina.storage import default_database
        engine = EngineAdapter()
        engine.initialise()
        LifecycleService(engine).bootstrap_series_registry()
        row = next(r for r in default_database().series_rows() if r["display_name"] == "One Piece")
        self.assertEqual(row["episode_order"], "auto")
        self.assertEqual(row["episode_order_label"], "Auto (TheTVDB default)")

    def test_stable_identity_maps_by_selected_order(self):
        from kurina.adapters import EngineAdapter
        from kurina.engine import runtime
        from kurina.services import LifecycleService
        from kurina.storage import default_database
        profile = runtime.load_profile(ROOT / "profiles" / "One Piece.json")
        LifecycleService(EngineAdapter()).bootstrap_series_registry()
        cache = runtime.metadata_cache_path(ROOT, profile)
        cache.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "fetched_at": "test",
            "orders": {
                "official": [
                    {"id": 101, "seasonNumber": 1, "number": 8, "name": "Episode 8", "aired": "2000-01-01"},
                    {"id": 102, "seasonNumber": 2, "number": 1, "name": "Episode 9", "aired": "2000-01-08"},
                ],
                "absolute": [
                    {"id": 101, "seasonNumber": 1, "number": 8, "name": "Episode 8"},
                    {"id": 102, "seasonNumber": 1, "number": 9, "name": "Episode 9"},
                ],
                "alttwo": [
                    {"id": 101, "seasonNumber": 1, "number": 8, "name": "Episode 8", "aired": "2000-01-01"},
                    {"id": 102, "seasonNumber": 1, "number": 9, "name": "Episode 9", "aired": "2000-01-08"},
                ],
            },
            "season_types": [{"type": "alttwo", "name": "Alternate Order 2", "alternateName": "Streaming Order"}],
        }
        cache.write_text(json.dumps(payload), encoding="utf-8")

        # Auto resolves to the normal/default (official/Aired) representation.
        titles = runtime.load_titles(ROOT, profile)
        self.assertEqual(titles.by_absolute[9][:2], (2, 1))

        # Explicit user override changes only the SxxEyy representation.
        default_database().set_episode_order(81797, "alttwo", "Streaming Order")
        titles = runtime.load_titles(ROOT, profile)
        self.assertEqual(titles.by_absolute[9][:2], (1, 9))

    def test_one_piece_signs_and_full_subs_are_not_ambiguous(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "One Piece.json")

        def track(i, name):
            return runtime.Track(
                id=i, type="subtitles", language="eng", language_ietf="en", name=name,
                default=False, forced=False, commentary=False, hearing_impaired=False,
                visual_impaired=False, codec="SubStationAlpha", channels=None,
                num_index_entries=None, raw={},
            )

        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "episode.mkv")
        forced, full = runtime.split_subtitle_role_candidates(
            [track(5, "Signs (jcraw)"), track(6, "Full Subs (jcraw)")], plan, profile, "en"
        )
        self.assertEqual([t.name for t in forced], ["Signs (jcraw)"])
        self.assertEqual([t.name for t in full], ["Full Subs (jcraw)"])
        self.assertFalse(plan.reviews)

    def test_regional_name_inference_prefers_plain_spanish_over_latam_when_both_are_tagged_es(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")

        def track(i, name):
            return runtime.Track(
                id=i, type="subtitles", language="spa", language_ietf="es", name=name,
                default=False, forced=False, commentary=False, hearing_impaired=False,
                visual_impaired=False, codec="SubStationAlpha", channels=None,
                num_index_entries=None, raw={},
            )

        latam = track(13, "Spanish (Latin America)")
        plain = track(14, "Spanish")
        self.assertEqual(runtime.inferred_regional_bcp47(latam, "es")[0], "es-419")
        self.assertGreater(runtime.regional_score(plain, "es", profile), runtime.regional_score(latam, "es", profile))
        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "naruto.mkv")
        chosen = runtime.choose_unique_best(
            [latam, plain], lambda t: runtime.subtitle_score(t, "es", profile, forced=False),
            "full Español subtitles", plan,
        )
        self.assertEqual(chosen.name, "Spanish")
        self.assertFalse(plan.ambiguities)

    def test_regional_name_inference_prefers_plain_portuguese_over_brazil_when_both_are_tagged_pt(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")

        def track(i, name):
            return runtime.Track(
                id=i, type="audio", language="por", language_ietf="pt", name=name,
                default=False, forced=False, commentary=False, hearing_impaired=False,
                visual_impaired=False, codec="FLAC", channels=2,
                num_index_entries=None, raw={},
            )

        brazil = track(1, "Portuguese (Brazil)")
        plain = track(2, "Portuguese")
        self.assertEqual(runtime.inferred_regional_bcp47(brazil, "pt")[0], "pt-BR")
        self.assertGreater(runtime.regional_score(plain, "pt", profile), runtime.regional_score(brazil, "pt", profile))

    def test_audio_source_family_normalises_contributor_and_hifi_variants_but_not_remaster(self):
        from kurina.engine import runtime

        def track(i, name):
            return runtime.Track(
                id=i, type="audio", language="eng", language_ietf="en", name=name,
                default=False, forced=False, commentary=False, hearing_impaired=False,
                visual_impaired=False, codec="FLAC", channels=2,
                num_index_entries=None, raw={},
            )

        original_a = track(1, "2001 2.0 Original FUNi Dub [Krycek7o2] - FLAC")
        original_b = track(2, "2001 2.0 HiFi Original FUNi Dub [ZeroCool] - FLAC")
        remaster = track(3, "2009 5.1 FUNi Remastered Dub [ergiman] - FLAC")
        self.assertEqual(runtime.audio_source_family_key(original_a), runtime.audio_source_family_key(original_b))
        self.assertNotEqual(runtime.audio_source_family_key(original_a), runtime.audio_source_family_key(remaster))

    def test_dragon_ball_audio_consistency_choice_resolves_different_ambiguity_patterns_once(self):
        from unittest.mock import patch
        from kurina.engine import runtime

        def item(i, name, channels=2):
            return {
                "id": i, "type": "audio", "codec": "FLAC",
                "properties": {
                    "language": "eng", "language_ietf": "en", "track_name": name,
                    "audio_channels": channels, "default_track": False, "forced_track": False,
                },
            }

        patterns = [
            [
                "2001 2.0 Original FUNi Dub [Krycek7o2] - FLAC",
                "2009 5.1 FUNi Remastered Dub [ergiman] - FLAC",
                "1995 2.0 BLT Dub [iKaos] - FLAC",
                "1990 2.0 Harmony Gold Dub [iKaos/Tom_Servo] - FLAC",
            ],
            [
                "2001 2.0 Original FUNi Dub [Krycek7o2] - FLAC",
                "2009 5.1 FUNi Remastered Dub [ergiman] - FLAC",
                "1995 2.0 BLT Dub [iKaos] - FLAC",
            ],
            [
                "2001 2.0 Original FUNi Dub [ZeroCool] - FLAC",
                "2009 5.1 FUNi Remastered Dub [ergiman] - FLAC",
            ],
            [
                "2001 2.0 HiFi Original FUNi Dub [ZeroCool] - FLAC",
                "2009 5.1 FUNi Remastered Dub [ergiman] - FLAC",
            ],
        ]
        plans = []
        for ep, names in enumerate(patterns, start=1):
            tracks = [item(i + 1, name, 6 if "5.1" in name else 2) for i, name in enumerate(names)]
            plan = runtime.EpisodePlan(source=Path(self.tmp.name) / f"ep{ep}.mkv")
            plan.source_json = {"tracks": tracks}
            plan.identity.season, plan.identity.episode = 1, ep
            message = "Ambiguous English audio: " + ", ".join(names)
            plan.reviews.append(message)
            plan.ambiguities.append({"label": "English audio", "candidate_ids": [t["id"] for t in tracks], "message": message})
            plans.append(plan)

        total, families = runtime.audio_source_family_stats(plans, "audio:en")
        self.assertEqual(total, 4)
        complete = {row["label"]: row["coverage"] for row in families if row["complete"]}
        self.assertEqual(len(complete), 2)
        self.assertTrue(any("Original FUNi Dub" in label for label in complete))
        self.assertTrue(any("FUNi Remastered Dub" in label for label in complete))

        # The consistent list sorts Original first, Remastered second. One user
        # decision must resolve all four differing candidate patterns.
        with patch("builtins.input", side_effect=["2"]):
            self.assertTrue(runtime.resolve_batch_ambiguities(plans, {}))
        for plan in plans:
            self.assertFalse(plan.ambiguities)
            self.assertIn("Remastered Dub", plan.roles["audio:en"].name)

    def test_protected_processing_core_matches_v0441_snapshot(self):
        expected = {
            "build_mkvmerge_command": "02aaf5faaf15327435d58c918709848379fe6bafd3feec5188d5722ce4cc6c00",
            "validate_output": "d51953f370a5c7fbc0e139b091b30fd7fab9bd081b2531152a359cebe3f2873e",
            "process_plan": "08976e2795da17b4a7638de5d4d5de61eabe26276163f733c703738141a1a4ad",
        }
        source = (ROOT / "kurina" / "engine" / "runtime.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        for name, digest in expected.items():
            node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
            segment = ast.get_source_segment(source, node)
            self.assertEqual(hashlib.sha256(segment.encode()).hexdigest(), digest, name)

    def test_profile_schema_no_longer_requires_fixed_folder_location(self):
        for path in (ROOT / "profiles").glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(int(data.get("profile_version", 0)), 5)
            self.assertEqual(data.get("output", {}).get("location"), "central")
            self.assertNotIn("folder_name", data.get("output", {}))

    def test_sessions_persist_canonical_intent_and_target(self):
        from kurina.domain import Intent, ScopeType
        from kurina.services.session import finish_session, start_session
        from kurina.storage import default_database
        target = Path(self.tmp.name) / "batch"
        session = start_session(intent=Intent.REMUX, target=target, scope_type=ScopeType.BATCH)
        finish_session(session, "complete")
        with default_database().connect() as con:
            row = con.execute("SELECT intent,target_path,scope_type,status FROM sessions WHERE session_id=?", (session.id,)).fetchone()
        self.assertEqual(row["intent"], "remux")
        self.assertEqual(row["target_path"], str(target))
        self.assertEqual(row["scope_type"], "batch")
        self.assertEqual(row["status"], "complete")

    def test_legacy_assessment_state_import_is_non_destructive_and_once_only(self):
        from kurina.storage import default_database
        state_dir = Path(self.tmp.name) / "Library State"
        state_dir.mkdir()
        legacy = state_dir / "one-piece.json"
        legacy.write_text(json.dumps({
            "library_path": "/Volumes/video/One Piece",
            "series_name": "One Piece",
            "app_version": "0.4.4.1",
            "scope": {"type": "series"},
            "counts": {"quality_pass": 61, "quality_needs_work": 0, "quality_critical": 0, "missing": 0}
        }), encoding="utf-8")
        db = default_database()
        db.register_series(81797, "One Piece", "auto", "Auto (TheTVDB default)")
        self.assertEqual(db.import_legacy_assessment_states_once(state_dir), 1)
        self.assertTrue(legacy.exists())
        self.assertEqual(db.import_legacy_assessment_states_once(state_dir), 0)
        with db.connect() as con:
            row = con.execute("SELECT pass_count,missing_count FROM assessments").fetchone()
        self.assertEqual((row["pass_count"], row["missing_count"]), (61, 0))

    def test_metadata_library_back_option_returns(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        dummy = {"profile_name": "Dummy", "metadata": {"provider": "thetvdb", "series_id": 1}}
        with patch.object(runtime, "metadata_profiles", return_value=[dummy]), patch("builtins.input", return_value="6"):
            self.assertEqual(runtime.metadata_library_menu(ROOT), 0)

    def test_settings_back_option_returns(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        with patch("builtins.input", return_value="6"):
            self.assertEqual(runtime.settings_menu(ROOT), 0)

    def test_assessment_falls_back_to_official_when_explicit_order_is_missing(self):
        from kurina.adapters import EngineAdapter
        from kurina.engine import runtime
        from kurina.services import LifecycleService
        from kurina.storage import default_database
        profile = runtime.load_profile(ROOT / "profiles" / "One Piece.json")
        LifecycleService(EngineAdapter()).bootstrap_series_registry()
        default_database().set_episode_order(81797, "alttwo", "Streaming Order")
        cache = runtime.metadata_cache_path(ROOT, profile)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({
            "fetched_at": "test",
            "orders": {
                "official": [{"id": 102, "seasonNumber": 2, "number": 1, "name": "Episode 9", "aired": "2000-01-08"}],
                "absolute": [{"id": 102, "seasonNumber": 1, "number": 9, "name": "Episode 9"}],
            },
            "season_types": [],
        }), encoding="utf-8")
        released, future, description = runtime.expected_episode_catalog(ROOT, profile)
        self.assertIn((2, 1), released)
        self.assertFalse(future)
        self.assertIn("temporary assessment fallback", description)
        self.assertIn("Streaming Order", description)

    def test_v050_one_piece_streaming_default_migrates_to_auto_once(self):
        from kurina.storage import default_database
        db = default_database()
        db.register_series(81797, "One Piece", "regional", "Streaming Order")
        self.assertEqual(db.migrate_v050_episode_order_defaults_once(), 1)
        row = next(r for r in db.series_rows() if r["provider_series_id"] == 81797)
        self.assertEqual((row["episode_order"], row["episode_order_label"]), ("auto", "Auto (TheTVDB default)"))
        self.assertEqual(db.migrate_v050_episode_order_defaults_once(), 0)

    def test_episode_order_settings_always_offer_auto_and_only_populated_alternates(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "One Piece.json")
        cache = runtime.metadata_cache_path(ROOT, profile)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({
            "orders": {
                "official": [{"id": 1}],
                "absolute": [{"id": 1}],
                "alttwo": [],
            }
        }), encoding="utf-8")
        available = runtime.available_episode_orders(ROOT, profile)
        self.assertEqual(available[0][0], "auto")
        self.assertIn(("official", "Aired Order"), available)
        self.assertNotIn("alttwo", [key for key, _label in available])


    def test_named_flexible_order_is_discovered_from_series_seasons_and_cached(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        from kurina.storage import default_database
        profile = runtime.load_profile(ROOT / "profiles" / "One Piece.json")

        series_payload = {
            "id": 81797,
            "name": "One Piece",
            "seasons": [
                {
                    "id": 9001,
                    "number": 1,
                    "type": {
                        "id": 99,
                        "name": "Alternate Order 2",
                        "type": "alttwo",
                        "alternateName": "Streaming Order",
                    },
                }
            ],
        }
        official = []
        absolute = []
        streaming_season = []
        for absolute_no in range(1, 10):
            eid = 100 + absolute_no
            aired_season, aired_ep = ((1, absolute_no) if absolute_no <= 8 else (2, 1))
            official.append({"id": eid, "seasonNumber": aired_season, "number": aired_ep, "name": f"English Episode {absolute_no}", "aired": "2000-01-01"})
            absolute.append({"id": eid, "seasonNumber": 1, "number": absolute_no, "name": f"English Episode {absolute_no}"})
            # SeasonExtended EpisodeBaseRecord still carries default/Aired numbering.
            streaming_season.append({"id": eid, "seasonNumber": aired_season, "number": aired_ep, "name": f"Japanese {absolute_no}"})

        def fake_order(_token, _sid, season_type, _language="eng"):
            if season_type == "official":
                return [dict(x) for x in official]
            if season_type == "absolute":
                return [dict(x) for x in absolute]
            return []

        def fake_http(path, method="GET", token=None, payload=None):
            if path.startswith("/series/81797/extended"):
                return {"data": series_payload}
            if path.startswith("/seasons/9001/extended"):
                return {"data": {"episodes": streaming_season}}
            raise AssertionError(path)

        with patch.object(runtime, "fetch_tvdb_order", side_effect=fake_order), patch.object(runtime, "tvdb_http", side_effect=fake_http):
            cache_path = runtime.update_profile_metadata(ROOT, profile, "token")

        data = json.loads(cache_path.read_text(encoding="utf-8"))
        self.assertEqual(runtime.episode_order_label(profile, "alttwo", data), "Streaming Order")
        self.assertEqual((data["orders"]["alttwo"][8]["seasonNumber"], data["orders"]["alttwo"][8]["number"]), (1, 9))
        self.assertEqual(data["orders"]["alttwo"][8]["name"], "English Episode 9")
        self.assertIn(("alttwo", "Streaming Order"), runtime.available_episode_orders(ROOT, profile))

        default_database().set_episode_order(81797, "alttwo", "Streaming Order")
        titles = runtime.load_titles(ROOT, profile)
        self.assertEqual(titles.by_absolute[9][:2], (1, 9))


    def test_duplicate_raw_alternate_types_preserve_story_and_streaming_orders(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "One Piece.json")

        # TVDB can distinguish named flexible orders by SeasonType name/ID while
        # exposing the same low-level `alternate` type string for both.
        series_payload = {
            "id": 81797,
            "name": "One Piece",
            "seasons": [
                {"id": 8001, "number": 1, "type": {"id": 98, "name": "Alternate Order", "type": "alternate", "alternateName": "Story Order"}},
                {"id": 9001, "number": 1, "type": {"id": 99, "name": "Alternate Order 2", "type": "alternate", "alternateName": "Streaming Order"}},
            ],
        }
        official = [{"id": 109, "seasonNumber": 2, "number": 1, "name": "English Episode 9", "aired": "2000-01-01"}]
        absolute = [{"id": 109, "seasonNumber": 1, "number": 9, "name": "English Episode 9"}]
        story = [{"id": 109, "seasonNumber": 2, "number": 1, "name": "Japanese Story 9"}]
        streaming = [{"id": 109, "seasonNumber": 2, "number": 1, "name": "Japanese Stream 9"}]

        def fake_order(_token, _sid, season_type, _language="eng"):
            if season_type == "official":
                return [dict(x) for x in official]
            if season_type == "absolute":
                return [dict(x) for x in absolute]
            return []

        def fake_http(path, method="GET", token=None, payload=None):
            if path.startswith("/series/81797/extended"):
                return {"data": series_payload}
            if path.startswith("/seasons/8001/extended"):
                return {"data": {"episodes": story}}
            if path.startswith("/seasons/9001/extended"):
                return {"data": {"episodes": streaming}}
            raise AssertionError(path)

        with patch.object(runtime, "fetch_tvdb_order", side_effect=fake_order), patch.object(runtime, "tvdb_http", side_effect=fake_http):
            cache_path = runtime.update_profile_metadata(ROOT, profile, "token")

        data = json.loads(cache_path.read_text(encoding="utf-8"))
        available = dict(runtime.available_episode_orders(ROOT, profile))
        self.assertEqual(available.get("alternate"), "Story Order")
        self.assertEqual(available.get("alttwo"), "Streaming Order")
        self.assertEqual((data["orders"]["alttwo"][0]["seasonNumber"], data["orders"]["alttwo"][0]["number"]), (1, 1))

    def test_manual_episode_order_selection_persists_streaming_choice(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        from kurina.storage import default_database
        profile = runtime.load_profile(ROOT / "profiles" / "One Piece.json")
        default_database().register_series(81797, "One Piece", "auto", "Auto (TheTVDB default)")
        available = [("auto", "Auto (TheTVDB default)"), ("official", "Aired Order"), ("alttwo", "Streaming Order")]
        # Choose One Piece → Streaming → confirm → Back.
        with patch.object(runtime, "metadata_profiles", return_value=[profile]), \
             patch.object(runtime, "ensure_profile_cache", return_value=True), \
             patch.object(runtime, "available_episode_orders", return_value=available), \
             patch("builtins.input", side_effect=["1", "3", "y", "0", "2"]):
            self.assertEqual(runtime.episode_order_settings_menu(ROOT), 0)
        self.assertEqual(default_database().get_episode_order(81797), "alttwo")
        self.assertEqual(default_database().get_episode_order_label(81797), "Streaming Order")

    def test_metadata_library_routes_episode_order_selection(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        dummy = {"profile_name": "Dummy", "metadata": {"provider": "thetvdb", "series_id": 1}}
        with patch.object(runtime, "metadata_profiles", return_value=[dummy]), \
             patch.object(runtime, "episode_order_settings_menu", return_value=0) as selector, \
             patch("builtins.input", side_effect=["4", "6"]):
            self.assertEqual(runtime.metadata_library_menu(ROOT), 0)
        selector.assert_called_once_with(ROOT)

    def test_audio_source_lineage_merges_2009_and_2010_remastered_variants(self):
        from kurina.engine import runtime

        def item(i, name, channels):
            return {
                "id": i, "type": "audio", "codec": "FLAC",
                "properties": {
                    "language": "eng", "language_ietf": "en", "track_name": name,
                    "audio_channels": channels, "default_track": False, "forced_track": False,
                },
            }

        plans = []
        for ep in range(1, 74):
            remaster = (
                "2009 5.1 FUNi Remastered Dub [ergiman] - FLAC"
                if ep <= 33 else
                "2010 5.1 FUNi Remastered Dub [ergiman] - FLAC"
            )
            tracks = [
                item(1, "2002 2.0 Original FUNi Dub [ZeroCool] - FLAC", 2),
                item(2, remaster, 6),
            ]
            plan = runtime.EpisodePlan(source=Path(self.tmp.name) / f"ep{ep}.mkv")
            plan.source_json = {"tracks": tracks}
            plan.identity.season, plan.identity.episode = 1, ep
            message = "Ambiguous English audio"
            plan.reviews.append(message)
            plan.ambiguities.append({"label": "English audio", "candidate_ids": [1, 2], "message": message})
            plans.append(plan)

        self.assertEqual(
            runtime.audio_source_family_key(runtime.tracks_from_json(plans[0].source_json)[1]),
            runtime.audio_source_family_key(runtime.tracks_from_json(plans[-1].source_json)[1]),
        )
        total, families = runtime.audio_source_family_stats(plans, "audio:en")
        self.assertEqual(total, 73)
        remastered = next(row for row in families if "Remastered" in row["label"])
        self.assertTrue(remastered["complete"])
        self.assertEqual(remastered["coverage"], 73)
        self.assertEqual(sorted(v["coverage"] for v in remastered["variants"]), [33, 40])
        applied, unresolved = runtime.apply_audio_source_family_preference(plans, "audio:en", remastered["key"])
        self.assertEqual((applied, unresolved), (73, 0))
        self.assertTrue(all("Remastered" in p.roles["audio:en"].name for p in plans))

    def test_saved_complete_audio_family_preference_is_reused_without_prompt(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        from kurina.storage import default_database
        profile = runtime.load_profile(ROOT / "profiles" / "Dragon Ball.json")
        default_database().register_series(76666, "Dragon Ball", "auto", "Auto (TheTVDB default)")

        def item(i, name, channels):
            return {
                "id": i, "type": "audio", "codec": "FLAC",
                "properties": {"language": "eng", "language_ietf": "en", "track_name": name,
                               "audio_channels": channels, "default_track": False, "forced_track": False},
            }
        plans = []
        for ep, year in [(1, "2009"), (2, "2010")]:
            tracks = [
                item(1, "2002 2.0 Original FUNi Dub [ZeroCool] - FLAC", 2),
                item(2, f"{year} 5.1 FUNi Remastered Dub [ergiman] - FLAC", 6),
            ]
            plan = runtime.EpisodePlan(source=Path(self.tmp.name) / f"ep{ep}.mkv")
            plan.source_json = {"tracks": tracks}
            message = "Ambiguous English audio"
            plan.reviews.append(message)
            plan.ambiguities.append({"label": "English audio", "candidate_ids": [1, 2], "message": message})
            plans.append(plan)
        remaster_track = runtime.tracks_from_json(plans[0].source_json)[1]
        family_key = runtime.audio_source_family_key(remaster_track)
        default_database().set_user_decision(76666, "audio_source_family:audio:en", {"family_key": family_key, "label": "FUNi Remastered Dub"})
        with patch("builtins.input", side_effect=AssertionError("saved complete preference should not prompt")):
            unresolved = runtime.resolve_audio_consistency_ambiguities(plans, profile)
        self.assertFalse(unresolved)
        self.assertTrue(all("Remastered" in p.roles["audio:en"].name for p in plans))
        self.assertTrue(all(not p.ambiguities for p in plans))

    def test_selected_tvdb_order_season_name_is_used_for_output_folder(self):
        from kurina.engine import runtime
        from kurina.storage import default_database
        profile = runtime.load_profile(ROOT / "profiles" / "Dragon Ball.json")
        default_database().register_series(76666, "Dragon Ball", "auto", "Auto (TheTVDB default)")
        cache = runtime.metadata_cache_path(ROOT, profile)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({
            "orders": {"official": [{"id": 1, "seasonNumber": 1, "number": 1, "name": "Secret of the Dragon Balls"}]},
            "season_names": {"official": {"1": "Emperor Pilaf Saga"}},
            "season_types": [],
        }), encoding="utf-8")
        identity = runtime.EpisodeIdentity(absolute=1, season=1, episode=1, title="Secret of the Dragon Balls")
        path = runtime.render_output_path(Path(self.tmp.name) / "Dragon Ball", profile, identity)
        self.assertEqual(path.parent.name, "Season 1 - Emperor Pilaf Saga")

    def test_existing_cache_episode_season_name_can_drive_output_folder_without_refresh(self):
        from kurina.engine import runtime
        from kurina.storage import default_database
        profile = runtime.load_profile(ROOT / "profiles" / "Dragon Ball.json")
        default_database().register_series(76666, "Dragon Ball", "auto", "Auto (TheTVDB default)")
        cache = runtime.metadata_cache_path(ROOT, profile)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({
            "orders": {"official": [{"id": 1, "seasonNumber": 1, "number": 1, "name": "Secret", "seasonName": "Emperor Pilaf Saga"}]},
            "season_types": [],
        }), encoding="utf-8")
        identity = runtime.EpisodeIdentity(absolute=1, season=1, episode=1, title="Secret")
        path = runtime.render_output_path(Path(self.tmp.name) / "Dragon Ball", profile, identity)
        self.assertEqual(path.parent.name, "Season 1 - Emperor Pilaf Saga")

    def test_output_folder_falls_back_when_selected_order_has_no_season_name(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "Dragon Ball.json")
        identity = runtime.EpisodeIdentity(absolute=1, season=1, episode=1, title="Secret of the Dragon Balls")
        path = runtime.render_output_path(Path(self.tmp.name) / "Dragon Ball", profile, identity)
        self.assertEqual(path.parent.name, "Season 01")

    def test_later_partial_batch_reuses_existing_season_container(self):
        from kurina.engine import runtime
        profile = runtime.load_profile(ROOT / "profiles" / "Bleach.json")
        output_root = Path(self.tmp.name) / "Kurina Output" / "Bleach"
        existing = output_root / "Season 08"
        existing.mkdir(parents=True)
        first_half = []
        for ep in range(1, 7):
            path = existing / f"Bleach s08e{ep:02d} - First Half {ep}.mkv"
            path.write_bytes(b"first")
            first_half.append(path)

        # Even if metadata now supplies a named Season 8, continuity wins: the
        # second partial batch joins the existing season container.
        original = runtime.season_name_for_output
        runtime.season_name_for_output = lambda _profile, season: "The Fierce Fight Arc" if season == 8 else ""
        try:
            second_half = []
            for ep in range(7, 13):
                identity = runtime.EpisodeIdentity(absolute=151 + ep - 1, season=8, episode=ep, title=f"Second Half {ep}")
                path = runtime.render_output_path(output_root, profile, identity)
                self.assertEqual(path.parent, existing)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"second")
                second_half.append(path)
        finally:
            runtime.season_name_for_output = original

        self.assertTrue(all(path.exists() for path in first_half))
        self.assertTrue(all(path.exists() for path in second_half))
        self.assertEqual(len(list(existing.glob("*.mkv"))), 12)

    def test_managed_output_identity_collision_blocks_different_absolute_episode(self):
        from kurina.engine import runtime
        output_root = Path(self.tmp.name) / "Kurina Output" / "Bleach"
        destination = output_root / "Season 08" / "Bleach s08e01 - Example.mkv"
        destination.parent.mkdir(parents=True)
        destination.write_bytes(b"existing")
        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "Bleach 158.mkv")
        plan.identity = runtime.EpisodeIdentity(absolute=158, season=8, episode=1, title="Example")
        plan.output = destination
        manifest = {"episodes": {"S08E01": {"canonical": {
            "absolute": 151, "season": 8, "episode": 1, "output_path": str(destination)
        }, "history": []}}}
        reason = runtime.managed_output_identity_conflict(plan, manifest)
        self.assertIn("different episode", reason.lower())
        self.assertIn("151", reason)
        self.assertIn("158", reason)

    def test_output_preservation_guard_tracks_untargeted_siblings(self):
        from kurina.engine import runtime
        output_root = Path(self.tmp.name) / "Kurina Output" / "Bleach" / "Season 08"
        output_root.mkdir(parents=True)
        old_a = output_root / "Bleach s08e01.mkv"
        old_b = output_root / "Bleach s08e02.mkv"
        target = output_root / "Bleach s08e03.mkv"
        old_a.write_bytes(b"a")
        old_b.write_bytes(b"b")
        before = runtime.managed_output_snapshot(output_root.parent)
        target.write_bytes(b"c")
        self.assertEqual(runtime.missing_preserved_outputs(before, [target]), [])
        old_b.unlink()
        missing = runtime.missing_preserved_outputs(before, [target])
        self.assertEqual(missing, [str(old_b.resolve())])

    def test_series_preferences_can_forget_saved_audio_source(self):
        from unittest.mock import patch
        from kurina.engine import runtime
        from kurina.storage import default_database
        db = default_database()
        db.register_series(76666, "Dragon Ball", "auto", "Auto (TheTVDB default)")
        db.set_user_decision(76666, "audio_source_family:audio:en", {"family_key": "funi remaster dub", "label": "FUNi Remastered Dub"})
        # Choose Dragon Ball -> forget first pref -> Back from list.
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            self.assertEqual(runtime.series_preferences_menu(), 0)
        self.assertIsNone(db.get_user_decision(76666, "audio_source_family:audio:en"))

    def test_cli_preserves_canonical_top_level_information_architecture(self):
        source = (ROOT / "kurina" / "ui" / "cli.py").read_text(encoding="utf-8")
        for label in ("1 — Remux", "2 — Assess", "3 — Reports", "4 — Settings"):
            self.assertIn(label, source)
        self.assertNotIn("1 — Clean Media", source)

    def test_successful_remux_paths_trigger_managed_output_assessment(self):
        source = (ROOT / "kurina" / "engine" / "runtime.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(source.count('library_root=output_root, scope_choice="batch", post_actions=False'), 2)
        self.assertIn('Remux/normalisation complete. Kurina verified the managed output automatically.', source)


if __name__ == "__main__":
    unittest.main()
