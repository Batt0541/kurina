from __future__ import annotations

import unittest
from unittest.mock import patch


class KurinaV0627PresentationLanguageTests(unittest.TestCase):
    def test_slovak_localisation_is_not_accepted_as_romaji(self):
        from kurina.engine import runtime
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "primary_language": "jpn",
            "translations": {"slk": "Útok na Titány", "jpn": "進撃の巨人"},
            "aliases": ["Útok na Titány", "Shingeki no Kyojin"],
        }
        self.assertEqual(
            runtime.preferred_series_presentation_name(result, fallback_hint="Shingeki no Kyojin"),
            "Shingeki no Kyojin",
        )

    def test_arbitrary_latin_alias_is_not_used_without_trusted_hint(self):
        from kurina.engine import runtime
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "primary_language": "jpn",
            "translations": {"slk": "Útok na Titány", "jpn": "進撃の巨人"},
            "aliases": ["Útok na Titány"],
        }
        self.assertEqual(runtime.preferred_series_presentation_name(result), "")

    def test_language_specific_endpoint_rejects_wrong_locale(self):
        from kurina.engine import runtime
        payload = {"data": {"language": "slk", "name": "Útok na Titány"}}
        self.assertEqual(runtime._language_specific_translation_title(payload, "eng"), "")

    def test_language_specific_endpoint_accepts_english_without_language_field(self):
        from kurina.engine import runtime
        payload = {"data": {"name": "Attack on Titan"}}
        self.assertEqual(runtime._language_specific_translation_title(payload, "eng"), "Attack on Titan")

    def test_legacy_slovak_profile_is_repaired_from_path_romaji_hint(self):
        from kurina.engine import runtime
        profile = {
            "profile_name": "進撃の巨人",
            "show_name": "Útok na Titány",
            "library_name": "Útok na Titány",
            "original_language": "ja",
            "output": {"location": "central"},
            "metadata": {"provider": "thetvdb", "series_id": 267440, "generated": True},
        }
        runtime.ensure_latin_generated_profile_name(profile, fallback_hint="Shingeki no Kyojin")
        self.assertEqual(profile["library_name"], "Shingeki no Kyojin")
        self.assertEqual(profile["metadata"]["presentation_name_source"], "identity-hint")

    def test_legacy_slovak_profile_is_promoted_to_explicit_english_when_available(self):
        from kurina.engine import runtime
        profile = {
            "profile_name": "進撃の巨人",
            "show_name": "Útok na Titány",
            "library_name": "Útok na Titány",
            "original_language": "ja",
            "output": {"location": "central"},
            "metadata": {"provider": "thetvdb", "series_id": 267440, "generated": True},
        }
        with patch.object(runtime, "fetch_tvdb_series_presentation_title", return_value="Attack on Titan"):
            ok, token = runtime._ensure_generated_series_presentation(profile, token="token", fallback_hint="Shingeki no Kyojin")
        self.assertTrue(ok)
        self.assertEqual(token, "token")
        self.assertEqual(profile["library_name"], "Attack on Titan")
        self.assertEqual(profile["metadata"]["presentation_name_source"], "tvdb:eng")

    def test_embedded_slovak_episode_translation_does_not_replace_japanese_title(self):
        from kurina.engine import runtime
        row = {
            "id": 101,
            "seasonNumber": 1,
            "number": 1,
            "name": "二千年後の君へ",
            "translations": {"slk": "Tebe, o 2000 rokov", "jpn": "二千年後の君へ"},
        }
        orders = {"official": [row]}
        with patch.object(runtime, "fetch_tvdb_episode_presentation_title", return_value="To You, in 2000 Years") as fetch:
            runtime.enforce_latin_episode_presentation_titles("token", orders, "eng")
        fetch.assert_called_once()
        self.assertEqual(row["name"], "To You, in 2000 Years")


if __name__ == "__main__":
    unittest.main()
