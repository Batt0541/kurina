from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class KurinaV0711IntegrationFixTests(unittest.TestCase):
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

    def _aot_profile_without_romaji_alias(self):
        return {
            "profile_name": "Attack on Titan",
            "show_name": "Attack on Titan",
            "library_name": "Attack on Titan",
            "original_language": "ja",
            "detection_aliases": ["Attack on Titan"],
            "episode_detection": {"mode": "auto", "show_tokens": ["Attack on Titan"]},
            "metadata": {
                "provider": "thetvdb", "series_id": 267440, "generated": True,
                "presentation_name_source": "tvdb:eng", "discovery_alias": "Attack on Titans",
            },
            "series_presentation": {"name": "Attack on Titan", "source": "tvdb:eng"},
            "output": {"location": "central"},
        }

    def test_current_path_can_offer_shingeki_even_if_legacy_profile_never_saved_alias(self):
        from kurina.engine import runtime
        from kurina.storage import default_database
        root = Path(self.tmp.name) / "Manga" / "Shingeki no Kyojin" / "Attack on Titans"
        (root / "Saison 1").mkdir(parents=True)
        profile = self._aot_profile_without_romaji_alias()
        default_database().register_series(267440, "Attack on Titan")
        with patch("builtins.input", return_value="1"):
            self.assertTrue(runtime.maybe_prompt_japanese_series_presentation(profile, root))
        self.assertEqual(profile["library_name"], "Shingeki no Kyojin")
        self.assertEqual(default_database().get_user_decision(267440, "series_presentation_choice")["name"], "Shingeki no Kyojin")

    def test_source_filename_detects_bleach_series_origin_before_plan_mapping(self):
        from kurina.engine import runtime
        profile = {
            "episode_detection": {
                "mode": "absolute", "show_tokens": ["bleach"],
                "max_absolute_episode": 416, "season_counts": [20, 21],
            }
        }
        files = [Path(self.tmp.name) / "Bleach 01 Remaster [V3.3] (BDRip 1080p).mkv"]
        self.assertTrue(runtime.batch_sources_include_series_origin(files, profile))

    def test_s01e01_filename_detects_series_origin(self):
        from kurina.engine import runtime
        profile = {"episode_detection": {"mode": "season_episode", "show_tokens": ["example"]}}
        files = [Path(self.tmp.name) / "Example S01E01.mkv"]
        self.assertTrue(runtime.batch_sources_include_series_origin(files, profile))

    def test_track_refresh_request_round_trip_for_series_without_existing_preferences(self):
        from kurina.engine import runtime
        from kurina.storage import default_database
        db = default_database()
        db.register_series(74796, "Bleach")
        profile = {"metadata": {"series_id": 74796}}
        self.assertFalse(runtime._track_decision_refresh_requested(profile))
        runtime._request_track_decision_refresh(74796)
        self.assertTrue(runtime._track_decision_refresh_requested(profile))
        runtime._clear_track_decision_refresh(profile)
        self.assertFalse(runtime._track_decision_refresh_requested(profile))

    def test_series_preferences_menu_lists_registered_series_even_without_decisions(self):
        from kurina.engine import runtime
        from kurina.storage import default_database
        db = default_database()
        db.register_series(74796, "Bleach")
        db.register_series(81472, "Dragon Ball Z")
        outputs = []
        with patch("builtins.print", side_effect=lambda *a, **k: outputs.append(" ".join(str(x) for x in a))), \
             patch("builtins.input", return_value="3"):
            runtime.series_preferences_menu()
        joined = "\n".join(outputs)
        self.assertIn("Bleach", joined)
        self.assertIn("no saved editorial preferences", joined)


if __name__ == "__main__":
    unittest.main()
