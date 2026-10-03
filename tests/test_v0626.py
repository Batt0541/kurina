from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class KurinaV0626LatinPresentationTests(unittest.TestCase):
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

    def test_series_presentation_prefers_english_translation_over_native_script(self):
        from kurina.engine import runtime
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "translations": {"jpn": "進撃の巨人", "eng": "Attack on Titan"},
            "aliases": ["Shingeki no Kyojin"],
        }
        self.assertEqual(runtime.preferred_series_presentation_name(result), "Attack on Titan")

    def test_series_translation_endpoint_can_promote_romaji_profile_to_english(self):
        from kurina.engine import runtime

        def fake_http(path, *, token=None, **_kwargs):
            self.assertEqual(path, "/series/267440/translations/eng")
            return {"data": {"name": "Attack on Titan"}}

        with patch.object(runtime, "tvdb_http", side_effect=fake_http):
            self.assertEqual(
                runtime.fetch_tvdb_series_presentation_title("token", 267440, "eng"),
                "Attack on Titan",
            )

    def test_series_presentation_falls_back_to_romaji_alias(self):
        from kurina.engine import runtime
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "primary_language": "jpn",
            "aliases": ["Shingeki no Kyojin"],
        }
        self.assertEqual(
            runtime.preferred_series_presentation_name(result, fallback_hint="Shingeki no Kyojin"),
            "Shingeki no Kyojin",
        )

    def test_numeric_latin_safe_series_title_is_preserved(self):
        from kurina.engine import runtime
        self.assertTrue(runtime._is_latin_presentation_text("1883"))
        self.assertFalse(runtime._is_latin_presentation_text("進撃の巨人"))
        self.assertTrue(runtime._is_latin_presentation_text("Shingeki no Kyojin"))

    def test_generated_profile_uses_english_library_name_but_keeps_provider_identity(self):
        from kurina.engine import runtime
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "name_translated": "Attack on Titan",
            "translations": {"eng": "Attack on Titan", "jpn": "進撃の巨人"},
            "aliases": ["Shingeki no Kyojin"],
            "primary_language": "jpn",
        }
        with patch.object(runtime, "profile_for_tvdb_id", return_value=None):
            profile = runtime.create_generated_profile(ROOT, result, library_name="Shingeki no Kyojin")
        self.assertIsNotNone(profile)
        assert profile is not None
        self.assertEqual(profile["library_name"], "Attack on Titan")
        self.assertEqual(profile["show_name"], "Attack on Titan")
        self.assertEqual(profile["profile_name"], "Attack on Titan")
        self.assertEqual(profile["metadata"]["provider_name"], "進撃の巨人")
        self.assertIn("Shingeki no Kyojin", profile["detection_aliases"])

    def test_old_generated_profile_with_native_script_is_healed_from_romaji_alias(self):
        from kurina.engine import runtime
        profile_dir = runtime.generated_profile_dir()
        profile_dir.mkdir(parents=True, exist_ok=True)
        path = profile_dir / "attack-267440.json"
        data = json.loads((ROOT / "profiles" / "TEMPLATE - Copy Me.json").read_text(encoding="utf-8"))
        data.update({
            "profile_name": "進撃の巨人",
            "show_name": "進撃の巨人",
            "library_name": "進撃の巨人",
            "original_language": "ja",
            "detection_aliases": ["進撃の巨人", "Shingeki no Kyojin"],
            "episode_detection": {"mode": "auto", "show_tokens": ["進撃の巨人", "Shingeki no Kyojin"]},
            "metadata": {"provider": "thetvdb", "series_id": 267440, "generated": True},
        })
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        profile = runtime.load_profile(path)
        runtime.ensure_latin_generated_profile_name(profile, fallback_hint="Shingeki no Kyojin")
        self.assertEqual(profile["library_name"], "Shingeki no Kyojin")
        self.assertEqual(profile["show_name"], "Shingeki no Kyojin")
        persisted = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(persisted["library_name"], "Shingeki no Kyojin")

    def test_japanese_episode_title_is_replaced_by_english_translation_in_all_orders(self):
        from kurina.engine import runtime
        official = {"id": 101, "seasonNumber": 1, "number": 1, "name": "二千年後の君へ"}
        alternate = {"id": 101, "seasonNumber": 1, "number": 1, "name": "二千年後の君へ"}
        orders = {"official": [official], "alternate": [alternate]}

        def fake_http(path, *, token=None, **_kwargs):
            self.assertIn("/episodes/101/translations/", path)
            return {"data": {"name": "To You, in 2000 Years"}}

        with patch.object(runtime, "tvdb_http", side_effect=fake_http):
            runtime.enforce_latin_episode_presentation_titles("token", orders, "eng")
        self.assertEqual(official["name"], "To You, in 2000 Years")
        self.assertEqual(alternate["name"], "To You, in 2000 Years")

    def test_english_title_embedded_in_episode_translation_metadata_avoids_network_lookup(self):
        from kurina.engine import runtime
        row = {
            "id": 101,
            "seasonNumber": 1,
            "number": 1,
            "name": "二千年後の君へ",
            "translations": {"eng": "To You, in 2000 Years", "jpn": "二千年後の君へ"},
        }
        orders = {"official": [row]}
        with patch.object(runtime, "fetch_tvdb_episode_presentation_title") as fetch:
            runtime.enforce_latin_episode_presentation_titles("token", orders, "eng")
        fetch.assert_not_called()
        self.assertEqual(row["name"], "To You, in 2000 Years")

    def test_missing_latin_episode_translation_fails_closed(self):
        from kurina.engine import runtime
        orders = {"official": [{"id": 101, "seasonNumber": 1, "number": 1, "name": "二千年後の君へ"}]}
        with patch.object(runtime, "fetch_tvdb_episode_presentation_title", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "stopped rather than write non-Latin filenames"):
                runtime.enforce_latin_episode_presentation_titles("token", orders, "eng")

    def test_stale_cached_native_script_titles_are_detected(self):
        from kurina.engine import runtime
        self.assertTrue(runtime._order_rows_need_latin_refresh([{"name": "二千年後の君へ"}]))
        self.assertFalse(runtime._order_rows_need_latin_refresh([{"name": "To You, in 2000 Years"}]))


if __name__ == "__main__":
    unittest.main()
