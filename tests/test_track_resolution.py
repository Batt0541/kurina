"""Synthetic track-selection contracts. No media or external probes required."""
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from kurina.application import track_identity as policy
from kurina.domain.media import EpisodePlan
from kurina.engine import runtime as r


def stream(i, name="", tag="", kind="audio", lang="und", **props):
    return dict(id=i, type=kind, codec="ASS" if kind == "subtitles" else "Opus",
                properties=dict(track_name=name, language=lang, language_ietf=tag, **props))


def sub(i, name="", tag="", **props):
    return stream(i, name, tag, "subtitles", **props)


class Selection(TestCase):
    def setUp(self):
        self.profile = {"original_language": "ja",
                        "audio": {"order": ["ja", "es", "pt"], "required": ["ja"]},
                        "subtitles": {"full_order": ["fr"], "forced_order": ["fr"]},
                        "regional_preferences": {}}
        for name in ("_ffprobe_streams", "subtitle_event_count"):
            mock = patch.object(r, name, return_value=None)
            mock.start()
            self.addCleanup(mock.stop)

    def plan(self, *items, name="Show - 01.mkv", season=1, refresh=False):
        data = {"tracks": [stream(0, kind="video"), stream(1, "Japanese", "ja"), *items],
                "attachments": [{"file_name": "font.ttf"}]}
        before = deepcopy(data)
        plan = EpisodePlan(Path(name))
        plan.identity.season = season
        r.classify_tracks(data, self.profile, plan, review_ranked_choices=refresh)
        self.assertEqual(data, before)
        self.assertEqual(set(plan.track_dispositions), {t["id"] for t in data["tracks"][1:]})
        return plan

    def choose(self, plans, answers, expected=True):
        with patch("builtins.input", side_effect=answers), patch("sys.stdout", new_callable=StringIO) as out:
            self.assertEqual(r.resolve_batch_ambiguities(plans, self.profile), expected)
        return out.getvalue()

    def spanish(self, **kw):
        return self.plan(stream(2, "SPA-LA", "es-419"), stream(3, "SPA", "es-ES"), **kw)

    def test_explicit_tags(self):
        p = self.spanish()
        self.assertEqual([p.track_identities[i].region for i in (2, 3)], ["419", "ES"])
        self.assertEqual(p.track_dispositions[3], "eligible")
        self.assertFalse(p.processable)

    def test_generic_and_short_labels(self):
        for name in ("es", "SPA", "Spanish"):
            p = self.plan(stream(2, name))
            self.assertEqual((p.track_identities[2].language, p.track_identities[2].region), ("es", ""))

    def test_title_variants(self):
        for name, tag in [("SPA-LA", "es-419"), ("LatAm", "es-419"), ("Spain", "es-ES"),
                          ("Spanish Latin America", "es-419"), ("Castilian", "es-ES"), ("España", "es-ES"),
                          ("es-MX", "es-MX"), ("POR", "pt-"), ("PT-PT", "pt-PT"), ("Brazilian", "pt-BR"),
                          ("Brazilian Portuguese", "pt-BR"), ("Portugal", "pt-PT"), ("PT-BR", "pt-BR")]:
            claim = self.plan(stream(2, name)).track_identities[2]
            self.assertEqual(f"{claim.language}-{claim.region}", tag, name)

    def test_conflict_requires_confirmation(self):
        p = self.plan(stream(2, "Castilian", "es-419"))
        self.assertEqual(p.track_identities[2].region, "419")
        self.assertTrue(p.track_identities[2].conflict)
        self.assertEqual(p.track_dispositions[2], "unresolved")
        self.assertFalse(p.processable)

    def test_metadata_precedence(self):
        i = self.plan(stream(2, "", "pt-BR", lang="spa")).track_identities[2]
        self.assertEqual(i.language, "pt")
        self.assertTrue(i.conflict)
        self.assertIn("Matroska spa", i.evidence)

    def test_audio_roles(self):
        p = self.plan(stream(2, "Spanish", "es"), stream(3, "Commentary", "es"),
                      stream(4, "Audio Description", "es"))
        self.assertEqual([p.track_identities[n].role for n in (2, 3, 4)],
                         ["dialogue", "commentary", "description"])
        self.assertEqual(p.roles["audio:es"].id, 2)

    def test_subtitle_semantics(self):
        p = self.plan(sub(2, "Full Dialogue", "fr"), sub(3, "Signs and Songs", "fr"),
                      sub(4, "SDH", "en"), sub(5, "commentary", "en"))
        self.assertEqual([p.track_identities[i].role for i in range(2, 6)],
                         ["full", "songs/signs", "sdh", "commentary"])
        self.assertEqual(p.roles["sub_forced:fr"].id, 3)
        self.assertEqual(p.roles["sub_full:fr"].id, 2)

    def test_forced_flag_wins(self):
        p = self.plan(sub(2, "Full Dialogue", "fr", forced_track=True, default_track=True))
        self.assertEqual(p.roles["sub_forced:fr"].id, 2)

    def test_density(self):
        with patch.object(r, "subtitle_event_count", side_effect=[10, 500]):
            p = self.plan(sub(2, "", "fr"), sub(3, "", "fr"))
        self.assertEqual(p.track_identities[2].role, "forced")
        self.assertEqual(p.track_identities[3].role, "full")

    def test_unknown_role_outside_policy(self):
        p = self.plan(sub(2, "", "en"))
        self.assertEqual(p.track_identities[2].role, "unknown")
        self.assertEqual(p.track_dispositions[2], "unresolved")
        self.assertFalse(p.drop_tracks)

    def test_hades_unknown_ass(self):
        self.profile["subtitles"]["preferred_full"] = ["fr"]
        p = self.plan(sub(2), name="Show - 01 [bdrip.vostfr.1080p].mkv")
        self.assertFalse(p.processable)
        self.assertIn("VOSTFR", str(p.reviews))
        self.assertFalse(p.drop_tracks)
        with self.assertRaises(ValueError):
            r.build_mkvmerge_command("mkvmerge", p, self.profile, Path("out.mkv"))
        self.choose([p], ["1"])
        self.assertEqual(p.status, "READY")
        self.assertEqual(p.roles["sub_full:fr"].codec, "ASS")
        cmd = r.build_mkvmerge_command("mkvmerge", p, self.profile, Path("out.mkv"))
        self.assertEqual(cmd[cmd.index("--subtitle-tracks")+1], "2")
        self.assertNotIn("--no-attachments", cmd)
        self.assertEqual(p.source_json["tracks"][-1], sub(2))

    def test_unknown_audio_cannot_disappear(self):
        p = self.plan(stream(2))
        self.choose([p], ["0"], False)
        self.assertFalse(p.processable)
        self.assertFalse(p.drop_tracks)
        self.assertEqual(p.track_dispositions[2], "unresolved")
        self.choose([p], ["x"])
        self.assertEqual(p.track_dispositions[2], "explicitly excluded")

    def test_unique_preference_across_ten(self):
        self.profile["regional_preferences"]["es"] = ["es-ES", "es", "es-419"]
        for n in range(1, 11):
            p = self.spanish(name=f"Show S02E{n:02}.mkv")
            self.assertEqual(p.roles["audio:es"].name, "SPA")
            self.assertEqual(p.track_identities[2].region, "419")

    def test_short_label_alone_never_proves_spain(self):
        self.profile["regional_preferences"]["es"] = ["es-ES", "es", "es-419"]
        p = self.plan(stream(2, "SPA", "es", default_track=True), stream(3, "SPA-LA", "es"))
        self.assertFalse(p.processable)
        self.assertEqual(set(p.ambiguities[0]["candidate_ids"]), {2, 3})

    def test_portuguese(self):
        self.profile["regional_preferences"]["pt"] = ["pt-PT", "pt-BR"]
        for a, b in [("PT-BR", "PT-PT"), ("Brazilian Portuguese", "European Portuguese")]:
            p = self.plan(stream(2, a, "pt"), stream(3, b, "pt"))
            self.assertEqual(p.roles["audio:pt"].id, 3)

    def test_missing_language_policy_and_regional_fallback(self):
        for tier, status in [("required", "REVIEW"), ("preferred", "INCOMPLETE"), ("optional", "READY")]:
            self.profile["audio"] = {"order": ["ja", "es"], tier: ["es"]}
            self.profile["regional_preferences"]["es"] = ["es-ES"]
            self.assertEqual(self.plan().status, status)
            self.assertEqual(self.plan(stream(2, "LatAm", "es")).roles["audio:es"].id, 2)

    def test_full_menu_partial_coverage(self):
        a, b = self.spanish(), self.plan(stream(2, "SPA", "es-ES"))
        out = self.choose([a, b], ["1"])
        for text in ("SPA-LA", "SPA", "1/2", "2/2", "Keep all", "Explicitly exclude"):
            self.assertIn(text, out)
        self.assertEqual(a.roles["audio:es"].name, "SPA-LA")

    def test_keep_both(self):
        p = self.spanish()
        self.choose([p], ["3"])
        self.assertIn("audio:es#alt1", r.role_order(p, self.profile))
        self.assertFalse(p.drop_tracks)

    def test_cancel(self):
        p = self.spanish()
        self.choose([p], ["0"], False)
        self.assertTrue(p.reviews)
        self.assertFalse(p.drop_tracks)

    def test_exclusion_requires_decision(self):
        p = self.spanish()
        self.choose([p], ["x"])
        self.assertEqual(p.excluded_ids, {2, 3})
        self.assertNotIn("audio:es", p.roles)

    def test_required_cannot_be_excluded(self):
        self.profile["audio"]["required"].append("es")
        p = self.spanish()
        self.choose([p], ["x"], False)
        self.assertFalse(p.processable)

    def test_signature_not_position(self):
        a = self.spanish()
        b = self.plan(stream(2, "SPA", "es-ES"), stream(8, "SPA-LA", "es-419"), name="Show - 02.mkv")
        self.choose([a, b], ["2", "b"])
        self.assertEqual([p.roles["audio:es"].id for p in (a, b)], [3, 2])

    def test_narrow_scope(self):
        for scope in ("s", "c", "e"):
            a = self.spanish()
            b = self.spanish(name="Other - 02.mkv", season=2)
            self.choose([a, b], ["1", scope, "2"])
            self.assertNotEqual(a.roles["audio:es"].id, b.roles["audio:es"].id)

    def test_saved_set_reordered_and_changed(self):
        p = self.spanish()
        claims = [p.track_identities[i] for i in (2, 3)]
        saved = dict(signature=policy.candidate_key(claims), chosen=list(claims[0].signature))
        self.assertEqual(policy.remembered_index(saved, claims[::-1]), 1)
        with patch.object(r, "_load_saved_audio_source_preference", return_value=saved):
            self.assertEqual(self.spanish().roles["audio:es"].id, 2)
            changed = self.plan(stream(2, "SPA", "es-ES"), stream(3, "Mexican", "es-MX"))
            self.assertFalse(changed.processable)

    def test_scoped_unknown_ass(self):
        plans = [self.plan(sub(i+2), name=f"Hades - {i:02} [VOSTFR.1080p].mkv") for i in range(1, 14)]
        output = self.choose(plans, ["1", "c"])
        self.assertIn("13 file(s)", output)
        self.assertEqual([p.roles["sub_full:fr"].id for p in plans], list(range(3, 16)))
        self.assertTrue(all(not p.drop_tracks for p in plans))

    def test_cohort_preserves_technical_metadata(self):
        a = self.spanish(name="Show - 01 [1080p].mkv")
        b = self.spanish(name="Show - 02 [720p].mkv")
        self.choose([a, b], ["1", "c", "2"])
        self.assertNotEqual(a.roles["audio:es"].id, b.roles["audio:es"].id)

    def test_unknown_season_applies_only_to_first(self):
        a = self.spanish(season=None)
        b = self.spanish(name="Show - 02.mkv", season=None)
        self.choose([a, b], ["1", "s", "2"])
        self.assertNotEqual(a.roles["audio:es"].id, b.roles["audio:es"].id)

    def test_release_evidence_does_not_cross_signatures(self):
        a = self.plan(sub(2), name="Show - 01 [VOSTFR].mkv")
        b = self.plan(sub(2), name="Show - 02 [MULTI].mkv")
        self.choose([a, b], ["1", "0"], False)
        self.assertTrue(a.processable)
        self.assertFalse(b.processable)

    def test_persistence_opt_in(self):
        self.profile["metadata"] = {"series_id": 45}
        with patch("kurina.storage.default_database") as db, patch.object(r, "_load_saved_audio_source_preference"):
            self.choose([self.spanish()], ["2", "n"])
            db.return_value.set_user_decision.assert_not_called()
            self.choose([self.spanish()], ["1", "y"])
            sid, key, value = db.return_value.set_user_decision.call_args.args
            self.assertEqual((sid, key), (45, "audio_source_family:audio:es"))
            self.assertEqual(len(value["signature"]), 2)
            self.assertEqual(value["chosen"][2], "419")

    def test_family_cannot_collapse_regions(self):
        p = self.plan(stream(2, "Studio Dub", "es-419"), stream(3, "Studio Dub", "es-ES"))
        self.assertEqual(p.track_identities[2].family, p.track_identities[3].family)
        self.assertEqual(r.apply_audio_source_family_preference([p], "audio:es", "studio dub"), (0, 1))
        self.assertEqual(set(p.ambiguities[0]["candidate_ids"]), {2, 3})

    def test_review_includes_lower_ranked(self):
        self.profile["regional_preferences"]["es"] = ["es-ES", "es-419"]
        p = self.plan(stream(2, "Spain", "es-ES"), stream(3, "Castilian", "es-ES"),
                      stream(4, "LatAm", "es-419"))
        self.assertEqual(set(p.ambiguities[0]["candidate_ids"]), {2, 3, 4})
        self.choose([p], ["3"])
        self.assertEqual(p.roles["audio:es"].id, 4)

    def test_no_default_bonus_across_unranked_regions(self):
        p = self.plan(stream(2, "Spain", "es-ES", default_track=True), stream(3, "LatAm", "es-419"))
        self.assertFalse(p.processable)
        self.assertFalse(p.drop_tracks)

    def test_accessibility_substitution_requires_confirmation(self):
        p = self.plan(sub(2, "SDH", "fr"))
        self.assertFalse(p.processable)
        self.choose([p], ["1"])
        self.assertEqual(p.roles["sub_full:fr"].id, 2)

    def test_audio_lineage_supports_year_variants(self):
        self.profile["audio"]["order"].append("en")
        a, b = [self.plan(stream(2, f"{year} FUNi Remastered Dub", "en"),
                          stream(3, "Original FUNi Dub", "en"), name=f"Show {n}.mkv")
                for n, year in enumerate((2009, 2010))]
        self.choose([a, b], ["1", "b"])
        self.assertIn("2009", a.roles["audio:en"].name)
        self.assertIn("2010", b.roles["audio:en"].name)

    def test_unsupported_language_cannot_be_overwritten_by_title(self):
        p = self.plan(stream(2, "Spanish", lang="deu"))
        self.assertFalse(p.processable)
        self.assertFalse(p.drop_tracks)

    def test_fresh_baseline_can_select_lower_ranked_region(self):
        self.profile["regional_preferences"]["es"] = ["es-ES", "es-419"]
        p = self.spanish(refresh=True)
        self.assertFalse(p.processable)
        self.choose([p], ["2"])
        self.assertEqual(p.roles["audio:es"].name, "SPA-LA")
