"""Synthetic selection, naming and final-output contracts. No real media used."""
from contextlib import ExitStack
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from kurina.application.integrity import Selection, reconcile
from kurina.application.presentation import episode_presentation
from kurina.application.provider_scope import index_order
from kurina.domain.batch import EpisodeTerminalState as State
from kurina.domain.media import EpisodeIdentity, EpisodePlan, TitleDB
from kurina.engine import runtime as r


SEASON = "Hades Chapter - Sanctuary"
PARTIAL = "REVIEW REQUIRED / PARTIAL"


class Naming(TestCase):
    def test_exact_prefix_and_provenance(self):
        raw = SEASON + ": Lamentation Triad"
        result = episode_presentation(SEASON, raw)
        self.assertEqual(result.episode_title, raw)
        self.assertEqual(result.removed_prefix, SEASON)
        self.assertEqual(result.presentation_title, "Lamentation Triad")

    def test_case_spacing_and_punctuation(self):
        for prefix in ("HADES CHAPTER: SANCTUARY", "Hades Chapter—Sanctuary", "Hades  Chapter – Sanctuary"):
            for separator in (":", " - ", "–", "—"):
                self.assertEqual(episode_presentation(SEASON, prefix + separator + " Finale").presentation_title,
                                 "Finale")

    def test_sanitisation_last(self):
        answer = episode_presentation(SEASON, SEASON + ": Love: Hate / Loss")
        self.assertEqual(answer.presentation_title, "Love: Hate / Loss")
        self.assertEqual(answer.filename_title, "Love - Hate - Loss")

    def test_partial_words_and_legitimate_titles(self):
        for title in ("Part One: The Beginning", "Love - Hate", "A - B Testing", "Chapter 5: Sanctuary",
                      "The Sanctuary Shudders", "Return to Sanctuary", "Sanctuary: Return",
                      SEASON + " Returns: New Story", SEASON + ": ...", SEASON):
            self.assertEqual(episode_presentation(SEASON, title).presentation_title, title)
        self.assertFalse(episode_presentation("Sanctuary", "Sanctuary: Return").removed_prefix)

    def test_season_folder_and_cache_unchanged(self):
        with TemporaryDirectory() as temp, patch.object(r, "load_user_settings", return_value={}):
            root = Path(temp)
            cache = root / "titles.json"
            raw = SEASON + ": Lamentation Triad"
            cache.write_text(json.dumps({"season_names": {"official": {"4": SEASON}},
                                         "orders": {"official": [dict(id=4, seasonNumber=4, number=2, name=raw)]}}))
            before = cache.read_bytes()
            p = {"profile_name": "Saint Seiya", "output": {}}
            identity = EpisodeIdentity(season=4, episode=2, title=raw)
            with patch.object(r, "metadata_cache_path", return_value=cache):
                output = r.render_output_path(root, p, identity)
                self.assertEqual(output.parent.name, "Season 4 - " + SEASON)
                self.assertEqual(output.name, "Saint Seiya s04e02 - Lamentation Triad.mkv")
                (root / "Season 04").mkdir()
                self.assertIn(SEASON, r.render_output_path(root, p, identity).name)
            self.assertEqual(identity.title, raw)
            self.assertEqual(cache.read_bytes(), before)


def stream(i, kind="audio", tag="ja", name="", **props):
    return {"id": i, "type": kind, "codec": {"audio": "Opus", "video": "AVC", "subtitles": "ASS"}[kind],
            "properties": dict(language_ietf=tag, track_name=name, **props)}


