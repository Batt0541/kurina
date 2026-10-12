from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path


class KurinaV080EvidenceResolutionTests(unittest.TestCase):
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
    def _dbgt_profile():
        return {
            "profile_name": "Dragon Ball GT",
            "show_name": "Dragon Ball GT",
            "library_name": "Dragon Ball GT",
            "metadata": {"provider": "thetvdb", "series_id": 79275},
            "episode_detection": {
                "mode": "auto",
                "show_tokens": ["dragon ball gt", "dragonball gt", "dbgt"],
            },
            "titles": {"required": True},
            "output": {"location": "central", "filename_pattern": "{show} s{season:02d}e{episode:02d} - {title}.mkv"},
            "audio": {"order": [], "required": [], "preferred": [], "optional": []},
            "subtitles": {"full_order": [], "required_full": [], "preferred_full": [], "optional_full": [], "forced_order": [], "optional_forced": []},
        }

    @staticmethod
    def _titles(count: int = 64):
        from kurina.domain.media import TitleDB
        db = TitleDB(source="synthetic TVDB")
        # Synthetic mapping is enough to test identity inference.  Real TVDB
        # season boundaries are irrelevant to the absolute-numbering contract.
        for absolute in range(1, count + 1):
            season = 1 if absolute <= 32 else 2
            episode = absolute if season == 1 else absolute - 32
            title = f"Episode {absolute}"
            db.by_absolute[absolute] = (season, episode, title)
            db.by_season_episode[(season, episode)] = title
        return db

    def test_dbgt_numeric_series_folder_infers_absolute_numbering(self):
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.inference import Confidence, ResolutionAction

        root = Path(self.tmp.name) / "Dragon Ball GT"
        root.mkdir()
        files = []
        for number in range(1, 65):
            path = root / f"{number:02d}.mkv"
            path.touch()
            files.append(path)
        result = build_episode_batch_inference(
            files=files, selected_root=root, profile=self._dbgt_profile(), titles=self._titles()
        )
        self.assertEqual(result.numeric_file_count, 64)
        self.assertEqual(result.auto_count, 64)
        self.assertEqual(result.blocked_count, 0)
        first = result.mapping_for(root / "01.mkv")
        last = result.mapping_for(root / "64.mkv")
        self.assertEqual((first.identity.absolute, first.identity.season, first.identity.episode), (1, 1, 1))
        self.assertEqual((last.identity.absolute, last.identity.season, last.identity.episode), (64, 2, 32))
        self.assertIs(first.resolution.action, ResolutionAction.AUTO)
        self.assertIs(first.resolution.confidence, Confidence.HIGH)

    def test_numeric_files_under_season_folder_mean_episode_within_season(self):
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.media import TitleDB
        root = Path(self.tmp.name) / "Example"
        season = root / "Season 03"
        season.mkdir(parents=True)
        files = [season / "01.mkv", season / "02.mkv"]
        for path in files:
            path.touch()
        titles = TitleDB(by_season_episode={(3, 1): "One", (3, 2): "Two"})
        result = build_episode_batch_inference(files=files, selected_root=root, profile={}, titles=titles)
        self.assertEqual((result.mapping_for(files[0]).identity.season, result.mapping_for(files[0]).identity.episode), (3, 1))
        self.assertEqual((result.mapping_for(files[1]).identity.season, result.mapping_for(files[1]).identity.episode), (3, 2))

    def test_localised_saison_folder_is_structural_numbering_context(self):
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.media import TitleDB
        root = Path(self.tmp.name) / "Example"
        season = root / "Saison 4"
        season.mkdir(parents=True)
        path = season / "05.mkv"
        path.touch()
        titles = TitleDB(by_season_episode={(4, 5): "Five"})
        result = build_episode_batch_inference(files=[path], selected_root=root, profile={}, titles=titles)
        mapped = result.mapping_for(path)
        self.assertEqual((mapped.identity.season, mapped.identity.episode), (4, 5))

    def test_partial_numeric_batch_does_not_require_starting_at_one_or_being_contiguous(self):
        from kurina.application.episode_identity import build_episode_batch_inference
        root = Path(self.tmp.name) / "Dragon Ball GT"
        root.mkdir()
        files = [root / "10.mkv", root / "12.mkv", root / "25.mkv"]
        for path in files:
            path.touch()
        result = build_episode_batch_inference(
            files=files, selected_root=root, profile=self._dbgt_profile(), titles=self._titles()
        )
        self.assertEqual(result.auto_count, 3)
        self.assertEqual(result.blocked_count, 0)

    def test_out_of_provider_range_is_a_specific_blocker_not_generic_dead_end(self):
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Dragon Ball GT"
        root.mkdir()
        valid = root / "64.mkv"; valid.touch()
        invalid = root / "65.mkv"; invalid.touch()
        result = build_episode_batch_inference(
            files=[valid, invalid], selected_root=root, profile=self._dbgt_profile(), titles=self._titles()
        )
        self.assertIs(result.mapping_for(valid).resolution.action, ResolutionAction.AUTO)
        blocked = result.mapping_for(invalid)
        self.assertIs(blocked.resolution.action, ResolutionAction.BLOCK)
        self.assertTrue(any(flag.code == "episode.provider-absolute-missing" for flag in blocked.resolution.flags))
        self.assertTrue(any("provider" in flag.remedy.lower() or "series" in flag.remedy.lower() for flag in blocked.resolution.flags))

    def test_duplicate_numeric_identity_is_blocked(self):
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Dragon Ball GT"
        a = root / "A" / "01.mkv"
        b = root / "B" / "01.mkv"
        a.parent.mkdir(parents=True); b.parent.mkdir(parents=True)
        a.touch(); b.touch()
        result = build_episode_batch_inference(
            files=[a, b], selected_root=root, profile=self._dbgt_profile(), titles=self._titles()
        )
        self.assertIs(result.mapping_for(a).resolution.action, ResolutionAction.BLOCK)
        self.assertIs(result.mapping_for(b).resolution.action, ResolutionAction.BLOCK)

    def test_runtime_episode_identification_consumes_numeric_batch_inference(self):
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.media import EpisodePlan
        from kurina.engine import runtime
        root = Path(self.tmp.name) / "Dragon Ball GT"
        root.mkdir()
        path = root / "01.mkv"; path.touch()
        titles = self._titles()
        inference = build_episode_batch_inference(
            files=[path], selected_root=root, profile=self._dbgt_profile(), titles=titles
        )
        plan = EpisodePlan(source=path)
        runtime.identify_episode(path, self._dbgt_profile(), titles, plan, episode_inference=inference)
        self.assertEqual((plan.identity.absolute, plan.identity.season, plan.identity.episode), (1, 1, 1))
        self.assertTrue(any("inferred from batch structure" in msg for msg in plan.info))
        self.assertEqual(plan.reviews, [])

    def test_explicit_identity_still_works_without_batch_inference(self):
        from kurina.domain.media import EpisodePlan
        from kurina.engine import runtime
        path = Path(self.tmp.name) / "Dragon Ball GT 01.mkv"
        plan = EpisodePlan(source=path)
        runtime.identify_episode(path, self._dbgt_profile(), self._titles(), plan)
        self.assertEqual(plan.identity.absolute, 1)
        self.assertEqual((plan.identity.season, plan.identity.episode), (1, 1))

    def test_embedded_other_series_title_raises_structured_red_flag(self):
        from kurina.application.episode_identity import embedded_series_conflict
        flag = embedded_series_conflict(
            container_title="Dragon Ball Z - Episode 153",
            current_profile=self._dbgt_profile(),
            other_aliases={"dragon ball z": "Dragon Ball Z", "bleach": "Bleach"},
        )
        self.assertIsNotNone(flag)
        self.assertEqual(flag.code, "series.embedded-title-conflict")
        self.assertTrue(flag.blocks)
        self.assertIn("Dragon Ball Z", flag.message)

    def test_current_series_in_embedded_title_does_not_raise_false_conflict(self):
        from kurina.application.episode_identity import embedded_series_conflict
        flag = embedded_series_conflict(
            container_title="Dragon Ball GT - Episode 01",
            current_profile=self._dbgt_profile(),
            other_aliases={"dragon ball": "Dragon Ball", "dragon ball z": "Dragon Ball Z"},
        )
        self.assertIsNone(flag)

    def test_unique_but_weak_hypothesis_is_not_automatically_treated_as_certain(self):
        from kurina.domain.inference import Evidence, Hypothesis, ResolutionAction, resolve_hypotheses
        weak = Hypothesis("weak", "Weak guess", evidence=[Evidence("x", "weak clue", 35)])
        result = resolve_hypotheses("test", [weak])
        self.assertIsNot(result.action, ResolutionAction.AUTO)

    def test_batch_blocked_output_groups_structured_root_cause_once(self):
        from kurina.domain.inference import RiskFlag, RiskSeverity
        from kurina.domain.media import EpisodePlan
        from kurina.engine import runtime
        plans = []
        for number in range(1, 4):
            plan = EpisodePlan(source=Path(self.tmp.name) / f"{number:02d}.mkv")
            plan.identity.season = 1; plan.identity.episode = number
            flag = RiskFlag(
                "episode.provider-absolute-missing",
                "Numeric episode is outside the selected provider map",
                RiskSeverity.BLOCKER,
                "Verify the series identity.",
            )
            plan.risk_flags.append(flag)
            plan.reviews.append(flag.message)
            plans.append(plan)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            runtime.print_batch_blocked(plans, context="remux")
        text = out.getvalue()
        self.assertEqual(text.count("Numeric episode is outside the selected provider map"), 1)
        self.assertIn("Affects: 3 selected file(s)", text)
        self.assertIn("How to unblock", text)

    def test_v080_version_is_consistent(self):
        import kurina
        from kurina.engine import runtime
        # Historical v0.8 regressions remain active across v0.8.x releases;
        # the invariant is package/runtime consistency, not a frozen patch number.
        self.assertEqual(kurina.__version__, runtime.APP_VERSION)
        self.assertTrue(kurina.__version__.startswith("0.8."))


if __name__ == "__main__":
    unittest.main()
