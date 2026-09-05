from __future__ import annotations

import inspect
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class KurinaV0622RecoveryTests(unittest.TestCase):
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

    def test_dos_style_short_episode_name_is_recognised_as_opaque(self):
        from kurina.domain.recovery import looks_like_opaque_episode_name

        self.assertTrue(looks_like_opaque_episode_name(Path("NWLMD~X.MKV")))
        self.assertTrue(looks_like_opaque_episode_name(Path("NDSGHB~H.MKV")))
        self.assertFalse(looks_like_opaque_episode_name(Path("Naruto s04e47 - A Failure Stands Tall!.mkv")))

    def test_unique_manifest_output_size_proposes_one_episode_without_guessing(self):
        from kurina.domain.recovery import manifest_size_evidence, resolve_recovery_evidence

        orphan = Path(self.tmp.name) / "NWLMD~X.MKV"
        orphan.write_bytes(b"x" * 2048)
        records = [
            {
                "season": 4,
                "episode": 47,
                "absolute": 123,
                "title": "Example Episode",
                "output_size": 2048,
                "output_path": str(Path(self.tmp.name) / "missing" / "Naruto s04e47 - Example Episode.mkv"),
                "quality_status": "incomplete",
            },
            {
                "season": 4,
                "episode": 48,
                "title": "Different Episode",
                "output_size": 4096,
            },
        ]
        evidence = manifest_size_evidence(
            path=orphan,
            file_size=orphan.stat().st_size,
            records=records,
            tagged_incomplete=True,
            title_lookup={},
        )
        decision = resolve_recovery_evidence(orphan, evidence)
        self.assertIsNotNone(decision.identity)
        self.assertEqual(decision.identity.key, (4, 47))
        self.assertEqual(decision.confidence, "HIGH")
        self.assertGreaterEqual(decision.score, 88)

    def test_manifest_size_collision_across_different_episodes_never_guesses(self):
        from kurina.domain.recovery import manifest_size_evidence

        orphan = Path(self.tmp.name) / "NWLMD~X.MKV"
        orphan.write_bytes(b"x" * 2048)
        records = [
            {"season": 4, "episode": 47, "output_size": 2048},
            {"season": 4, "episode": 48, "output_size": 2048},
        ]
        evidence = manifest_size_evidence(
            path=orphan,
            file_size=2048,
            records=records,
            tagged_incomplete=True,
            title_lookup={},
        )
        self.assertEqual(evidence, [])

    def test_exact_content_or_track_uid_strength_can_be_certain(self):
        from kurina.domain.recovery import RecoveryEvidence, RecoveryIdentity, resolve_recovery_evidence

        identity = RecoveryIdentity(4, 47, "Example Episode", 123)
        decision = resolve_recovery_evidence(
            Path("opaque.mkv"),
            [RecoveryEvidence(identity, 100, "Two independent video packet fingerprints exactly match known media", "video-content")],
        )
        self.assertEqual(decision.confidence, "CERTAIN")
        self.assertEqual(decision.identity.key, (4, 47))

    def test_near_tied_conflicting_identity_evidence_stays_unknown(self):
        from kurina.domain.recovery import RecoveryEvidence, RecoveryIdentity, resolve_recovery_evidence

        one = RecoveryIdentity(4, 47, "One")
        two = RecoveryIdentity(4, 48, "Two")
        decision = resolve_recovery_evidence(
            Path("opaque.mkv"),
            [RecoveryEvidence(one, 88, "manifest"), RecoveryEvidence(two, 84, "metadata")],
        )
        self.assertIsNone(decision.identity)
        self.assertEqual(decision.confidence, "UNKNOWN")
        self.assertTrue(decision.competing)

    def test_recovery_manifest_discovery_finds_manifest_above_selected_season(self):
        from kurina.engine import runtime

        root = Path(self.tmp.name) / "Naruto - FIXED"
        season = root / "Season 04"
        season.mkdir(parents=True)
        manifest = root / runtime.MANIFEST_FILENAME
        manifest.write_text(json.dumps({"schema": 2, "episodes": {}}), encoding="utf-8")
        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        paths = runtime.recovery_manifest_paths(season, profile)
        self.assertIn(manifest.resolve(), [path.resolve() for path in paths])

    def test_recovery_workflow_has_no_media_mutation_calls(self):
        from kurina.engine import runtime

        source = inspect.getsource(runtime.recover_incomplete_outputs)
        self.assertNotIn("safe_rename_file(", source)
        self.assertNotIn("process_plan(", source)
        self.assertNotIn("copy_compliant_plan(", source)
        self.assertNotIn("set_incomplete_finder_tag(", source)
        self.assertIn("No media file was renamed, moved, overwritten or deleted.", source)

    def test_recovery_cli_is_exposed_as_read_only_main_menu_action(self):
        source = (ROOT / "kurina" / "ui" / "cli.py").read_text(encoding="utf-8")
        self.assertIn("5 — Recover", source)
        self.assertIn("read-only", source)
        self.assertIn("lifecycle.recover(target)", source)

    def test_v0621_yearless_library_boundary_remains_active_for_recovery_filename(self):
        from kurina.engine import runtime

        profile = {
            "profile_name": "Sugar (2024)",
            "show_name": "Sugar (2024)",
            "media_kind": "series",
            "metadata": {},
            "output": {
                "season_folder_pattern": "Season {season:02d}",
                "filename_pattern": "{show} s{season:02d}e{episode:02d} - {title}.mkv",
            },
        }
        identity = runtime.EpisodeIdentity(season=2, episode=1, title="Home Away from Home")
        self.assertEqual(
            runtime.canonical_episode_filename(profile, identity),
            "Sugar s02e01 - Home Away from Home.mkv",
        )


if __name__ == "__main__":
    unittest.main()