class Integrity(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(r, "_ffprobe_streams", return_value=None))
        stack.enter_context(patch.object(r, "subtitle_event_count", return_value=None))
        self.output = stack.enter_context(patch("sys.stdout", new_callable=StringIO))
        self.profile = {"profile_name": "Example", "original_language": "ja", "output": {},
                        "episode_detection": {"mode": "auto"}, "titles": {"required": True},
                        "audio": {"order": ["ja", "es"], "required": ["ja"]},
                        "subtitles": {"full_order": ["fr"], "forced_order": []},
                        "regional_preferences": {"es": ["es-ES"]}}

    def plan(self, n, *tracks, season=4):
        source = self.root / f"Show S{season:02}E{n:02} [VOSTFR].mkv"
        plan = EpisodePlan(source, output=self.root / "central" / source.name)
        plan.identity = EpisodeIdentity(season=season, episode=n, title=f"Episode {n}")
        data = {"tracks": [stream(0, "video"), stream(1), *tracks], "attachments": [{"file_name": "font.ttf"}]}
        r.classify_tracks(data, self.profile, plan)
        return plan

    def hades(self):
        return [self.plan(n, season=s) for s, count in [(4, 13), (5, 12), (6, 6)] for n in range(1, count+1)]

    def summary(self, plans, all_plans=None, **kw):
        selection = kw.pop("selection", None) or Selection(p.source for p in (all_plans or plans))
        results = kw.pop("results", {str(p.source): (True, "processed") for p in plans})
        verify = kw.pop("verify", lambda p: (True, "synthetic validation"))
        return reconcile(selection, plans, results, verify, **kw)

    def test_all_31(self):
        result = self.summary(self.hades())
        self.assertEqual((result.planned, result.processed, result.verified), (31, 31, 31))
        self.assertEqual(result.verdict, "SUCCESS")
        self.assertIn("Season 06: 6/6", str(result.details))

    def test_13_of_31(self):
        plans = self.hades()
        result = self.summary(plans[:13], plans)
        self.assertEqual(result.verdict, PARTIAL)
        self.assertEqual(result.counts[State.UNRESOLVED], 18)
        self.assertIn("verified: 13/31", str(result.lines))

    def test_one_unresolved(self):
        plans = self.hades()
        self.assertEqual(self.summary(plans[:-1], plans).verdict, PARTIAL)

    def test_file_exclusion_requires_a_reason(self):
        plans = self.hades()
        selection = Selection(p.source for p in plans)
        with self.assertRaises(ValueError):
            selection.exclude(plans[-1].source, "")
        selection.exclude(plans[-1].source, "User excluded duplicate release")
        result = self.summary(plans[:-1], selection=selection)
        self.assertEqual(result.counts[State.EXPLICITLY_EXCLUDED], 1)
        self.assertTrue(result.complete)
        self.assertEqual(result.verified, 30)

    def test_deferred(self):
        self.assertEqual(self.summary([self.plan(1)], results={}).counts[State.DEFERRED], 1)

    def test_duplicate_plans_not_double_counted(self):
        plan = self.plan(1)
        self.assertFalse(self.summary([plan, plan]).complete)

    def test_execution_failure(self):
        p = self.plan(1)
        self.assertEqual(self.summary([p], results={str(p.source): (False, "failed")}).verdict, "FAILED")

    def test_absence_vs_unknown(self):
        self.profile["subtitles"]["preferred_full"] = ["fr"]
        self.assertEqual(self.summary([self.plan(1)]).verdict, "SUCCESS WITH KNOWN LIMITATIONS")
        self.assertEqual(self.summary([self.plan(1, stream(2, "subtitles", "und"))]).verdict, PARTIAL)

    def test_ass_cohort_before_and_after(self):
        plans = [self.plan(n, stream(n+2, "subtitles", "und")) for n in range(1, 14)]
        selection = Selection(p.source for p in plans)
        result = self.summary(plans, selection=selection, results={})
        self.assertEqual(result.tracks["unresolved"], 13)
        self.assertFalse(result.complete)
        with patch("builtins.input", side_effect=["1", "c"]):
            self.assertTrue(r.resolve_batch_ambiguities(plans, self.profile))
        for p in plans:
            cmd = r.build_mkvmerge_command("mkvmerge", p, self.profile, p.output)
            self.assertEqual(cmd[cmd.index("--subtitle-tracks")+1], str(p.identity.episode+2))
            self.assertNotIn("--no-attachments", cmd)
        result = self.summary(plans, selection=selection)
        self.assertTrue(result.complete)
        self.assertEqual(result.tracks["retain"], 26)

    def test_no_vacant_slot(self):
        p = self.plan(1, stream(2, "subtitles", "fr", "Full Dialogue"), stream(3, "subtitles", "und"))
        self.assertFalse(r._vacant_roles(p, p.track_identities[3].track, self.profile))
        self.assertEqual(self.summary([p]).verdict, PARTIAL)
        self.assertFalse(p.drop_tracks)

    def test_policy_commentary_vs_unknown(self):
        self.profile["audio"]["exclude_commentary"] = True
        p = self.plan(1, stream(2, name="Commentary"))
        self.assertEqual(self.summary([p]).tracks["policy excluded"], 1)
        self.assertFalse(self.summary([self.plan(2, stream(3, tag="und"))]).complete)

    def test_optional_explicit_exclusion(self):
        p = self.plan(1, stream(2, tag="und"))
        with patch("builtins.input", return_value="x"):
            r.resolve_batch_ambiguities([p], self.profile)
        result = self.summary([p])
        self.assertTrue(result.complete)
        self.assertEqual(result.tracks["explicitly excluded"], 1)

    def test_cyberpunk(self):
        plans = [self.plan(i, stream(3, tag="es-ES", name="SPA"), stream(2, tag="es-419", name="SPA-LA"),
                           season=2) for i in range(1, 11)]
        self.assertTrue(all(p.roles["audio:es"].id == 3 for p in plans))
        result = self.summary(plans)
        self.assertEqual(result.verified, 10)
        self.assertEqual(result.tracks["superseded"], 10)
        generic = self.plan(1, stream(2, tag="es", name="SPA"), stream(3, tag="es", name="SPA-LA"))
        self.assertFalse(self.summary([generic]).complete)

    def test_generic_alternate_is_not_a_proven_equivalent(self):
        p = self.plan(1, stream(3, tag="es-ES"), stream(2, tag="es", name="SPA"))
        self.assertFalse(p.superseded_by)
        self.assertFalse(self.summary([p]).complete)

    def test_shared_output_cannot_verify_two_observations(self):
        a, b = self.plan(1), self.plan(2)
        b.output = a.output
        self.assertEqual(self.summary([a, b]).verified, 0)

    def test_compliant_item_still_requires_verification(self):
        a, b = self.plan(1), self.plan(2)
        selection = Selection([a.source, b.source])
        selection.bind(b).compliant = True
        result = self.summary([a], selection=selection, verify=lambda p: (p is a, "readback"))
        self.assertEqual((result.processed, result.verified, result.verdict), (1, 1, "FAILED"))

    def test_ghost_provider_scope(self):
        for missing in (0, 5):
            rows = [dict(id=i, seasonNumber=1, number=i, name=None if i == missing else f"Title {i}")
                    for i in range(1, 11)] + [dict(id=11, seasonNumber=0, number=1, name="特別編")]
            db = index_order(rows, [], "synthetic")
            plans = [self.plan(n, season=1) for n in range(1, 11)]
            for p in plans:
                r.identify_episode(p.source, self.profile, db, p)
            result = self.summary(plans)
            self.assertEqual(result.verified, 9 if missing else 10)
            self.assertEqual(result.complete, not missing)
            self.assertEqual(plans[4].identity.episode, 5)
            self.assertEqual([p.identity.episode for p in plans if p.metadata_issues], [5] if missing else [])

    def test_deterministic_order(self):
        plans = self.hades()
        before = self.summary(plans)
        for p in plans:
            p.source_json["tracks"].reverse()
        self.assertEqual(before, self.summary(plans[::-1]))

    def test_lost_source_stream(self):
        p = self.plan(1, stream(8, tag="es-ES"))
        selection = Selection([p.source])
        selection.bind(p)
        p.source_json["tracks"].pop()
        self.assertFalse(self.summary([p], selection=selection).complete)

    def test_output_must_be_present_and_match(self):
        p = self.plan(1)
        selection = Selection([p.source])
        verify = r._output_verifier("mkvmerge", self.profile, selection)
        def run():
            return self.summary([p], selection=selection, verify=verify).verdict
        self.assertEqual(run(), "FAILED")
        p.output.parent.mkdir()
        p.output.touch()
        data = {"tracks": [stream(0, "video", "ja", "日本語", default_track=True),
                           stream(1, "audio", "ja", "日本語", default_track=True)],
                "attachments": [{"file_name": "font.ttf"}]}
        with patch.object(r, "identify_mkv", return_value=data):
            self.assertEqual(run(), "SUCCESS")
            attachments = data.pop("attachments")
            self.assertEqual(run(), "FAILED")
            data["attachments"] = attachments
            data["tracks"][1]["codec"] = "Other"
            self.assertEqual(run(), "FAILED")
            data["tracks"].pop()
            self.assertEqual(run(), "FAILED")

    def test_observation_survives_rename(self):
        p = self.plan(1)
        selection = Selection([p.source])
        key = selection.bind(p).key
        p.source = self.root / "renamed.mkv"
        self.assertEqual(selection.bind(p).key, key)
        self.assertEqual(self.summary([p], selection=selection).verified, 1)

    def test_assessment_fix_reduced_queue(self):
        plans = self.hades()
        rows = [dict(presence="PRESENT", quality_control="NEEDS_WORK", files=[{"plan": p}]) for p in plans[:13]]
        extras = [dict(path=str(p.source), issues=["unidentified"]) for p in plans[13:]]
        selection = r._assessment_selection(rows, extras)
        with ExitStack() as stack:
            for name, value in {"processing_reports_dir": self.root, "resolve_output_root": self.root / "central",
                                "load_manifest": {}, "managed_output_identity_conflict": "",
                                "assert_plan_destination_is_managed": None, "process_plan": True,
                                "closed_loop_remux_verification": True, "batch_output_identity_blockers": [],
                                "_output_verifier": lambda p: (True, "verified")}.items():
                stack.enter_context(patch.object(r, name, return_value=value))
            stack.enter_context(patch("builtins.input", return_value="REMUX"))
            stack.enter_context(patch("kurina.storage.database.default_database"))
            count = r._prepare_assessment_remuxes(self.root, self.profile, rows, "mock", TitleDB(), selection=selection)
        self.assertEqual(count, 0)
        text = next(self.root.rglob("Batch Integrity.txt")).read_text()
        self.assertIn("verified: 13/31", text)
        self.assertIn("Selection verdict: " + PARTIAL, text)
        self.assertNotIn("ASSESSMENT FIX SUCCESSFUL", self.output.getvalue())
