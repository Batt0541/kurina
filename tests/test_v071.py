from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class KurinaV071DecisionRefreshTests(unittest.TestCase):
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
        import kurina.storage.database as dbmod
        dbmod._default_db = None
        self.tmp.cleanup()

    def test_default_japanese_title_behaviour_asks_once_per_series(self):
        from kurina.storage.settings import default_settings
        self.assertTrue(default_settings()["japanese_series_name_prompt"])

    def test_japanese_series_prompt_prefers_exact_known_path_alias_and_remembers_choice(self):
        from kurina.engine import runtime
        from kurina.storage import default_database

        root = Path(self.tmp.name) / "Manga" / "Shingeki no Kyojin" / "Attack on Titans" / "Saison 1"
        root.mkdir(parents=True)
        profile = {
            "profile_name": "Attack on Titan",
            "show_name": "Attack on Titan",
            "library_name": "Attack on Titan",
            "original_language": "ja",
            "detection_aliases": ["Attack on Titan", "Shingeki no Kyojin"],
            "metadata": {
                "provider": "thetvdb", "series_id": 267440, "generated": True,
                "presentation_name_source": "tvdb:eng", "discovery_alias": "Attack on Titans",
            },
            "series_presentation": {"name": "Attack on Titan", "source": "tvdb:eng"},
            "output": {"location": "central"},
        }
        default_database().register_series(267440, "Attack on Titan")
        with patch("builtins.input", return_value="1"):
            self.assertTrue(runtime.maybe_prompt_japanese_series_presentation(profile, root))
        self.assertEqual(profile["library_name"], "Shingeki no Kyojin")
        saved = default_database().get_user_decision(267440, "series_presentation_choice")
        self.assertEqual(saved["name"], "Shingeki no Kyojin")

    def test_force_review_turns_unique_score_into_explicit_choice(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan, Track

        def track(i, name):
            return Track(i, "subtitles", "fre", "fr", name, False, False, False, False, False, "ASS", None, None, {})
        plan = EpisodePlan(source=Path(self.tmp.name) / "ep.mkv")
        candidates = [track(1, "Français (lost108 + modif)"), track(2, "Français (Other)")]
        chosen = runtime.choose_unique_best(candidates, lambda t: 100 if t.id == 1 else 0, "full Français subtitles", plan)
        self.assertEqual(chosen.id, 1)
        plan2 = EpisodePlan(source=plan.source)
        chosen2 = runtime.choose_unique_best(candidates, lambda t: 100 if t.id == 1 else 0, "full Français subtitles", plan2, force_review=True)
        self.assertIsNone(chosen2)
        self.assertEqual(plan2.ambiguities[0]["candidate_ids"], [1, 2])

    def test_batch_origin_detects_s01e01(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan
        p = EpisodePlan(source=Path(self.tmp.name) / "ep.mkv")
        p.identity.season, p.identity.episode = 1, 1
        self.assertTrue(runtime.batch_includes_series_origin([p]))
        p.identity.episode = 2
        self.assertFalse(runtime.batch_includes_series_origin([p]))

    def test_subtitle_source_choice_is_remembered_and_reused(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan, Track
        from kurina.storage import default_database

        default_database().register_series(74796, "Bleach")
        profile = {"metadata": {"series_id": 74796}}
        a = Track(1, "subtitles", "fre", "fr", "Français (lost108 + modif)", False, False, False, False, False, "ASS", None, None, {})
        b = Track(2, "subtitles", "fre", "fr", "Français (ADN)", False, False, False, False, False, "ASS", None, None, {})
        runtime._save_role_source_preference(profile, "sub_full:fr", b)
        plan = EpisodePlan(source=Path(self.tmp.name) / "ep.mkv")
        selected = runtime._apply_saved_subtitle_preference([a, b], profile, "sub_full:fr", plan)
        self.assertEqual([t.id for t in selected], [2])
        self.assertTrue(any("remembered" in x.lower() for x in plan.info))

    def test_explicit_series_name_choice_outranks_global_policy(self):
        from kurina.engine import runtime
        from kurina.storage import default_database
        default_database().register_series(267440, "Attack on Titan")
        default_database().set_user_decision(267440, "series_presentation_choice", {"name": "Shingeki no Kyojin", "source": "user-choice"})
        profile = {
            "profile_name": "Attack on Titan", "show_name": "Attack on Titan", "library_name": "Attack on Titan",
            "original_language": "ja", "output": {"location": "central"},
            "metadata": {"provider": "thetvdb", "series_id": 267440, "generated": True, "presentation_name_source": "tvdb:eng"},
        }
        ok, _ = runtime._ensure_generated_series_presentation(profile, token=None)
        self.assertTrue(ok)
        self.assertEqual(profile["library_name"], "Shingeki no Kyojin")
        self.assertEqual(profile["metadata"]["presentation_name_source"], "user-choice")

    def test_series_baseline_ignores_saved_audio_preference_and_prompts_again(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan

        plan = EpisodePlan(source=Path(self.tmp.name) / "ep.mkv")
        plan.ambiguities.append({"label": "English audio", "candidate_ids": [1, 2], "message": "choose"})
        families = [
            {"key": "old", "label": "Old remembered source", "coverage": 1, "complete": True, "variants": []},
            {"key": "new", "label": "New source", "coverage": 1, "complete": True, "variants": []},
        ]
        with patch.object(runtime, "audio_source_family_stats", return_value=(1, families)), \
             patch.object(runtime, "_load_saved_audio_source_preference") as load_saved, \
             patch.object(runtime, "apply_audio_source_family_preference", return_value=(1, 0)) as apply_pref, \
             patch.object(runtime, "_save_audio_source_preference") as save_pref, \
             patch("builtins.input", return_value="2"):
            unresolved = runtime.resolve_audio_consistency_ambiguities(
                [plan], {"profile_name": "Example"}, reuse_saved_preferences=False
            )
        self.assertEqual(unresolved, set())
        load_saved.assert_not_called()
        apply_pref.assert_called_once_with([plan], "audio:en", "new")
        save_pref.assert_called_once()

    def test_subtitle_family_choice_can_propagate_across_episode_track_ids(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan

        def item(track_id, name):
            return {
                "id": track_id, "type": "subtitles", "codec": "SubStationAlpha",
                "properties": {"language": "fre", "language_ietf": "fr", "track_name": name},
            }

        p1 = EpisodePlan(source=Path(self.tmp.name) / "e01.mkv")
        p1.source_json = {"tracks": [item(3, "Français (ADN)"), item(7, "Français (lost108 + modif)")]}
        p1.ambiguities.append({"label": "full Français subtitles", "candidate_ids": [3, 7], "message": "a"})
        p1.reviews.append("a")

        p2 = EpisodePlan(source=Path(self.tmp.name) / "e02.mkv")
        p2.source_json = {"tracks": [item(11, "Français (lost108 + modif)"), item(14, "Français (ADN)")]}
        p2.ambiguities.append({"label": "full Français subtitles", "candidate_ids": [11, 14], "message": "b"})
        p2.reviews.append("b")

        applied = runtime._apply_subtitle_family_to_pending_ambiguities(
            [p1, p2], "sub_full:fr", runtime.subtitle_source_family_key(runtime.tracks_from_json(p1.source_json)[0])
        )
        self.assertEqual(applied, 2)
        self.assertEqual(p1.roles["sub_full:fr"].name, "Français (ADN)")
        self.assertEqual(p2.roles["sub_full:fr"].name, "Français (ADN)")
        self.assertFalse(p1.ambiguities)
        self.assertFalse(p2.ambiguities)


if __name__ == "__main__":
    unittest.main()
