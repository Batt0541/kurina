from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class KurinaV070FoundationTests(unittest.TestCase):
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

    def test_path_evidence_is_nearest_first_and_has_provenance(self):
        from kurina.application.series import collect_path_identity_hints
        from kurina.domain.identity import EvidenceKind

        folder = Path(self.tmp.name) / "Manga" / "Shingeki no Kyojin" / "Attack on Titans" / "Saison 1"
        folder.mkdir(parents=True)
        hints = collect_path_identity_hints(folder)
        self.assertEqual([h.title for h in hints], ["Attack on Titans", "Shingeki no Kyojin"])
        self.assertEqual([h.ancestor_distance for h in hints], [1, 2])
        self.assertTrue(all(h.kind is EvidenceKind.PATH_COMPONENT for h in hints))
        self.assertTrue(all(h.path is not None for h in hints))

    def test_path_evidence_never_reads_sibling_media(self):
        from kurina.application.series import collect_path_identity_hints

        manga = Path(self.tmp.name) / "Manga"
        selected = manga / "Shingeki no Kyojin" / "Season 1"
        bleach = manga / "Bleach" / "Season 1"
        selected.mkdir(parents=True)
        bleach.mkdir(parents=True)
        for n in range(1, 10):
            (bleach / f"Bleach S01E{n:02d}.mkv").write_bytes(b"x")
        self.assertEqual([h.title for h in collect_path_identity_hints(selected)], ["Shingeki no Kyojin"])

    def test_domain_and_application_layers_do_not_depend_on_runtime(self):
        for base in (ROOT / "kurina" / "domain", ROOT / "kurina" / "application"):
            for path in base.glob("*.py"):
                source = path.read_text(encoding="utf-8")
                self.assertNotIn("kurina.engine", source, path.name)
                self.assertNotIn("engine.runtime", source, path.name)

    def test_presentation_policy_can_choose_english_first(self):
        from kurina.domain.presentation import JapaneseNamePreference, choose_series_presentation

        result = choose_series_presentation(
            original_language="ja",
            english_candidates=["Attack on Titan"],
            trusted_identity_hints=["Shingeki no Kyojin"],
            japanese_preference=JapaneseNamePreference.ENGLISH_THEN_ROMAJI,
        )
        self.assertEqual(result.value, "Attack on Titan")
        self.assertEqual(result.source.value, "tvdb:eng")

    def test_presentation_policy_can_choose_romaji_first(self):
        from kurina.domain.presentation import JapaneseNamePreference, choose_series_presentation

        result = choose_series_presentation(
            original_language="ja",
            english_candidates=["Attack on Titan"],
            trusted_identity_hints=["Shingeki no Kyojin"],
            japanese_preference=JapaneseNamePreference.ROMAJI_THEN_ENGLISH,
        )
        self.assertEqual(result.value, "Shingeki no Kyojin")
        self.assertEqual(result.source.value, "identity-hint")

    def test_arbitrary_latin_localisation_cannot_enter_japanese_presentation(self):
        from kurina.domain.presentation import JapaneseNamePreference, choose_series_presentation

        result = choose_series_presentation(
            original_language="ja",
            provider_candidates=["Útok na Titány", "L'Attaque des Titans"],
            japanese_preference=JapaneseNamePreference.ROMAJI_THEN_ENGLISH,
        )
        self.assertIsNone(result)

    def test_global_default_remains_english_first_for_library_stability(self):
        from kurina.engine import runtime
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "primary_language": "jpn",
            "translations": {"eng": "Attack on Titan", "jpn": "進撃の巨人"},
        }
        self.assertEqual(runtime.preferred_series_presentation_name(result, "Shingeki no Kyojin"), "Attack on Titan")

    def test_user_can_make_romaji_first_without_changing_tvdb_identity(self):
        from kurina.engine import runtime
        settings = runtime.load_user_settings()
        settings["japanese_series_name_preference"] = "romaji_then_english"
        runtime.save_user_settings(settings)
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "primary_language": "jpn",
            "translations": {"eng": "Attack on Titan", "jpn": "進撃の巨人"},
        }
        self.assertEqual(runtime.preferred_series_presentation_name(result, "Shingeki no Kyojin"), "Shingeki no Kyojin")
        self.assertEqual(result["_series_id"], 267440)

    def test_romaji_preference_can_switch_existing_english_profile_from_trusted_discovery_alias(self):
        from kurina.engine import runtime
        settings = runtime.load_user_settings()
        settings["japanese_series_name_preference"] = "romaji_then_english"
        runtime.save_user_settings(settings)
        profile = {
            "profile_name": "Attack on Titan",
            "show_name": "Attack on Titan",
            "library_name": "Attack on Titan",
            "original_language": "ja",
            "output": {"location": "central"},
            "metadata": {
                "provider": "thetvdb", "series_id": 267440, "generated": True,
                "presentation_name_source": "tvdb:eng", "discovery_alias": "Shingeki no Kyojin",
            },
        }
        with patch.object(runtime, "fetch_tvdb_series_presentation_title") as fetch:
            ok, _ = runtime._ensure_generated_series_presentation(profile, token="token")
        self.assertTrue(ok)
        fetch.assert_not_called()
        self.assertEqual(profile["library_name"], "Shingeki no Kyojin")
        self.assertEqual(profile["metadata"]["presentation_name_source"], "identity-hint")

    def test_profile_contract_detects_identity_mismatch(self):
        from kurina.application.contracts import validate_series_profile_contract
        profile = {
            "profile_name": "Attack on Titan", "library_name": "Attack on Titan", "original_language": "ja",
            "metadata": {"provider": "thetvdb", "series_id": 267440, "generated": True, "presentation_name_source": "tvdb:eng"},
            "series_identity": {"provider": "thetvdb", "provider_series_id": 999999, "original_language": "ja"},
        }
        codes = {i.code for i in validate_series_profile_contract(profile)}
        self.assertIn("identity.provider_id_mismatch", codes)

    def test_profile_contract_rejects_native_script_as_japanese_library_name(self):
        from kurina.application.contracts import validate_series_profile_contract
        profile = {
            "profile_name": "進撃の巨人", "library_name": "進撃の巨人", "original_language": "ja",
            "metadata": {"provider": "thetvdb", "series_id": 267440, "generated": True, "presentation_name_source": "tvdb:eng"},
        }
        codes = {i.code for i in validate_series_profile_contract(profile)}
        self.assertIn("presentation.non_latin_japanese", codes)

    def test_valid_generated_japanese_profile_satisfies_contract(self):
        from kurina.application.contracts import validate_series_profile_contract
        profile = {
            "profile_name": "Attack on Titan", "library_name": "Shingeki no Kyojin", "original_language": "ja",
            "metadata": {
                "provider": "thetvdb", "series_id": 267440, "generated": True,
                "presentation_name_source": "identity-hint", "presentation_preference": "romaji_then_english",
            },
            "series_identity": {"provider": "thetvdb", "provider_series_id": 267440, "original_language": "ja"},
        }
        self.assertEqual(validate_series_profile_contract(profile), [])

    def test_mutation_guard_rejects_destination_outside_managed_output(self):
        from kurina.domain.safety import MutationKind, MutationRequest, SafetyViolation, assert_managed_mutation
        root = Path(self.tmp.name) / "Kurina Output"
        source = Path(self.tmp.name) / "Source" / "episode.mkv"
        with self.assertRaises(SafetyViolation):
            assert_managed_mutation(MutationRequest(
                MutationKind.CREATE_OUTPUT, source, Path(self.tmp.name) / "Library" / "episode.mkv", root
            ))

    def test_mutation_guard_rejects_network_destination_even_inside_root(self):
        from kurina.domain.safety import MutationKind, MutationRequest, SafetyViolation, assert_managed_mutation
        root = Path(self.tmp.name) / "Kurina Output"
        with self.assertRaises(SafetyViolation):
            assert_managed_mutation(MutationRequest(
                MutationKind.CREATE_OUTPUT, Path(self.tmp.name) / "src.mkv", root / "Show" / "ep.mkv", root, True
            ))

    def test_runtime_plan_guard_is_below_workflow_but_above_protected_processing_core(self):
        from kurina.engine import runtime
        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "Source" / "x.mkv")
        plan.output = Path(self.tmp.name) / "Outside" / "x.mkv"
        with self.assertRaises(runtime.SafetyViolation):
            runtime.assert_plan_destination_is_managed(plan, Path(self.tmp.name) / "Kurina Output")

    def test_corrupt_persistent_settings_fail_closed_instead_of_silently_resetting_output(self):
        from kurina.storage import SettingsError
        from kurina.storage import settings as settings_module
        path = settings_module.settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not-json", encoding="utf-8")
        with self.assertRaises(SettingsError):
            settings_module.load_user_settings()

    def test_settings_save_is_atomic_and_leaves_valid_json(self):
        from kurina.storage import settings as settings_module
        expected = settings_module.default_settings()
        expected["output_root"] = str(Path(self.tmp.name) / "Kurina Output")
        settings_module.save_user_settings(expected)
        self.assertEqual(settings_module.load_user_settings()["output_root"], expected["output_root"])
        leftovers = list(settings_module.settings_dir().glob("settings.*.tmp"))
        self.assertEqual(leftovers, [])

    def test_profile_contract_detects_explicit_presentation_mismatch(self):
        from kurina.application.contracts import validate_series_profile_contract
        profile = {
            "profile_name": "Attack on Titan", "library_name": "Attack on Titan", "original_language": "ja",
            "metadata": {"provider": "thetvdb", "series_id": 267440, "generated": True, "presentation_name_source": "tvdb:eng"},
            "series_identity": {"provider": "thetvdb", "provider_series_id": 267440, "original_language": "ja"},
            "series_presentation": {"name": "Shingeki no Kyojin", "source": "identity-hint", "preference": "romaji_then_english"},
        }
        codes = {issue.code for issue in validate_series_profile_contract(profile)}
        self.assertIn("presentation.name_mismatch", codes)
        self.assertIn("presentation.source_mismatch", codes)

    def test_profile_contract_detects_provider_mismatch(self):
        from kurina.application.contracts import validate_series_profile_contract
        profile = {
            "show_name": "Example",
            "metadata": {"provider": "thetvdb", "series_id": 123},
            "series_identity": {"provider": "other-provider", "provider_series_id": 123},
        }
        codes = {issue.code for issue in validate_series_profile_contract(profile)}
        self.assertIn("identity.provider_mismatch", codes)

    def test_database_v2_migrates_additively_to_v3_without_losing_series_state(self):
        from kurina.storage.database import KurinaDatabase
        db_path = Path(self.tmp.name) / "legacy.db"
        con = sqlite3.connect(db_path)
        con.executescript("""
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta VALUES('schema_version','2');
            CREATE TABLE series (
                series_id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL DEFAULT 'thetvdb', provider_series_id INTEGER,
                display_name TEXT NOT NULL, episode_order TEXT NOT NULL DEFAULT 'auto',
                episode_order_label TEXT NOT NULL DEFAULT 'Auto (TheTVDB default)',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                UNIQUE(provider, provider_series_id)
            );
            INSERT INTO series(provider,provider_series_id,display_name,episode_order,episode_order_label,created_at,updated_at)
            VALUES('thetvdb',267440,'Attack on Titan','official','Aired Order','x','x');
        """)
        con.commit(); con.close()
        db = KurinaDatabase(db_path)
        with db.connect() as con2:
            row = con2.execute("SELECT * FROM series WHERE provider_series_id=267440").fetchone()
            cols = {r[1] for r in con2.execute("PRAGMA table_info(series)").fetchall()}
        self.assertEqual(row["display_name"], "Attack on Titan")
        self.assertEqual(row["episode_order"], "official")
        self.assertTrue({"provider_name", "original_language", "presentation_source", "presentation_preference"} <= cols)
        self.assertEqual(db.get_meta("schema_version"), "3")

    def test_database_records_identity_and_presentation_separately(self):
        from kurina.storage.database import KurinaDatabase
        db = KurinaDatabase(Path(self.tmp.name) / "kurina.db")
        db.register_series(
            267440, "Shingeki no Kyojin", provider_name="進撃の巨人", original_language="ja",
            presentation_source="identity-hint", presentation_preference="romaji_then_english",
        )
        row = db.series_rows()[0]
        self.assertEqual(row["provider_name"], "進撃の巨人")
        self.assertEqual(row["display_name"], "Shingeki no Kyojin")
        self.assertEqual(row["presentation_source"], "identity-hint")

    def test_media_models_are_domain_types_exposed_through_compat_runtime(self):
        from kurina.domain.media import EpisodeIdentity, EpisodePlan, TitleDB, Track
        from kurina.engine import runtime
        self.assertIs(runtime.EpisodeIdentity, EpisodeIdentity)
        self.assertIs(runtime.EpisodePlan, EpisodePlan)
        self.assertIs(runtime.TitleDB, TitleDB)
        self.assertIs(runtime.Track, Track)

    def test_domain_public_api_preserves_recovery_models(self):
        import kurina.domain as domain
        from kurina.domain.recovery import RecoveryDecision, RecoveryEvidence, RecoveryIdentity
        self.assertIs(domain.RecoveryDecision, RecoveryDecision)
        self.assertIs(domain.RecoveryEvidence, RecoveryEvidence)
        self.assertIs(domain.RecoveryIdentity, RecoveryIdentity)

    def test_expected_episode_is_a_domain_model_exposed_through_compat_runtime(self):
        from kurina.domain.media import ExpectedEpisode
        from kurina.engine import runtime
        self.assertIs(runtime.ExpectedEpisode, ExpectedEpisode)
        self.assertEqual(ExpectedEpisode(1, 2, "Title").key, "S01E02")

    def test_ui_depends_on_engine_adapter_not_runtime_module(self):
        source = (ROOT / "kurina" / "ui" / "cli.py").read_text(encoding="utf-8")
        self.assertNotIn("from kurina.engine import runtime", source)
        self.assertIn("from kurina.adapters import EngineAdapter", source)

    def test_canonical_runtime_entrypoint_delegates_to_ui_instead_of_having_second_menu(self):
        source = (ROOT / "kurina" / "engine" / "runtime.py").read_text(encoding="utf-8")
        start = source.index("def interactive_main()")
        end = source.index("# ---------- developer/test CLI ----------", start)
        block = source[start:end]
        self.assertIn("from kurina.ui.cli import run", block)
        self.assertNotIn("Main menu:", block)

    def test_generated_profile_persists_explicit_identity_and_presentation_objects(self):
        from kurina.engine import runtime
        result = {
            "_series_id": 267440,
            "name": "進撃の巨人",
            "primary_language": "jpn",
            "translations": {"eng": "Attack on Titan", "jpn": "進撃の巨人"},
            "aliases": ["Shingeki no Kyojin"],
        }
        with patch.object(runtime, "profile_for_tvdb_id", return_value=None):
            profile = runtime.create_generated_profile(ROOT, result, library_name="Shingeki no Kyojin")
        self.assertEqual(profile["series_identity"]["provider_series_id"], 267440)
        self.assertEqual(profile["series_identity"]["provider_name"], "進撃の巨人")
        self.assertEqual(profile["series_presentation"]["name"], "Attack on Titan")
        self.assertEqual(profile["series_presentation"]["source"], "tvdb:eng")

    def test_per_series_preference_can_override_global_preference(self):
        from kurina.engine import runtime
        from kurina.storage import default_database
        settings = runtime.load_user_settings()
        settings["japanese_series_name_preference"] = "english_then_romaji"
        runtime.save_user_settings(settings)
        db = default_database()
        db.register_series(267440, "Attack on Titan")
        db.set_user_decision(267440, "series_name_preference", {"value": "romaji_then_english"})
        profile = {"metadata": {"series_id": 267440}}
        self.assertEqual(runtime.japanese_series_name_preference(profile).value, "romaji_then_english")


if __name__ == "__main__":
    unittest.main()
