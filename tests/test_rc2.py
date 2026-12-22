"""Synthetic RC2 boundaries. No private media or live provider required."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import test_selection_integrity as fixtures
from kurina.application.integrity import Selection
from kurina.domain.media import TitleDB
from kurina.engine import runtime as r
from kurina.services import LifecycleService
from kurina.storage.database import KurinaDatabase

stream = fixtures.stream


class RC2(TestCase):
    setUp = fixtures.Integrity.setUp
    plan = fixtures.Integrity.plan
    summary = fixtures.Integrity.summary

    def chapters(self, kind="Chapter", names=True):
        root = self.root / "Show - Journey [REMUX]"
        files, expected, labels = [], {}, {1: "Opening"}
        db = TitleDB(by_absolute={n: (1, n, str(n)) for n in range(1, 32)},
                     by_season_episode={(1, n): str(n) for n in range(1, 32)})
        for group, (label, count) in enumerate(zip(("North", "South", "West"), (13, 12, 6)), 1):
            labels[group+3] = "Journey Chapter - " + label
            for n in range(1, count+1):
                path = root / f"{kind} {group} - {label}" / f"Episode {len(files)+1:03}.mkv"
                files.append(path)
                expected[path] = group+3, n
                db.by_season_episode[group+3, n] = str(n)
        with patch.object(r, "season_name_for_output", side_effect=lambda p, s: labels[s] if names else ""):
            inference = r.build_episode_identity_inference(self.root, root, files, self.profile, db)
        return inference, expected

    def test_collection_preview_once(self):
        inference, expected = self.chapters()
        self.assertEqual(inference.ask_count, 31)
        with patch("builtins.input", return_value="y") as ask:
            r.confirm_episode_mapping(inference)
            r.confirm_episode_mapping(inference)
            ask.assert_called_once()
        self.assertEqual(inference.auto_count, 31)
        for path, pair in expected.items():
            item = inference.mapping_for(path).identity
            self.assertEqual((item.season, item.episode), pair)

    def test_counts_alone_do_not_decide(self):
        for kind in ("Chapter", "Arc", "Part", "Cour", "Volume", "Saga", "Disc"):
            inference, _ = self.chapters(kind, False)
            self.assertEqual(inference.auto_count, 0, kind)

    def test_declined_mapping(self):
        inference, _ = self.chapters()
        with patch("builtins.input", return_value="n"):
            r.confirm_episode_mapping(inference)
        self.assertEqual(inference.ask_count, 31)

    def rebuild(self, plans):
        titles = TitleDB(by_season_episode={(p.identity.season, p.identity.episode): "Test" for p in plans})
        return r.rebuild_plans_for_baseline_choice_review(plans, self.profile, titles, self.root)

    def competing(self, n=1):
        return self.plan(n, stream(2, "subtitles", "fr", "Full A"),
                         stream(3, "subtitles", "fr", "Full B"), season=1)

    def resolve(self, plans, answers):
        with patch("builtins.input", side_effect=answers) as ask:
            self.assertTrue(r.resolve_batch_ambiguities(plans, self.profile, reuse_saved_preferences=False))
            self.assertEqual(ask.call_count, len(answers))

    def test_yomi_assessment_handoff(self):
        from test_v083 import catalogue
        counts = {4: 13, 5: 12, 6: 6}
        titles = catalogue(counts)
        expected = {}
        for season, chapter in zip(counts, ("Sanctuary", "Inferno", "Elysion")):
            folder = self.root / f"Season {season} - Hades Chapter - {chapter}"
            for n in range(1, counts[season]+1):
                expected[folder / f"Saint Seiya Hades {chapter} - {n:02} [bdrip.vostfr.1080p.h265.aac]-Yomi.mkv"] = season, n
        batch = r.build_episode_identity_inference(self.root, self.root, list(expected), self.profile, titles)
        selection = Selection(expected)
        plans = []
        for i, (path, pair) in enumerate(expected.items(), 2):
            data = {"tracks": [stream(0, "video"), stream(1), stream(i, "subtitles", "und")]}
            plan = r.build_plan(path, data, self.profile, titles, self.root / "central", episode_inference=batch)
            selection.bind(plan)
            self.assertEqual((plan.identity.season, plan.identity.episode), pair)
            self.assertTrue(plan.ambiguities)
            plans.append(plan)
        self.resolve(plans, ["1", "b"])
        fresh = r.rebuild_plans_for_baseline_choice_review(plans, self.profile, titles, self.root / "central", batch)
        self.resolve(fresh, [])
        for i, plan in enumerate(fresh, 2):
            self.assertEqual(plan.roles["sub_full:fr"].id, i)
        self.assertEqual(self.summary(fresh, selection=selection).verified, 31)

    def test_standalone_baseline(self):
        plans = self.rebuild([self.competing()])
        self.resolve(plans, ["3"])
        self.assertIn("sub_full:fr#alt1", plans[0].roles)

    def test_changed_evidence_reopens_only_one(self):
        plans = [self.competing(1), self.competing(2)]
        self.resolve(plans, ["3", "b"])
        plans[1].source_json["tracks"].append(stream(4, "subtitles", "fr", "Full C"))
        a, b = self.rebuild(plans)
        self.assertFalse(a.ambiguities)
        self.assertTrue(b.ambiguities)
        self.resolve([a, b], ["4"])

    def test_changed_policy(self):
        p = self.competing()
        self.resolve([p], ["3"])
        self.profile["subtitles"]["required_full"] = ["fr"]
        self.assertTrue(self.rebuild([p])[0].ambiguities)

    def test_keep_all_readback(self):
        p = self.competing()
        self.resolve([p], ["3"])
        p = self.rebuild([p])[0]
        self.resolve([p], [])
        for change in ("none", "missing", "extra", "codec"):
            a = stream(9, "subtitles", "fr", "Français")
            b = stream(6, "subtitles", "fr", "Français [Alternate 1]")
            if change == "codec":
                b["codec"] = "SubRip"
            subs = [a] if change == "missing" else [a, b]
            if change == "extra":
                subs.append(stream(7, "subtitles", "fr", "Full C"))
            output = self.plan(1, *subs, season=1)
            output.source = p.output
            r.reconcile_output_decisions(p, output, self.profile)
            if change == "none":
                self.assertFalse(output.ambiguities)
                self.assertFalse(output.reviews)
                self.assertTrue(self.summary([p]).complete)
            else:
                self.assertTrue(output.reviews)
                self.assertFalse(self.summary([p]).complete)

    def test_scope_and_label(self):
        with patch("builtins.input", side_effect=["2", "b"]):
            self.assertEqual(r._decision_scope(), "batch")
        self.assertIn("Invalid", self.output.getvalue())
        r._print_candidate(self.competing().track_identities[2].track, 1)
        self.assertIn("Subtitle:", self.output.getvalue())

    def lifecycle(self, status):
        db = KurinaDatabase(self.root / "history.db")
        p = self.plan(1)
        report = self.root / "report.txt"
        if status == "success_with_limitations":
            p.incomplete.append("Missing preferred content")
        if status == "review_required":
            p.policy_issues.append("Authorised set changed")
        selection = Selection([p.source, self.root / "extra.mkv"] if status == "partial" else [p.source])
        def workflow(*args, **kwargs):
            result = r.write_batch_integrity_report(
                report, [p], selection=selection, cancelled=status == "cancelled",
                process_results={} if status == "cancelled" else {str(p.source): (True, "ok")},
                verify=lambda plan: (status != "failed", "readback"))
            return result.outcome
        with patch("kurina.services.session.default_database", return_value=db), \
             patch("kurina.services.lifecycle.default_database", return_value=db), \
             patch.object(r, "media_workflow", side_effect=workflow):
            outcome = LifecycleService().remux(self.root)
        self.assertEqual(outcome.status, status)
        with db.connect() as con:
            for table in ("sessions", "actions"):
                self.assertEqual([x[0] for x in con.execute(f"SELECT status FROM {table}")], [status])
        text = report.read_text()
        self.assertIn(outcome.verdict, text)
        if status == "review_required":
            for value in ("verified: 1/1", "Track policy", "Authorised set changed", "S04E01"):
                self.assertIn(value, text)

    def test_success(self):
        self.lifecycle("success")

    def test_limitation(self):
        self.lifecycle("success_with_limitations")

    def test_review(self):
        self.lifecycle("review_required")

    def test_partial(self):
        self.lifecycle("partial")

    def test_cancel(self):
        self.lifecycle("cancelled")

    def test_failure(self):
        self.lifecycle("failed")

    def assessment_flow(self, resolve_first):
        from contextlib import ExitStack
        from kurina.domain.media import ExpectedEpisode
        from kurina.application.media_identity import MediaKind

        db = KurinaDatabase(self.root / "integration.db")
        source = self.root / "original"
        source.mkdir()
        target = self.root / "managed"
        target.mkdir()
        (source / "Show S01E01.mkv").touch()
        self.profile["show_name"] = "Example"
        titles = TitleDB(by_season_episode={(1, 1): "Test"})
        expected = {(1, 1): ExpectedEpisode(1, 1, "Test")}
        data = self.competing().source_json
        installed = {}
        def process(tool, plan, profile, log, **kwargs):
            self.assertIn("sub_full:fr#alt1", plan.roles)
            plan.output.parent.mkdir(exist_ok=True, parents=True)
            plan.output.touch()
            tracks = []
            for n, role in enumerate(r.role_order(plan, profile)):
                tag, name, default, forced = r.target_metadata(role, profile)
                tracks.append(stream(12-n, plan.roles[role].type, tag, name,
                                     default_track=default, forced_track=forced))
            installed[plan.output] = {"tracks": tracks, "attachments": data["attachments"]}
            plan.processed_output = plan.output
            return True

        answers = ["1", "3", "1", "REMUX"] if resolve_first else ["2", "3", "REMUX"]
        with ExitStack() as stack:
            for module in ("kurina.storage.database", "kurina.services.session", "kurina.services.lifecycle"):
                stack.enter_context(patch(module+".default_database", return_value=db))
            for key, value in {
                "resolve_media_kind_for_folder": MediaKind.SERIES, "find_mkvmerge": "mock",
                "resolve_assessment_profile": self.profile, "apply_media_policy": self.profile,
                "load_titles": titles, "expected_episode_catalog": (expected, {}, "synthetic"),
                "require_valid_series_profile": True, "resolve_output_root": target,
                "reports_dir": self.root / "reports", "app_support_root": self.root,
                "managed_output_naming_audit": ([], []), "assert_plan_destination_is_managed": None,
                "post_fix_completion_menu": None, "load_user_settings": {},
            }.items():
                stack.enter_context(patch.object(r, key, return_value=value))
            stack.enter_context(patch.object(r, "identify_mkv", side_effect=lambda tool, path: installed.get(path, data)))
            stack.enter_context(patch.object(r, "process_plan", side_effect=process))
            prompt = stack.enter_context(patch("builtins.input", side_effect=answers))
            outcome = LifecycleService().assess(source, "batch")
        self.assertEqual(outcome.status, "success", self.output.getvalue()[-1600:])
        self.assertEqual(sum("Choose a track" in str(c) for c in prompt.call_args_list), 1)
        self.assertIn("verified: 1/1", Path(outcome.report).read_text())

    def test_assess_resolve_remux_reassess(self):
        self.assessment_flow(True)

    def test_assess_direct_remux_reassess(self):
        self.assessment_flow(False)

    def test_hades_provider_spelling_and_absolute_profile(self):
        from test_v083 import catalogue
        root = self.root / "Saint Seiya - Hades [REMUX]"
        files, expected = [], {}
        db = catalogue({1: 73, 4: 13, 5: 12, 6: 6})
        self.profile["episode_detection"]["mode"] = "absolute"
        labels = {1: "Sanctuary Arc"}
        for n, (name, count) in enumerate(zip(("Sanctuary", "Inferno", "Elysium"), (13, 12, 6)), 1):
            labels[n+3] = "Hades Chapter - " + ("Elysion" if n == 3 else name)
            for e in range(1, count+1):
                path = root / f"Chapter {n} - {name}" / f"Episode {len(files)+1:03}.mkv"
                files.append(path)
                expected[path] = n+3, e
        with patch.object(r, "season_name_for_output", side_effect=lambda p, s: labels[s]):
            batch = r.build_episode_identity_inference(self.root, root, files, self.profile, db)
        with patch("builtins.input", return_value="y") as ask:
            r.confirm_episode_mapping(batch)
            ask.assert_called_once()
        for path, pair in expected.items():
            plan = r.EpisodePlan(path)
            r.identify_episode(path, self.profile, db, plan, batch)
            self.assertEqual((plan.identity.season, plan.identity.episode), pair)
            self.assertFalse(plan.reviews)

    def test_no_preview_for_explicit_pair(self):
        root = self.root / "Arc 2"
        batch = r.build_episode_identity_inference(self.root, root, [root / "Show S02E03.mkv"],
                                                   self.profile, TitleDB(by_season_episode={(2, 3): "X"}))
        with patch("builtins.input") as ask:
            r.confirm_episode_mapping(batch)
            ask.assert_not_called()
        self.assertEqual(batch.auto_count, 1)

    def test_session_change_invalidates_decision(self):
        import os
        p = self.competing()
        self.resolve([p], ["3"])
        with patch.dict(os.environ, KURINA_SESSION_ID="other"):
            self.assertTrue(self.rebuild([p])[0].ambiguities)

    def test_selected_variant_rebound_by_signature(self):
        p = self.competing()
        with patch.object(r, "_remember_semantic_choice"):
            self.resolve([p], ["1"])
        before = p.roles["sub_full:fr"].name
        for t in p.source_json["tracks"][2:]:
            t["id"] = 5-t["id"]
        fresh = self.rebuild([p])[0]
        self.assertFalse(fresh.ambiguities)
        self.assertEqual(fresh.roles["sub_full:fr"].name, before)

    def test_lost_candidate_requires_review(self):
        p = self.competing()
        self.resolve([p], ["3"])
        p.source_json["tracks"].pop()
        self.assertTrue(self.rebuild([p])[0].reviews)

    def test_only_changed_role_reopens_in_same_observation(self):
        plan = self.plan(1, stream(2, "subtitles", "fr", "Full A"),
                         stream(3, "subtitles", "fr", "Full B"),
                         stream(4, tag="es", name="SPA"), stream(5, tag="es-419", name="SPA-LA"))
        self.resolve([plan], ["3", "3"])
        plan.source_json["tracks"][2]["codec"] = "SubRip"
        fresh = self.rebuild([plan])[0]
        self.assertIn("audio:es#alt1", fresh.roles)
        self.assertEqual(len(fresh.ambiguities), 1)
        self.resolve([fresh], ["3"])

    def test_standalone_origin_reconfirms_competition(self):
        p = self.plan(1, stream(2, tag="es-ES"), stream(3, tag="es-419"), season=1)
        self.assertFalse(p.ambiguities)
        self.assertTrue(r.batch_includes_series_origin([p]))
        fresh = self.rebuild([p])
        self.assertTrue(fresh[0].ambiguities)
        self.resolve(fresh, ["3"])
