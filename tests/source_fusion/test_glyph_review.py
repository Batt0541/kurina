"""R4 regression evidence. No new permission to publish ambiguous or missing glyphs."""
from dataclasses import replace
import unittest

from kurina.source_fusion import controlled_render as cr, font_assets, render_validation as rgb
from kurina.source_fusion.font_authority import State
from kurina.source_fusion.publication import Verdict, capture_receipt, evaluate_publication_readiness
from .test_fallback import repeated
from .test_publication import fixture
from .test_render_validation import cue, script
from .test_rendering_identity import binary


class GlyphReviewTests(unittest.TestCase):
    def setUp(self):
        self.prepare("A\u2b1b")

    def prepare(self, content):
        text = script(cue(text=content))
        self.source = text.encode()
        e = fixture(text)
        a = font_assets._read("regular.ttf", binary())
        b = font_assets._read("light.ttf", binary()+b"distinct")
        self.assets = a, b
        f = e.controlled
        pins = tuple(replace(f.provenance[0], attachment_id=str(i), uid=str(100+i),
                             path=x.path, filename=x.filename, recovered_digest=x.digest)
                     for i, x in enumerate(self.assets, 1))
        choice, = f.original[0].choices

        def selected(asset):
            return replace(choice, selected=replace(choice.selected, file=asset.digest+".ttf",
                                                    digest=asset.digest, face=asset.faces[0]))

        self.first, self.second = map(selected, self.assets)
        self.batch = replace(f.original[0], choices=(self.first,))
        self.clean = replace(f, original=(self.batch,), candidate=(self.batch,), provenance=pins)
        self.e = repeated(replace(e, controlled=self.clean, assets=self.assets))
        self.failed = replace(self.batch, diagnostics=(
            (1, "Glyph 0x2B1B not found, selecting one more font"),
            (1, "failed to find any fallback with glyph 0x2B1B")))
        self.missing = replace(self.clean, original=(self.failed,), candidate=(self.failed,),
                               verdict=cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)

    def evaluate(self, e):
        return evaluate_publication_readiness(self.source, e.transformation.candidate, e.scope,
                                              e, capture_receipt(e))

    def test_stable_choice_does_not_resolve_different_inputs(self):
        self.prepare("A")
        result = self.evaluate(self.e)
        self.assertIs(result.authority, State.AMBIGUOUS)
        self.assertIs(result.verdict, Verdict.REVIEW)
        self.assertFalse(result.rendering_inputs[0].equivalent)
        self.assertIs(self.e.host.state, rgb.State.UNVERIFIED)

    def test_different_repeat_stays_review(self):
        self.prepare("A")
        other = (replace(self.batch, choices=(self.second,)),)
        observation = replace(self.clean, original=other, candidate=other)
        e = replace(self.e, repeat=replace(self.e.repeat, observation=observation))
        self.assertIs(self.evaluate(e).verdict, Verdict.REVIEW)

    def test_candidate_binary_or_face_changes(self):
        self.prepare("A")
        for selected in (self.second.selected, replace(self.first.selected, index=1)):
            choice = replace(self.first, selected=selected)
            trace = (replace(self.batch, choices=(choice,)),)
            self.blocked(replace(self.clean, candidate=trace))

    def blocked(self, f):
        result = self.evaluate(repeated(replace(self.e, controlled=f)))
        self.assertIs(result.verdict, Verdict.BLOCKED)

    def test_identical_unresolved_glyph_alone(self):
        f = replace(self.missing, provenance=self.missing.provenance[:1])
        result = self.evaluate(repeated(replace(self.e, assets=self.assets[:1], controlled=f)))
        self.assertIs(result.verdict, Verdict.REVIEW)
        self.assertIs(result.authority, State.AUTHORITATIVE)
        self.assertIn("missing_glyph", {c.code for c in result.checks})

    def test_identical_missing_glyph_and_unrelated_ambiguity(self):
        result = self.evaluate(repeated(replace(self.e, controlled=self.missing)))
        self.assertIs(result.verdict, Verdict.REVIEW)
        self.assertTrue({"missing_glyph", "glyph_fallback", "ambiguous_authority"} <=
                        {c.code for c in result.checks if c.state is Verdict.REVIEW})

    def test_glyph_gained_or_lost(self):
        self.blocked(replace(self.missing, original=(self.batch,)))
        self.blocked(replace(self.missing, candidate=(self.batch,)))

    def test_fallback_chain_diverges(self):
        changed = replace(self.failed, choices=(self.first, self.second))
        self.blocked(replace(self.missing, candidate=(changed,)))

    def test_different_placeholder_pixels(self):
        report = self.missing.comparison
        sample = replace(report.samples[0], candidate_digest="e"*64)
        self.blocked(replace(self.missing, comparison=replace(
            report, samples=(sample,)+report.samples[1:])))

    def test_host_diagnostic_cannot_replace_controlled_evidence(self):
        host = replace(self.e.host, reasons=("missing glyph",))
        result = self.evaluate(replace(self.e, host=host, controlled=None, repeat=None))
        self.assertIs(result.verdict, Verdict.BLOCKED)

    def test_incomplete_candidate_inventory(self):
        self.assertIs(self.evaluate(replace(self.e, assets=self.assets[:1])).verdict, Verdict.BLOCKED)
