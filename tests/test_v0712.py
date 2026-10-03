from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class KurinaV0712SourcePolicyTests(unittest.TestCase):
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

    @staticmethod
    def _track(track_id: int, name: str):
        from kurina.domain.media import Track
        return Track(track_id, "subtitles", "fre", "fr", name, False, False, False, False, False, "ASS", None, None, {})

    def _profile(self):
        return {
            "profile_name": "Bleach",
            "show_name": "Bleach",
            "library_name": "Bleach",
            "metadata": {"series_id": 74796},
            "output": {"location": "central", "season_folder_pattern": "Season {season:02d}"},
            "episode_detection": {"mode": "absolute", "show_tokens": ["bleach"]},
            "audio": {"order": [], "required": [], "preferred": [], "optional": []},
            "subtitles": {"full_order": ["fr"], "required_full": [], "preferred_full": ["fr"], "optional_full": [], "forced_order": [], "optional_forced": []},
        }

    def test_lost108_and_modified_variant_share_lineage_but_remain_distinct_variants(self):
        from kurina.engine import runtime
        plain = self._track(1, "Français (lost108)")
        modif = self._track(2, "Français (lost108 + modif)")
        self.assertEqual(runtime.subtitle_source_variant_lineage_key(plain), "lost108")
        self.assertEqual(runtime.subtitle_source_variant_lineage_key(modif), "lost108")
        self.assertNotEqual(runtime.subtitle_source_family_key(plain), runtime.subtitle_source_family_key(modif))

    def test_batch_variant_stats_detect_variants_that_never_coexist_in_one_episode(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan
        p1 = EpisodePlan(source=Path(self.tmp.name) / "e01.mkv")
        p1.roles["sub_full:fr"] = self._track(1, "Français (lost108)")
        p2 = EpisodePlan(source=Path(self.tmp.name) / "e02.mkv")
        p2.roles["sub_full:fr"] = self._track(2, "Français (lost108 + modif)")
        groups = runtime.subtitle_variant_lineage_stats([p1, p2], "sub_full:fr")
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["lineage_key"], "lost108")
        self.assertEqual({v["family_key"] for v in groups[0]["variants"]}, {"lost108", "lost108 modif"})

    def test_strict_variant_policy_blocks_unwanted_fallback_even_if_it_is_only_candidate(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan
        from kurina.storage import default_database
        default_database().register_series(74796, "Bleach")
        profile = self._profile()
        plain = self._track(1, "Français (lost108)")
        modif = self._track(2, "Français (lost108 + modif)")
        runtime._save_subtitle_variant_policy(profile, "sub_full:fr", "lost108", plain, strict=True)
        plan = EpisodePlan(source=Path(self.tmp.name) / "e02.mkv")
        selected = runtime._apply_saved_subtitle_preference([modif], profile, "sub_full:fr", plan)
        self.assertEqual(selected, [])
        self.assertTrue(any("unavailable" in msg.lower() for msg in plan.reviews))

    def test_baseline_variant_review_can_remember_plain_lost108_and_block_modif_episodes(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan
        from kurina.storage import default_database
        default_database().register_series(74796, "Bleach")
        profile = self._profile()
        p1 = EpisodePlan(source=Path(self.tmp.name) / "e01.mkv")
        p1.roles["sub_full:fr"] = self._track(1, "Français (lost108)")
        p2 = EpisodePlan(source=Path(self.tmp.name) / "e02.mkv")
        p2.roles["sub_full:fr"] = self._track(2, "Français (lost108 + modif)")
        with patch("builtins.input", side_effect=["1", "1"]):
            self.assertTrue(runtime.review_subtitle_source_variants([p1, p2], profile))
        self.assertIn("sub_full:fr", p1.roles)
        self.assertNotIn("sub_full:fr", p2.roles)
        self.assertEqual(p2.status, "REVIEW")
        decisions = default_database().user_decisions_for_series(74796)
        variant = next(d for d in decisions if d["decision_key"].startswith("track_variant_policy:sub_full:fr:"))
        self.assertEqual(variant["value"]["preferred_family_key"], "lost108")
        self.assertTrue(variant["value"]["strict"])

    def test_series_preference_label_exposes_variant_policy(self):
        from kurina.engine import runtime
        item = {
            "decision_key": "track_variant_policy:sub_full:fr:lost108",
            "value": {"role": "sub_full:fr", "label": "Français (lost108)", "strict": True},
        }
        label = runtime._decision_preference_label(item)
        self.assertIn("Français", label)
        self.assertIn("lost108", label)
        self.assertIn("strict", label)


    def test_baseline_review_surfaces_profile_known_variant_not_present_in_selected_batch(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan
        profile = self._profile()
        profile["subtitle_name_rules"] = {
            "fr": [
                {"contains": "lost108 + modif", "score": -220},
                {"contains": "lost108", "score": 40},
            ]
        }
        p1 = EpisodePlan(source=Path(self.tmp.name) / "e01.mkv")
        p1.roles["sub_full:fr"] = self._track(1, "Français (lost108)")
        groups = runtime.subtitle_variant_lineage_stats([p1], "sub_full:fr", profile)
        self.assertEqual(len(groups), 1)
        variants = {v["family_key"]: v for v in groups[0]["variants"]}
        self.assertEqual(variants["lost108"]["coverage"], 1)
        self.assertEqual(variants["lost108 modif"]["coverage"], 0)
        self.assertTrue(variants["lost108 modif"].get("known_from_profile"))

    def test_profile_known_future_variant_can_be_rejected_from_early_episode_baseline(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan
        from kurina.storage import default_database
        default_database().register_series(74796, "Bleach")
        profile = self._profile()
        profile["subtitle_name_rules"] = {
            "fr": [
                {"contains": "lost108 + modif", "score": -220},
                {"contains": "lost108", "score": 40},
            ]
        }
        p1 = EpisodePlan(source=Path(self.tmp.name) / "e01.mkv")
        p1.roles["sub_full:fr"] = self._track(1, "Français (lost108)")
        # Only plain lost108 is in this selected batch; +modif is surfaced from
        # known profile evidence so the user can establish a strict series rule.
        with patch("builtins.input", side_effect=["1", "1"]):
            self.assertTrue(runtime.review_subtitle_source_variants([p1], profile))
        decisions = default_database().user_decisions_for_series(74796)
        variant = next(d for d in decisions if d["decision_key"].startswith("track_variant_policy:sub_full:fr:"))
        self.assertEqual(variant["value"]["preferred_family_key"], "lost108")
        self.assertTrue(variant["value"]["strict"] )

    def test_assessment_fix_honours_pending_refresh_instead_of_bypassing_it(self):
        from kurina.engine import runtime
        from kurina.domain.media import EpisodePlan, TitleDB
        from kurina.storage import default_database
        default_database().register_series(74796, "Bleach")
        runtime._request_track_decision_refresh(74796)
        profile = self._profile()
        plan = EpisodePlan(source=Path(self.tmp.name) / "Bleach 01.mkv")
        plan.identity.absolute = 1
        plan.identity.season = 1
        plan.identity.episode = 1
        row = {"presence": "PRESENT", "quality_control": "NEEDS_WORK", "files": [{"plan": plan}], "normalisation": ["tracks"]}
        rebuilt = EpisodePlan(source=plan.source)
        rebuilt.identity = plan.identity
        rebuilt.reviews.append("deliberate test blocker")
        with patch.object(runtime, "rebuild_plans_for_baseline_choice_review", return_value=[rebuilt]) as rebuild, \
             patch.object(runtime, "review_subtitle_source_variants", return_value=True) as variant_review, \
             patch.object(runtime, "resolve_batch_ambiguities", return_value=True) as resolve:
            result = runtime._prepare_assessment_remuxes(Path(self.tmp.name), profile, [row], "/fake/mkvmerge", TitleDB())
        self.assertEqual(result, 0)
        rebuild.assert_called_once()
        variant_review.assert_called_once()
        self.assertFalse(resolve.call_args.kwargs["reuse_saved_preferences"])


if __name__ == "__main__":
    unittest.main()
