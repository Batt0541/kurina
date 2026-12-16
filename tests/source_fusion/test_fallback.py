"""R2 synthetic controls. No host fonts, media or renderer required."""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import replace
from struct import pack
import unittest
from unittest.mock import patch

from kurina.source_fusion import controlled_render as cr, font_assets, render_validation as rgb
from kurina.source_fusion.fallback import Repeat
from kurina.source_fusion.font_authority import State
from kurina.source_fusion.font_selection import Selection
from kurina.source_fusion.publication import Verdict, capture_receipt, evaluate_publication_readiness
from .test_font_authority import sfnt
from .test_publication import fixture
from .test_render_validation import FONT, cue, script


def asset(name, family, weight=400):
    cmap = pack(">HH6I", 12, 0, 28, 0, 1, 32, 126, 1)
    return font_assets._read(name, sfnt(family=family, weight=weight, cmap=cmap))


def repeated(e):
    return replace(e, repeat=Repeat("first", "second", deepcopy(e.controlled)))


def example(unknown=False, duplicate=False):
    text = script(cue()+cue("Other"), ("Default", "Other"))
    text = text.replace("Other,"+FONT, "Other,Absent")
    if unknown:
        text = text.replace(FONT, "Absent")
    e = fixture(text)
    original = asset("first.ttf", FONT)
    substitute = asset("sub.ttf", "Substitute")
    assets = (original, substitute)
    if duplicate:
        assets += (replace(original, path="copy.ttf"),)
    f = e.controlled
    pins = tuple(replace(f.provenance[0], attachment_id=str(i), uid=str(100+i),
                         path=a.path, recovered_digest=a.digest) for i, a in enumerate(assets, 1))

    def choice(family, a, fallback):
        return cr.Choice(Selection(family, 400, 0, a.digest+".ttf", a.digest, 0, "DemoPS", a.faces[0]),
                         fallback)

    choices = (choice("Absent", substitute, True),)
    if not unknown:
        choices = (choice(FONT, original, False),)+choices
    trace = (replace(f.original[0], choices=choices),)
    context = rgb.FontContext(rgb.FontStatus.PARTIAL, tuple(c.selected.family for c in choices),
                              ("Absent",), tuple(c.selected.family+" -> DemoPS [0]" for c in choices),
                              True, True)
    f = replace(f, original=trace, candidate=trace, provenance=pins,
                comparison=replace(f.comparison, fonts=context),
                verdict=cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK,
                reason="Controlled substitution or glyph fallback")
    return text.encode(), repeated(replace(e, controlled=f, assets=assets))


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.raw, self.e = example()
        self.f = self.e.controlled
        self.batch, = self.f.original
        self.direct, self.sub = self.batch.choices

    def assess(self, e=None, receipt=None):
        e = e or self.e
        return evaluate_publication_readiness(self.raw, e.transformation.candidate, self.e.scope,
                                              e, receipt or capture_receipt(e))

    def rejected(self, f):
        result = self.assess(repeated(replace(self.e, controlled=f)))
        self.assertIn(result.verdict, (Verdict.BLOCKED, Verdict.REVIEW, Verdict.UNSUPPORTED))
        self.assertFalse(any(item.equivalent for item in result.fallbacks))

    def test_exact_substitution(self):
        result = self.assess()
        self.assertIs(result.verdict, Verdict.READY, result.checks)
        self.assertIs(result.authority, State.PARTIAL)
        self.assertIs(self.e.host.state, rgb.State.UNVERIFIED)
        self.assertIs(self.f.verdict, cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)
        item, = result.fallbacks
        self.assertTrue(item.equivalent and item.deterministic)
        self.assertEqual(item.original, item.candidate)
        self.assertIn("Substitute", item.original.face.families)
        self.assertIn("controlled_fallback_equivalent", {c.code for c in result.checks})

    def test_unknown_stays_independent(self):
        self.raw, self.e = example(unknown=True)
        result = self.assess()
        self.assertIs(result.authority, State.UNKNOWN)
        self.assertTrue(result.fallbacks[0].equivalent)
        self.assertEqual([c.code for c in result.checks if c.state is Verdict.REVIEW],
                         ["unknown_font_authority"])
        self.assertIs(result.verdict, Verdict.REVIEW)

    def test_duplicate_and_fallback(self):
        self.raw, self.e = example(duplicate=True)
        result = self.assess()
        self.assertIs(result.verdict, Verdict.READY)
        self.assertIs(result.authority, State.AMBIGUOUS)
        self.assertTrue(result.rendering_inputs[0].equivalent and result.fallbacks[0].equivalent)

    def test_unassociated(self):
        self.e = replace(self.e, scope=replace(self.e.scope, track=None, extraction=None))
        pins = tuple(replace(p, track="", extraction="", documents=()) for p in self.f.provenance)
        f = replace(self.f, provenance=pins, associated=False, verdict=cr.Verdict.PROVENANCE_UNVERIFIED)
        result = self.assess(repeated(replace(self.e, controlled=f)))
        self.assertIs(result.verdict, Verdict.REVIEW)
        self.assertIn("unverified_track_provenance", {c.code for c in result.checks})

    def test_glyph_diagnostics(self):
        for message, code in (("failed to find any fallback with glyph 0x2B1B", "missing_glyph"),
                              ("fallback", "glyph_fallback")):
            trace = (replace(self.batch, diagnostics=((1, message),)),)
            f = replace(self.f, original=trace, candidate=trace)
            result = self.assess(repeated(replace(self.e, controlled=f)))
            self.assertIs(result.verdict, Verdict.REVIEW)
            self.assertIn(code, {c.code for c in result.checks})
            self.assertFalse(result.fallbacks[0].equivalent)

    def test_candidate_selection_disagrees(self):
        for change in (dict(digest="0"*64), dict(index=1), dict(weight=700), dict(slant=100),
                       dict(family="Other"), dict(reported_name="OtherPS")):
            with self.subTest(change=change):
                changed = replace(self.sub, selected=replace(self.sub.selected, **change))
                trace = (replace(self.batch, choices=(self.direct, changed)),)
                self.rejected(replace(self.f, candidate=trace))

    def test_order(self):
        trace = (replace(self.batch, choices=(self.sub, self.direct)),)
        self.rejected(replace(self.f, candidate=trace))

    def test_flag_disagrees(self):
        trace = (replace(self.batch, choices=(self.direct, replace(self.sub, fallback=False))),)
        self.rejected(replace(self.f, candidate=trace))

    def test_missing_trace(self):
        self.rejected(replace(self.f, original=(), candidate=()))

    def test_incomplete_trace(self):
        trace = (replace(self.batch, choices=(self.sub,)),)
        self.rejected(replace(self.f, original=trace, candidate=trace))

    def test_host_or_unpinned_selection(self):
        for fields in (dict(face=None, digest=None, file="host.ttf"), dict(digest="d"*64)):
            choice = replace(self.sub, selected=replace(self.sub.selected, **fields))
            trace = (replace(self.batch, choices=(self.direct, choice)),)
            self.rejected(replace(self.f, original=trace, candidate=trace))

    def test_unverified_provider(self):
        report = replace(self.f.comparison, renderer="ffmpeg version test / api / library / coretext")
        self.rejected(replace(self.f, comparison=report))

    def test_not_isolated(self):
        self.rejected(replace(self.f, isolated=False))

    def test_host_alone(self):
        e = replace(self.e, host=self.f.comparison, controlled=None, repeat=None)
        self.assertIs(self.assess(e).verdict, Verdict.BLOCKED)

    def test_pixel_mismatch(self):
        report = self.f.comparison
        sample = replace(report.samples[0], candidate_digest="e"*64)
        self.rejected(replace(self.f, comparison=replace(report, samples=(sample,)+report.samples[1:])))

    def test_alias_coverage(self):
        self.rejected(replace(self.f, comparison=replace(self.f.comparison, covered_aliases=())))

    def test_inventory_contradicts_absence(self):
        # A weight mismatch still means the family exists.
        other = asset("extra.ttf", "Absent", weight=700)
        pin = replace(self.f.provenance[0], uid="500", attachment_id="5", path=other.path,
                      recovered_digest=other.digest)
        self.e = replace(self.e, assets=self.e.assets+(other,))
        self.rejected(replace(self.f, provenance=self.f.provenance+(pin,)))

    def test_context_disagrees(self):
        for change in (dict(unavailable=()), dict(same_selection=False), dict(fallback=False)):
            context = replace(self.f.comparison.fonts, **change)
            self.rejected(replace(self.f, comparison=replace(self.f.comparison, fonts=context)))

    def test_request_not_authored(self):
        choice = replace(self.sub, selected=replace(self.sub.selected, weight=700))
        trace = (replace(self.batch, choices=(self.direct, choice)),)
        self.rejected(replace(self.f, original=trace, candidate=trace))

    def test_wrong_episode(self):
        e = replace(self.e, scope=replace(self.e.scope, episode="other"))
        self.assertIs(self.assess(e).verdict, Verdict.STALE_EVIDENCE)

    def test_wrong_container(self):
        a, b = self.f.provenance
        self.rejected(replace(self.f, provenance=(a, replace(b, container="e"*64))))

    def test_changed_bytes(self):
        a, b = self.e.assets
        e = replace(self.e, assets=(a, replace(b, digest="d"*64)))
        self.assertIs(self.assess(e).verdict, Verdict.BLOCKED)

    def test_metadata_receipt(self):
        a, b = self.e.assets
        e = replace(self.e, assets=(a, replace(b, length=b.length+1)))
        self.assertIs(self.assess(e, capture_receipt(self.e)).verdict, Verdict.STALE_EVIDENCE)

    def test_v2_stale(self):
        self.assertIs(self.assess(replace(self.e, schema="publication-v2")).verdict, Verdict.STALE_EVIDENCE)

    def test_no_independent_repeat(self):
        for repeat in (None, replace(self.e.repeat, second_id="first")):
            self.assertIs(self.assess(replace(self.e, repeat=repeat)).verdict, Verdict.REVIEW)

    def test_repeat_changed(self):
        other = replace(self.sub, selected=replace(self.sub.selected, digest="d"*64))
        trace = (replace(self.batch, choices=(self.direct, other)),)
        second = replace(self.f, original=trace, candidate=trace)
        e = replace(self.e, repeat=replace(self.e.repeat, observation=second))
        result = self.assess(e)
        self.assertIs(result.verdict, Verdict.REVIEW)
        self.assertFalse(result.fallbacks[0].deterministic)
        self.assertIs(self.assess(e, capture_receipt(self.e)).verdict, Verdict.STALE_EVIDENCE)

    def test_read_only(self):
        expected = self.assess()
        with ExitStack() as stack:
            for name in ("builtins.open", "io.open", "os.open", "os.mkdir", "subprocess.Popen",
                         "kurina.engine.runtime.process_plan", "kurina.engine.runtime.validate_output",
                         "kurina.engine.runtime.build_mkvmerge_command"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertEqual(self.assess(), expected)
