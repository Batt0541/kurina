"""Related ASS revisions cannot supply exact historical track association."""
from contextlib import ExitStack
from dataclasses import replace
import unittest
from unittest.mock import patch

from kurina.source_fusion import controlled_render as cr, render_validation as rgb
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.font_authority import State
from kurina.source_fusion.publication import Verdict, capture_receipt, evaluate_publication_readiness
from .container_evidence import association, _track
from .revision_evidence import align, fonts, records
from .test_canonical_plan import cue, style
from .test_canonical_transform import source
from .test_publication import fixture
from .test_render_validation import FONT, HEADER


def comments(value):
    return cue(text=value).replace("Dialogue:", "Comment:")


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.rows = "".join(cue(text=f"caption {n}") for n in range(20))
        self.notes = comments("one") + comments("two")
        self.default = style("Default", FONT)
        self.text = HEADER + source(self.rows + self.notes, self.default)
        self.doc = parse_document(self.text.encode())
        self.e = fixture(self.text)

    def evaluate(self, e, receipt=None):
        return evaluate_publication_readiness(self.text.encode(), e.transformation.candidate,
                                              e.scope, e, receipt or capture_receipt(e))

    def pack_only(self):
        f = self.e.controlled
        pin = replace(f.provenance[0], documents=(), track="", extraction="")
        return replace(self.e, scope=replace(self.e.scope, track=None, extraction=None),
                       controlled=replace(f, provenance=(pin,), associated=False,
                                          verdict=cr.Verdict.PROVENANCE_UNVERIFIED))

    def related(self, text):
        other = parse_document(text.encode())
        with self.assertRaises(ValueError):
            association(self.doc, other)
        # A pin for the recovered document cannot be replayed against this source.
        f = self.e.controlled
        foreign = replace(f.provenance[0], documents=(other.digest,), extraction=other.digest)
        scope = replace(self.e.scope, extraction=other.digest)
        wrong = replace(self.e, scope=scope, controlled=replace(f, provenance=(foreign,)))
        self.assertIs(self.evaluate(wrong).verdict, Verdict.BLOCKED)
        result = self.evaluate(self.pack_only())
        self.assertIs(result.verdict, Verdict.REVIEW)
        self.assertIs(result.authority, State.PARTIAL)
        self.assertIn("unverified_track_provenance", {c.code for c in result.checks})
        return align(records(self.doc, "dialogue"), records(other, "dialogue"))

    def test_exact_track(self):
        self.assertEqual(association(self.doc, self.doc)[:2], (1, 22))
        self.assertIs(self.evaluate(self.e).verdict, Verdict.READY)

    def test_systematic_revision_still_needs_association(self):
        fx = cue(text="effect").replace("01.00", "00.00")
        old = HEADER + source(self.rows.replace(",Default,", ",Alias,") + fx
                              + comments("two") + comments("one"), self.default + style("Alias", FONT))
        result = self.related(old)
        self.assertEqual(len(result.style_only), 20)
        self.assertEqual(result.unmatched_right, (20,))

    def test_retimed(self):
        result = self.related(self.text.replace("01.00", "09.00"))
        self.assertEqual(len(result.end_only), 20)

    def test_rewritten(self):
        self.assertEqual(len(self.related(self.text.replace("caption", "different")).unmatched_left), 20)

    def test_only_shared_fonts(self):
        self.related(HEADER + source(cue(text="unrelated").replace("01.00", "15.00"), self.default))

    def test_same_episode_unrelated_translation(self):
        self.related(HEADER + source(cue(text="a separate translation"), self.default))

    def test_style_divergence_even_with_identical_dialogue(self):
        self.assertEqual(len(self.related(self.text.replace(",24,", ",42,")).exact), 20)

    def test_font_divergence(self):
        other = self.text.replace(FONT, "Other")
        self.assertNotEqual(fonts(self.doc), fonts(parse_document(other.encode())))
        self.related(other)

    def test_override_change(self):
        self.related(self.text.replace("caption", r"{\pos(12,9)\k20}caption"))

    def test_comment_change(self):
        self.related(self.text.replace("one", "three"))

    def test_ambiguous_pairs_are_not_guessed(self):
        row = records(self.doc, "dialogue")[0]
        result = align((row, row), (row,))
        self.assertFalse(result.exact or result.style_only or result.end_only)
        self.assertEqual(result.unmatched_left, (0, 1))

    def test_wrong_role_or_language(self):
        for language, forced in (("eng", False), ("fre", True)):
            entry = dict(type="subtitles", id=5, properties=dict(
                language=language, forced_track=forced, codec_id="S_TEXT/ASS"))
            with self.assertRaises(ValueError):
                _track([entry], "French Full")

    def test_wrong_episode_or_container_track(self):
        receipt = capture_receipt(self.e)
        for fields in (dict(episode="other"), dict(container="f"*64), dict(track="99"),
                       dict(extraction="e"*64), dict(source="d"*64)):
            with self.subTest(fields=fields):
                e = replace(self.e, scope=replace(self.e.scope, **fields))
                self.assertIsNot(self.evaluate(e, receipt).verdict, Verdict.READY)

    def test_stale_candidate(self):
        e = replace(self.e, transformation=replace(self.e.transformation, candidate_digest="e"*64))
        self.assertIs(self.evaluate(e, capture_receipt(self.e)).verdict, Verdict.STALE_EVIDENCE)

    def test_controlled_mismatch_or_missing_environment(self):
        e = self.pack_only()
        self.assertIs(self.evaluate(replace(e, assets=())).verdict, Verdict.BLOCKED)
        f = replace(e.controlled, candidate=())
        self.assertIs(self.evaluate(replace(e, controlled=f)).verdict, Verdict.BLOCKED)

    def test_no_association_upgrade_or_side_effects(self):
        e = self.pack_only()
        with ExitStack() as stack:
            for name in ("builtins.open", "io.open", "os.open", "os.mkdir", "subprocess.Popen",
                         "kurina.engine.runtime.process_plan", "kurina.engine.runtime.validate_output",
                         "kurina.engine.runtime.build_mkvmerge_command"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertIs(self.evaluate(e).verdict, Verdict.REVIEW)
            self.assertIs(e.host.state, rgb.State.UNVERIFIED)
            self.assertFalse(e.controlled.associated)
