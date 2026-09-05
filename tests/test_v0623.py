from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class KurinaV0623ClosedLoopNamingTests(unittest.TestCase):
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

    def test_portable_title_boundary_removes_windows_smb_reserved_punctuation(self):
        from kurina.engine import runtime

        self.assertEqual(
            runtime.clean_filename_title("Deep Cover?! A Super S-Ranked Mission!"),
            "Deep Cover! A Super S-Ranked Mission!",
        )
        self.assertEqual(
            runtime.clean_filename_title("What's the Difference? Don't All Insects Look Alike?"),
            "What's the Difference - Don't All Insects Look Alike",
        )
        self.assertEqual(
            runtime.clean_filename_title('A: B / C | D <E> "F" * G?'),
            "A - B - C - D E 'F' G",
        )

    def test_final_render_boundary_sanitises_even_a_custom_pattern(self):
        from kurina.engine import runtime

        profile = {
            "profile_name": "Sugar (2024)",
            "show_name": "Sugar (2024)",
            "media_kind": "series",
            "metadata": {},
            "output": {"season_folder_pattern": "Season {season:02d}"},
        }
        # Force a deliberately unsafe user pattern to prove the final boundary
        # catches punctuation that is not coming from title metadata.
        runtime.save_user_settings({
            "output_root": str(Path(self.tmp.name) / "Output"),
            "filename_pattern": '{show}: s{season:02d}e{episode:02d}? - {title}.mkv',
        })
        identity = runtime.EpisodeIdentity(season=2, episode=1, title="Home? Away")
        name = runtime.canonical_episode_filename(profile, identity)
        self.assertEqual(name, "Sugar - s02e01 - Home - Away.mkv")
        self.assertNotRegex(name, r'[<>:"/\\|?*]')

    def test_samba_hash2_reproduces_real_synology_aliases(self):
        from kurina.domain.recovery import samba_hash2_alias

        cases = {
            "One Piece s05e07 - How's Tricks? The Designs of Zenny the Moneylender!.mkv": "O0ZEKI~G.MKV",
            "One Piece s01e09 - The Honorable Liar? Captain Usopp!.mkv": "OFADEX~A.MKV",
            "One Piece s01e51 - Fiery Cooking Battle? Sanji Vs. the Beautiful Chef!.mkv": "OFE9ZT~K.MKV",
            "One Piece s01e33 - Usopp Dead?! When Is Luffy Going to Make Landfall?!.mkv": "ORORAO~J.MKV",
            "One Piece s01e03 - Morgan versus Luffy! Who's the Mysterious Pretty Girl?.mkv": "OU8SC2~B.MKV",
            "One Piece s01e08 - Who Is the Victor? Devil Fruit Power Showdown!.mkv": "OVCCKQ~H.MKV",
            "One Piece s03e01 - Nami's Sick? Beyond the Snow Falling On The Stars!.mkv": "O2UXZ3~A.MKV",
            "One Piece s03e04 - Are You Happy? The Doctor Called Witch!.mkv": "OFDHIG~E.MKV",
            "One Piece s03e03 - An Island without Doctors? Adventure in a Nameless Land!.mkv": "ORTA76~X.MKV",
            "One Piece s06e07 - Dreams Don't Come True!? Bellamy vs. The Saruyama Alliance.mkv": "OH2QCD~J.MKV",
            "One Piece s02e03 - A Town That Welcomes Pirates? Setting Foot On Whisky Peak!.mkv": "OMJ7IV~T.MKV",
            "One Piece s02e01 - The First Line of Defense? The Giant Whale Laboon Appears!.mkv": "OY50ZW~T.MKV",
            "Naruto s04e05 - Deep Cover?! A Super S-Ranked Mission!.mkv": "NDSGHB~H.MKV",
            "Naruto s04e29 - Hunt or Be Hunted?! Showdown at the O.K. Temple!.mkv": "NI3ZV5~S.MKV",
            "Naruto s04e13 - A New Squad! Two People and a Dog?!.mkv": "NP0FQF~Q.MKV",
            "Naruto s04e18 - What's the Difference? Don't All Insects Look Alike?.mkv": "NWLMDF~X.MKV",
            "Naruto s02e09 - Akamaru Unleashed! Who's Top Dog Now?.mkv": "NZG3R4~0.MKV",
            "Naruto s01e03 - Sasuke and Sakura - Friends or Foes?.mkv": "N7QX7Z~U.MKV",
            "Dragon Ball s05e29 - Goku's Doll?.mkv": "DN35CZ~U.MKV",
            "Dragon Ball s04e01 - Who is Fortuneteller Baba?.mkv": "DARF9G~R.MKV",
            "Dragon Ball s04e15 - Which Way to Papaya Island?.mkv": "DI1Z7Q~5.MKV",
        }
        for long_name, alias in cases.items():
            self.assertEqual(samba_hash2_alias(long_name), alias)

    def test_two_previously_unknown_dragon_ball_aliases_are_deterministic(self):
        from kurina.domain.recovery import manifest_mangled_name_evidence, resolve_recovery_evidence

        records = [
            {"season": 4, "episode": 1, "title": "Who is Fortuneteller Baba?", "output_path": "/old/Dragon Ball s04e01 - Who is Fortuneteller Baba?.mkv"},
            {"season": 4, "episode": 15, "title": "Which Way to Papaya Island?", "output_path": "/old/Dragon Ball s04e15 - Which Way to Papaya Island?.mkv"},
        ]
        expected = {
            "DARF9G~R.MKV": (4, 1),
            "DI1Z7Q~5.MKV": (4, 15),
        }
        for alias, identity in expected.items():
            path = Path(self.tmp.name) / alias
            path.write_bytes(b"episode")
            evidence = manifest_mangled_name_evidence(path=path, records=records, title_lookup={})
            decision = resolve_recovery_evidence(path, evidence)
            self.assertEqual(decision.confidence, "CERTAIN")
            self.assertEqual(decision.identity.key, identity)

    def test_processing_log_is_a_recovery_provenance_fallback(self):
        from kurina.engine import runtime

        profile = runtime.load_profile(ROOT / "profiles" / "Dragon Ball.json")
        log = runtime.processing_reports_dir(profile) / "Remux — test" / "Processing Log.txt"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(
            "PROCESSING (new output): Episode 58 → S04E01 → Dragon Ball s04e01 - Who is Fortuneteller Baba?.mkv\n",
            encoding="utf-8",
        )
        rows = runtime.recovery_processing_report_records(ROOT, profile)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["season"], 4)
        self.assertEqual(rows[0]["episode"], 1)
        self.assertEqual(rows[0]["output_path"], "Dragon Ball s04e01 - Who is Fortuneteller Baba?.mkv")

    def test_recovery_log_search_preserves_old_yearful_report_identity(self):
        from kurina.engine import runtime

        profile = {
            "profile_name": "Sugar (2024)",
            "show_name": "Sugar (2024)",
            "media_kind": "series",
            "metadata": {},
            "output": {"season_folder_pattern": "Season {season:02d}"},
        }
        old_root = runtime.reports_dir() / "Sugar (2024)" / "Processing" / "Old Run"
        old_root.mkdir(parents=True, exist_ok=True)
        (old_root / "Processing Log.txt").write_text(
            "PROCESSING (new output): Episode 9 → S02E01 → Sugar (2024) s02e01 - Home? Away.mkv\n",
            encoding="utf-8",
        )
        rows = runtime.recovery_processing_report_records(ROOT, profile)
        self.assertEqual([(row["season"], row["episode"]) for row in rows], [(2, 1)])

    def test_manifest_is_mirrored_persistently_and_can_be_loaded_after_output_is_moved(self):
        from kurina.engine import runtime

        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        output = Path(self.tmp.name) / "Kurina Output" / "Naruto"
        manifest = runtime.blank_manifest(profile)
        manifest["episodes"]["S04E05"] = {"canonical": {"season": 4, "episode": 5}, "history": []}
        runtime.save_manifest(output, manifest)
        local = runtime.manifest_path(output)
        persistent = runtime.persistent_manifest_path(profile)
        self.assertTrue(local.exists())
        self.assertTrue(persistent.exists())
        local.unlink()
        loaded = runtime.load_manifest(output, profile)
        self.assertIn("S04E05", loaded["episodes"])

    def test_closed_loop_audit_can_repair_old_question_mark_filename(self):
        from kurina.engine import runtime

        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        output = Path(self.tmp.name) / "Output" / "Naruto"
        season = output / "Season 04"
        season.mkdir(parents=True)
        old = season / "Naruto s04e05 - Deep Cover?! A Super S-Ranked Mission!.mkv"
        old.write_bytes(b"not-a-real-mkv-but-naming-audit-does-not-need-to-decode-it")
        titles = runtime.TitleDB(by_season_episode={(4, 5): "Deep Cover?! A Super S-Ranked Mission!"})
        manifest = runtime.blank_manifest(profile)

        repairs, blockers = runtime.managed_output_naming_audit(ROOT, output, profile, titles, manifest)
        self.assertEqual(blockers, [])
        self.assertEqual(len(repairs), 1)
        self.assertEqual(
            Path(repairs[0]["destination"]).name,
            "Naruto s04e05 - Deep Cover! A Super S-Ranked Mission!.mkv",
        )
        fixed, failures = runtime.repair_managed_output_naming(output, profile, manifest, repairs)
        self.assertEqual((fixed, failures), (1, []))
        self.assertFalse(old.exists())
        self.assertTrue(Path(repairs[0]["destination"]).exists())
        again, blockers_again = runtime.managed_output_naming_audit(ROOT, output, profile, titles, manifest)
        self.assertEqual(again, [])
        self.assertEqual(blockers_again, [])

    def test_closed_loop_can_repair_exact_hash2_alias_without_original_source(self):
        from kurina.engine import runtime

        profile = runtime.load_profile(ROOT / "profiles" / "Dragon Ball.json")
        output = Path(self.tmp.name) / "Output" / "Dragon Ball"
        season = output / "Season 04"
        season.mkdir(parents=True)
        alias = season / "DARF9G~R.MKV"
        alias.write_bytes(b"source-was-deleted")
        titles = runtime.TitleDB(by_season_episode={(4, 1): "Who is Fortuneteller Baba?"})
        manifest = runtime.blank_manifest(profile)
        manifest["episodes"]["S04E01"] = {
            "canonical": {
                "season": 4,
                "episode": 1,
                "title": "Who is Fortuneteller Baba?",
                "output_path": str(season / "Dragon Ball s04e01 - Who is Fortuneteller Baba?.mkv"),
                "output_size": alias.stat().st_size,
            },
            "history": [],
        }

        repairs, blockers = runtime.managed_output_naming_audit(ROOT, output, profile, titles, manifest)
        self.assertEqual(blockers, [])
        self.assertEqual(len(repairs), 1)
        self.assertEqual(Path(repairs[0]["destination"]).name, "Dragon Ball s04e01 - Who is Fortuneteller Baba.mkv")
        fixed, failures = runtime.repair_managed_output_naming(output, profile, manifest, repairs)
        self.assertEqual((fixed, failures), (1, []))
        self.assertFalse(alias.exists())
        self.assertTrue(Path(repairs[0]["destination"]).exists())

    def test_final_assessment_gate_allows_known_preflight_limitations_but_not_normalisation_errors(self):
        from datetime import datetime
        from kurina.engine import runtime

        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        output = Path(self.tmp.name) / "Output" / "Naruto"
        output.mkdir(parents=True)
        started = datetime.now().isoformat(timespec="seconds")
        state = {
            "app_version": runtime.APP_VERSION,
            "assessed_at": started,
            "library_path": str(output),
            "scope": {"type": "batch"},
            "counts": {
                "quality_critical": 0,
                "content_critical": 0,
                "normalisation_needed": 0,
                "normalisation_review": 0,
                "additional_review_files": 0,
                "content_incomplete": 2,
            },
        }
        runtime.save_assessment_state(ROOT, profile, output, state, "batch")
        blockers, limitations = runtime._closed_loop_assessment_blockers(ROOT, profile, output, started)
        self.assertEqual(blockers, [])
        self.assertEqual(limitations, 2)

        state["counts"]["normalisation_needed"] = 1
        runtime.save_assessment_state(ROOT, profile, output, state, "batch")
        blockers, _ = runtime._closed_loop_assessment_blockers(ROOT, profile, output, started)
        self.assertTrue(any("normalisation" in item for item in blockers))

    def test_unidentified_managed_file_blocks_success_instead_of_guessing(self):
        from kurina.engine import runtime

        profile = runtime.load_profile(ROOT / "profiles" / "Naruto.json")
        output = Path(self.tmp.name) / "Output" / "Naruto"
        season = output / "Season 04"
        season.mkdir(parents=True)
        (season / "TOTALLY_UNKNOWN.mkv").write_bytes(b"unknown")
        titles = runtime.TitleDB(by_season_episode={(4, 5): "Example"})
        repairs, blockers = runtime.managed_output_naming_audit(ROOT, output, profile, titles, runtime.blank_manifest(profile))
        self.assertEqual(repairs, [])
        self.assertTrue(blockers)
        self.assertIn("could not be tied safely", blockers[0])


if __name__ == "__main__":
    unittest.main()
