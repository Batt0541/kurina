from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class KurinaV0625SeriesIdentityBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        self.tmp.cleanup()

    def test_path_walk_skips_french_season_and_stops_before_manga_collection(self):
        from kurina.engine import runtime

        season = (
            Path(self.tmp.name)
            / "Downloads"
            / "Manga"
            / "Shingeki no Kyojin"
            / "Attack on Titans"
            / "Saison 1"
        )
        season.mkdir(parents=True)
        hints = runtime.series_folder_identity_candidates(season)
        self.assertEqual([h.title for h in hints], ["Attack on Titans", "Shingeki no Kyojin"])

    def test_user_model_generic_episode_then_season_then_series_parent_found(self):
        from kurina.engine import runtime

        season = Path(self.tmp.name) / "Downloads" / "Manga" / "Attack on Titan" / "Season 1"
        season.mkdir(parents=True)
        (season / "S01E01.mkv").write_bytes(b"x")

        attack = {
            "profile_name": "Attack on Titan",
            "show_name": "Attack on Titan",
            "episode_detection": {"show_tokens": ["Attack on Titan"]},
            "detection_aliases": ["Attack on Titan", "Shingeki no Kyojin"],
        }

        def match_profile(_script_dir, hint):
            return attack if hint.title == "Attack on Titan" else None

        with patch.object(runtime, "profile_for_series_identity_hint", side_effect=match_profile), \
             patch.object(runtime, "ensure_profile_cache", return_value=True):
            profile, hints = runtime.resolve_series_from_folder_path_context(
                Path(self.tmp.name), season, require_selected_order=False
            )

        self.assertIs(profile, attack)
        self.assertEqual(hints[0].title, "Attack on Titan")
        self.assertNotIn("Season 1", [h.title for h in hints])
        self.assertNotIn("Manga", [h.title for h in hints])

    def test_shingeki_parent_alias_can_resolve_attack_on_titan_without_sibling_scan(self):
        from kurina.engine import runtime

        season = (
            Path(self.tmp.name)
            / "Downloads"
            / "Manga"
            / "Shingeki no Kyojin"
            / "Attack on Titans"
            / "Saison 1"
        )
        season.mkdir(parents=True)
        result = {
            "_series_id": 267440,
            "name": "Attack on Titan",
            "year": "2013",
            "aliases": ["Shingeki no Kyojin"],
            "primary_language": "jpn",
        }
        generated = {
            "profile_name": "Attack on Titan",
            "show_name": "Attack on Titan",
            "metadata": {"generated": True, "series_id": 267440},
        }
        queries = []

        def search(_token, query, limit=50):
            queries.append(query)
            return [result]

        with patch.object(runtime, "profile_for_series_identity_hint", return_value=None), \
             patch.object(runtime, "get_tvdb_token", return_value="token"), \
             patch.object(runtime, "tvdb_search_series", side_effect=search), \
             patch.object(runtime, "create_generated_profile", return_value=generated) as create, \
             patch.object(runtime, "update_profile_metadata", return_value=Path(self.tmp.name) / "cache.json"), \
             patch.object(runtime, "ensure_profile_cache", return_value=True):
            profile, _hints = runtime.resolve_series_from_folder_path_context(
                Path(self.tmp.name), season, require_selected_order=False
            )

        self.assertIs(profile, generated)
        self.assertEqual(queries[:2], ["Attack on Titans", "Shingeki no Kyojin"])
        # The matched folder label is passed only as a Latin/romaji fallback; English provider translations still win.
        create.assert_called_once_with(Path(self.tmp.name), result, library_name="Shingeki no Kyojin")

    def test_assessment_never_recursively_detects_parent_folder_media(self):
        from kurina.engine import runtime

        selected = Path(self.tmp.name) / "Manga" / "Attack on Titan" / "Season 1"
        selected.mkdir(parents=True)
        profile = {"profile_name": "Attack on Titan", "show_name": "Attack on Titan"}

        with patch.object(runtime, "resolve_series_from_filename_evidence", return_value=(None, None)), \
             patch.object(runtime, "detect_profile_for_folder", return_value=(None, 0.0, [])) as detect, \
             patch.object(runtime, "resolve_series_from_folder_path_context", return_value=(profile, [])):
            resolved = runtime.resolve_assessment_profile(Path(self.tmp.name), selected)

        self.assertIs(resolved, profile)
        detect.assert_called_once_with(Path(self.tmp.name), selected)

    def test_parent_with_bleach_media_cannot_contaminate_selected_attack_tree(self):
        from kurina.engine import runtime

        manga = Path(self.tmp.name) / "Manga"
        attack = manga / "Shingeki no Kyojin" / "Attack on Titan" / "Season 1"
        bleach = manga / "Bleach" / "Season 1"
        attack.mkdir(parents=True)
        bleach.mkdir(parents=True)
        (attack / "S01E01.mkv").write_bytes(b"a")
        for ep in range(1, 8):
            (bleach / f"Bleach S01E{ep:02d}.mkv").write_bytes(b"b")

        # The configured-profile detector is allowed to inspect only the selected subtree.
        # The sibling Bleach files therefore cannot contribute any score.
        bleach_profile = {
            "profile_name": "Bleach",
            "show_name": "Bleach",
            "episode_detection": {"show_tokens": ["Bleach"]},
            "detection_aliases": ["Bleach"],
        }
        with patch.object(runtime, "load_available_profiles", return_value=[(Path("Bleach.json"), bleach_profile)]):
            detected, confidence, ranking = runtime.detect_profile_for_folder(Path(self.tmp.name), attack)

        self.assertIsNone(detected)
        self.assertEqual(confidence, 0.0)
        self.assertEqual(ranking, [])


if __name__ == "__main__":
    unittest.main()
