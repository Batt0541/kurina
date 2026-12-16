"""R1 never turns a renderer observation into attachment authority."""
from contextlib import ExitStack
from dataclasses import replace
from struct import pack
import unittest
from unittest.mock import patch

from kurina.source_fusion import controlled_render as cr, font_assets, render_validation as rgb
from kurina.source_fusion.font_authority import State
from kurina.source_fusion.publication import Verdict, capture_receipt, evaluate_publication_readiness
from .test_font_authority import sfnt
from .test_publication import fixture
from .test_render_validation import FONT, script


def binary(offset=0):
    cmap = pack(">HH6I", 12, 0, 28, 0, 1, 65, 90, 1)
    return sfnt(offset=offset, family=FONT, cmap=cmap)


class RenderingIdentityTests(unittest.TestCase):
    def setUp(self):
        self.text = script()
        self.base = fixture(self.text)
        self.a = font_assets._read("one.ttf", binary())
        self.b = replace(self.a, path="two.ttf")
        self.e = self.bundle(self.a, self.b)

    def bundle(self, *assets):
        f = self.base.controlled
        pins = tuple(replace(f.provenance[0], attachment_id=str(i), uid=str(100+i),
                             path=a.path, filename="same.ttf", recovered_digest=a.digest)
                     for i, a in enumerate(assets, 1))
        choice, = f.original[0].choices
        a = assets[0]
        selected = replace(choice.selected, file=a.digest+".ttf", face=a.faces[0], digest=a.digest)
        batches = (replace(f.original[0], choices=(replace(choice, selected=selected),)),)
        return replace(self.base, assets=assets, controlled=replace(
            f, provenance=pins, original=batches, candidate=batches))

    def assess(self, e=None, receipt=None):
        e = e or self.e
        return evaluate_publication_readiness(self.text.encode(), e.transformation.candidate,
                                              self.base.scope, e, receipt or capture_receipt(e))

    def change_trace(self, e, **fields):
        f = e.controlled
        trace = (replace(f.original[0], **fields),)
        return replace(e, controlled=replace(f, original=trace, candidate=trace))

    def assert_review(self, e):
        result = self.assess(e)
        self.assertIs(result.verdict, Verdict.REVIEW, result.checks)
        self.assertFalse(any(g.equivalent for g in result.rendering_inputs))

    def test_duplicates_preserve_both_provenance_records(self):
        result = self.assess()
        self.assertIs(result.verdict, Verdict.READY)
        self.assertIs(result.authority, State.AMBIGUOUS)
        group, = result.rendering_inputs
        self.assertTrue(group.equivalent)
        self.assertEqual(group.faces, ((self.a.digest, 0),))
        self.assertEqual(group.attachments, self.e.controlled.provenance)
        self.assertEqual(len({p.uid for p in group.attachments}), 2)
        self.assertIs(self.e.host.state, rgb.State.UNVERIFIED)

    def test_repeat_without_io_or_remux(self):
        expected = self.assess()
        receipt = capture_receipt(self.e)
        with ExitStack() as stack:
            for name in ("builtins.open", "io.open", "os.open", "os.mkdir", "subprocess.Popen",
                         "kurina.engine.runtime.process_plan", "kurina.engine.runtime.validate_output",
                         "kurina.engine.runtime.build_mkvmerge_command"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertEqual(self.assess(), expected)
        self.assertEqual(receipt, capture_receipt(self.e))

    def test_family_filename_postscript_and_metadata_cannot_replace_digest(self):
        other = font_assets._read(self.b.path, binary()+b"other")
        self.assertEqual(other.faces, self.a.faces)
        self.assertNotEqual(other.digest, self.a.digest)
        e = self.bundle(self.a, other)
        self.assertEqual(len({p.filename for p in e.controlled.provenance}), 1)
        self.assert_review(e)

    def test_changed_binary_invalidates_receipt(self):
        other = font_assets._read(self.b.path, binary()+b"other")
        self.assertIs(self.assess(self.bundle(self.a, other), capture_receipt(self.e)).verdict,
                      Verdict.STALE_EVIDENCE)

    def test_same_digest_changed_length(self):
        self.assert_review(self.bundle(self.a, replace(self.b, length=self.b.length+1)))

    def test_conflicting_face_evidence(self):
        for fields in (dict(index=1), dict(versions=("conflict",)), dict(unicode_ranges=None),
                       dict(unicode_ranges=((65, 67),)), dict(glyph_count=900), dict(width=3)):
            with self.subTest(fields=fields):
                changed = replace(self.b, faces=(replace(self.b.faces[0], **fields),))
                self.assert_review(self.bundle(self.a, changed))

    def test_ttc_distinct_faces_same_bytes(self):
        first = binary(20)
        raw = pack(">4s4I", b"ttcf", 65536, 2, 20, 20+len(first))+first+binary(20+len(first))
        ttc = font_assets._read("one.ttc", raw)
        self.assertEqual(len(ttc.faces), 2)
        e = self.bundle(ttc, replace(ttc, path="two.ttc"))
        self.assert_review(e)
        group, = self.assess(e).rendering_inputs
        self.assertEqual(group.faces, ((ttc.digest, 0), (ttc.digest, 1)))

    def test_wrong_episode(self):
        e = replace(self.e, scope=replace(self.e.scope, episode="different"))
        self.assertIs(self.assess(e).verdict, Verdict.STALE_EVIDENCE)

    def test_wrong_pin(self):
        f = self.e.controlled
        a, b = f.provenance
        for fields in (dict(container="e"*64), dict(uid=a.uid), dict(attachment_id=a.attachment_id),
                       dict(track="2"), dict(verified=False), dict(documents=())):
            with self.subTest(fields=fields):
                e = replace(self.e, controlled=replace(f, provenance=(a, replace(b, **fields))))
                self.assertIs(self.assess(e).verdict, Verdict.BLOCKED)

    def test_pack_only_revision(self):
        scope = replace(self.e.scope, track=None, extraction=None)
        self.base = replace(self.base, scope=scope)
        f = self.e.controlled
        pins = tuple(replace(p, documents=(), track="", extraction="") for p in f.provenance)
        f = replace(f, provenance=pins, associated=False, verdict=cr.Verdict.PROVENANCE_UNVERIFIED)
        e = replace(self.e, scope=scope, controlled=f)
        self.assert_review(e)
        self.assertIn("unverified_track_provenance", {c.code for c in self.assess(e).checks})

    def test_wrong_selected_binary_or_index(self):
        choice, = self.e.controlled.original[0].choices
        for fields in (dict(digest="e"*64), dict(index=1)):
            changed = replace(choice, selected=replace(choice.selected, **fields))
            self.assertIs(self.assess(self.change_trace(self.e, choices=(changed,))).verdict,
                          Verdict.BLOCKED)

    def test_unobserved_request_even_with_equal_pixels(self):
        choice, = self.e.controlled.original[0].choices
        for fields in (dict(weight=700), dict(slant=100), dict(family="DemoPS")):
            changed = replace(choice, selected=replace(choice.selected, **fields))
            self.assert_review(self.change_trace(self.e, choices=(changed,)))

    def test_host_or_probe_alone_insufficient(self):
        for value in (None, self.e.controlled.original[0].choices[0].selected):
            self.assertIs(self.assess(replace(self.e, controlled=value)).verdict, Verdict.BLOCKED)

    def test_trace_disagreement(self):
        f = replace(self.e.controlled, candidate=())
        self.assertIs(self.assess(replace(self.e, controlled=f)).verdict, Verdict.BLOCKED)

    def test_fallback_is_independent(self):
        choice, = self.e.controlled.original[0].choices
        fallback = replace(choice, selected=replace(choice.selected, family="Other"), fallback=True)
        e = self.change_trace(self.e, choices=(choice, fallback))
        result = self.assess(replace(e, controlled=replace(
            e.controlled, verdict=cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)))
        self.assertTrue(result.rendering_inputs[0].equivalent)
        self.assertIn("controlled_fallback", {c.code for c in result.checks})
        self.assertIs(result.verdict, Verdict.REVIEW)

    def test_glyph_failure_is_independent(self):
        e = self.change_trace(self.e, diagnostics=((0, "failed to find any fallback with glyph 0x2B1B"),))
        result = self.assess(replace(e, controlled=replace(
            e.controlled, verdict=cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)))
        self.assertTrue(result.rendering_inputs[0].equivalent)
        self.assertIn("missing_glyph", {c.code for c in result.checks})
        self.assertIs(result.verdict, Verdict.REVIEW)

    def test_unknown_authority(self):
        face = replace(self.a.faces[0], weight=None)
        a = replace(self.a, faces=(face,))
        e = self.bundle(a, replace(a, path="other.ttf"))
        self.assert_review(e)
        self.assertIn("unknown_font_authority", {c.code for c in self.assess(e).checks})

    def test_v1_receipt_never_reinterpreted(self):
        old = replace(self.e, schema="publication-v1")
        self.assertIs(self.assess(old).verdict, Verdict.STALE_EVIDENCE)
        self.assertIs(self.assess(receipt=capture_receipt(old)).verdict, Verdict.STALE_EVIDENCE)

    def test_selected_other_verified_binary_cannot_prove_duplicate(self):
        # The extra face is valid for this pack but has a different static weight.
        other = font_assets._read("bold.ttf", sfnt(family=FONT, weight=700))
        e = self.bundle(self.a, self.b, other)
        choice, = e.controlled.original[0].choices
        changed = replace(choice, selected=replace(choice.selected, digest=other.digest,
                                                   file=other.digest+".ttf", face=other.faces[0]))
        self.assert_review(self.change_trace(e, choices=(choice, changed)))

    def test_selected_other_collection_index_cannot_prove_duplicate(self):
        first = binary(20)
        raw = pack(">4s4I", b"ttcf", 65536, 2, 20, 20+len(first))+first+sfnt(
            offset=20+len(first), family=FONT, weight=700)
        a = font_assets._read("one.ttc", raw)
        e = self.bundle(a, replace(a, path="two.ttc"))
        choice, = e.controlled.original[0].choices
        changed = replace(choice, selected=replace(choice.selected, face=a.faces[1], index=1))
        self.assert_review(self.change_trace(e, choices=(changed,)))

    def test_missing_cmap_does_not_establish_equivalence(self):
        a = font_assets._read("one.ttf", sfnt(family=FONT))
        self.assert_review(self.bundle(a, replace(a, path="two.ttf")))

    def test_old_policy_receipt_with_current_candidate(self):
        receipt = replace(capture_receipt(self.e), schema="publication-v1")
        self.assertIs(self.assess(receipt=receipt).verdict, Verdict.STALE_EVIDENCE)

    def test_three_distinct_uids(self):
        third = replace(self.a, path="three.ttf")
        e = self.bundle(self.a, self.b, third)
        decision = self.assess(e)
        self.assertIs(decision.verdict, Verdict.READY)
        self.assertIs(decision.authority, State.AMBIGUOUS)
        self.assertEqual(len(decision.rendering_inputs[0].attachments), 3)
        conflict = replace(third, length=third.length-1)
        self.assert_review(self.bundle(self.a, self.b, conflict))
