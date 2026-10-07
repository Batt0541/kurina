from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class KurinaV072BatchIntegrityTests(unittest.TestCase):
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
    def _profile():
        return {
            "profile_name": "Bleach",
            "show_name": "Bleach",
            "library_name": "Bleach",
            "original_language": "ja",
            "metadata": {"series_id": 74796},
            "output": {"location": "central", "season_folder_pattern": "Season {season:02d}"},
            "episode_detection": {"mode": "absolute", "show_tokens": ["bleach"]},
            "audio": {"order": [], "required": [], "preferred": [], "optional": []},
            "subtitles": {
                "full_order": [], "required_full": [], "preferred_full": [], "optional_full": [],
                "forced_order": [], "optional_forced": [],
            },
        }

    @staticmethod
    def _plan(root: Path, season: int, episode: int, title: str = ""):
        from kurina.domain.media import EpisodePlan
        plan = EpisodePlan(source=root / f"source-{season:02d}-{episode:02d}.mkv")
        plan.identity.season = season
        plan.identity.episode = episode
        plan.identity.title = title
        plan.output = root / f"Bleach s{season:02d}e{episode:02d} - {title or 'Episode'}.mkv"
        return plan

    def test_missing_selected_episode_is_a_batch_integrity_blocker(self):
        from kurina.engine import runtime
        root = Path(self.tmp.name) / "out"
        root.mkdir()
        (root / "Bleach s03e02 - Before.mkv").touch()
        (root / "Bleach s03e04 - After.mkv").touch()
        missing = self._plan(root, 3, 3, "Ishida, Limits of Power!")
        blockers = runtime.batch_output_identity_blockers([missing], root)
        self.assertTrue(any("S03E03" in item and "missing" in item.lower() for item in blockers))

    def test_present_selected_episode_satisfies_batch_identity_contract(self):
        from kurina.engine import runtime
        root = Path(self.tmp.name) / "out"
        root.mkdir()
        (root / "Bleach s03e03 - Ishida, Limits of Power!.mkv").touch()
        plan = self._plan(root, 3, 3, "Ishida, Limits of Power!")
        self.assertEqual(runtime.batch_output_identity_blockers([plan], root), [])

    def test_blocked_batch_report_gives_every_selected_plan_a_terminal_state(self):
        from kurina.engine import runtime
        root = Path(self.tmp.name)
        safe = self._plan(root, 3, 2, "Safe")
        blocked = self._plan(root, 3, 3, "Blocked")
        blocked.reviews.append("Preferred subtitle variant is unavailable")
        report = root / "Batch Integrity.txt"
        runtime.write_batch_integrity_report(report, [safe, blocked], batch_blocked=True)
        text = report.read_text(encoding="utf-8")
        self.assertIn("Batch verdict: BLOCKED", text)
        self.assertIn("[BLOCKED] S03E02", text)
        self.assertIn("[BLOCKED] S03E03", text)
        self.assertIn("Preferred subtitle variant is unavailable", text)

    def test_assessment_fix_fails_closed_when_one_episode_is_review(self):
        from kurina.engine import runtime
        from kurina.domain.media import TitleDB
        root = Path(self.tmp.name)
        safe = self._plan(root, 3, 2, "Safe")
        blocked = self._plan(root, 3, 3, "Ishida, Limits of Power!")
        blocked.reviews.append("deliberate review blocker")
        rows = [
            {"presence": "PRESENT", "quality_control": "NEEDS_WORK", "files": [{"plan": safe}], "normalisation": ["tracks"]},
            {"presence": "PRESENT", "quality_control": "NEEDS_WORK", "files": [{"plan": blocked}], "normalisation": ["tracks"]},
        ]
        with patch.object(runtime, "resolve_batch_ambiguities", return_value=True), \
             patch.object(runtime, "process_plan") as process:
            with contextlib.redirect_stdout(io.StringIO()):
                result = runtime._prepare_assessment_remuxes(
                    Path(self.tmp.name), self._profile(), rows, "/fake/mkvmerge", TitleDB()
                )
        self.assertEqual(result, 0)
        process.assert_not_called()
        reports = list((Path(self.tmp.name) / "Library" / "Application Support" / "Kurina" / "Reports").rglob("Batch Integrity.txt"))
        self.assertEqual(len(reports), 1)
        text = reports[0].read_text(encoding="utf-8")
        self.assertIn("Batch verdict: BLOCKED", text)
        self.assertIn("deliberate review blocker", text)

    def test_closed_loop_verification_checks_expected_batch_not_only_files_that_exist(self):
        from kurina.engine import runtime
        from kurina.domain.media import TitleDB
        root = Path(self.tmp.name) / "out"
        root.mkdir()
        # Something exists, so this specifically tests the expected identity gap.
        (root / "Bleach s03e02 - Before.mkv").touch()
        expected = self._plan(root, 3, 3, "Ishida, Limits of Power!")
        with patch.object(runtime, "assess_existing_library", return_value=0), \
             patch.object(runtime, "managed_output_naming_audit", return_value=([], [])), \
             patch.object(runtime, "_closed_loop_assessment_blockers", return_value=([], 0)):
            with contextlib.redirect_stdout(io.StringIO()):
                ok = runtime.closed_loop_remux_verification(
                    Path(self.tmp.name), root, self._profile(), TitleDB(), {}, expected_plans=[expected]
                )
        self.assertFalse(ok)

    def test_runtime_reports_current_version(self):
        from kurina.engine import runtime
        import kurina
        self.assertEqual(runtime.APP_VERSION, "0.7.2")
        self.assertEqual(kurina.__version__, "0.7.2")


if __name__ == "__main__":
    unittest.main()
