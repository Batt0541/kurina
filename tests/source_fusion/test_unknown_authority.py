"""R3 publication controls with synthetic F1 UNKNOWN and a trusted listing."""
from contextlib import ExitStack
from dataclasses import replace
import unittest
from unittest.mock import patch

from kurina.source_fusion import controlled_render as cr, render_validation as rgb
from kurina.source_fusion.font_authority import State
from kurina.source_fusion.publication import (
    InventoryProof, Verdict, capture_receipt, evaluate_publication_readiness,
)
from .test_fallback import example, repeated


class UnknownAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.raw, e = example(unknown=True)
        pins = tuple(replace(p, filename=p.path) for p in e.controlled.provenance)
        self.f = replace(e.controlled, provenance=pins)
        entries = tuple((p.attachment_id, p.uid, p.filename, a.length, a.digest)
                        for p, a in zip(pins, e.assets, strict=True))
        self.proof = InventoryProof(e.scope, "c"*64, "d"*64, entries)
        self.e = repeated(replace(e, controlled=self.f, inventory=self.proof))
        self.batch, = self.f.original
        self.choice, = self.batch.choices

    def assess(self, e=None, receipt=None):
        e = e or self.e
        return evaluate_publication_readiness(self.raw, e.transformation.candidate, e.scope,
                                              e, receipt or capture_receipt(e))

    def reject(self, e, expected=None):
        result = self.assess(e)
        if expected:
            self.assertIs(result.verdict, expected)
        self.assertIsNot(result.verdict, Verdict.READY)
        self.assertNotIn("unknown_authority_confirmed_absence", {c.code for c in result.checks})

    def changed(self, **fields):
        return repeated(replace(self.e, controlled=replace(self.f, **fields)))

    def test_confirmed_absence(self):
        result = self.assess()
        self.assertIs(result.verdict, Verdict.READY, result.checks)
        self.assertIs(result.authority, State.UNKNOWN)
        self.assertIs(self.e.host.state, rgb.State.UNVERIFIED)
        self.assertIn("unknown_authority_confirmed_absence", {c.code for c in result.checks})
        self.assertTrue(result.fallbacks[0].equivalent)
        self.assertEqual(result.receipt.schema, "publication-v4")

    def test_missing_inventory(self):
        self.reject(replace(self.e, inventory=None), Verdict.REVIEW)

    def test_incomplete_or_unverified_inventory(self):
        p = self.proof
        for fields in (dict(entries=p.entries[1:]), dict(entries=p.entries*2),
                       dict(identification_digest=""), dict(checksums_digest="unverified")):
            with self.subTest(fields=fields):
                self.reject(replace(self.e, inventory=replace(p, **fields)), Verdict.REVIEW)

    def test_renderer_subset_cannot_prove_completeness(self):
        subset = self.changed(provenance=self.f.provenance[1:])
        self.reject(replace(subset, assets=self.e.assets[1:]), Verdict.REVIEW)

    def test_wrong_listing_scope(self):
        for fields in (dict(episode="other"), dict(container="f"*64), dict(track="2")):
            with self.subTest(fields=fields):
                proof = replace(self.proof, scope=replace(self.e.scope, **fields))
                self.reject(replace(self.e, inventory=proof), Verdict.REVIEW)

    def test_unverified_track(self):
        scope = replace(self.e.scope, track=None, extraction=None)
        pins = tuple(replace(p, track="", extraction="", documents=()) for p in self.f.provenance)
        e = self.changed(associated=False, provenance=pins, verdict=cr.Verdict.PROVENANCE_UNVERIFIED)
        self.reject(replace(e, scope=scope, inventory=replace(self.proof, scope=scope)), Verdict.REVIEW)

    def test_conflicting_or_uncertain_names(self):
        a, b = self.e.assets
        for fields in (dict(families=("Absent",), weight=700), dict(full_names=("Ab-sent",)),
                       dict(postscript=("ABSENT",), italic=None), dict(families=()),
                       dict(full_names=()), dict(postscript=())):
            with self.subTest(fields=fields):
                face = replace(a.faces[0], **fields)
                self.reject(replace(self.e, assets=(replace(a, faces=(face,)), b)), Verdict.REVIEW)

    def test_candidate_request_or_face_differs(self):
        for fields in (dict(family="Other"), dict(weight=700), dict(slant=100),
                       dict(digest="f"*64), dict(index=1)):
            with self.subTest(fields=fields):
                choice = replace(self.choice, selected=replace(self.choice.selected, **fields))
                self.reject(self.changed(candidate=(replace(self.batch, choices=(choice,)),)))

    def test_repeat_must_agree(self):
        self.reject(replace(self.e, repeat=None), Verdict.REVIEW)
        other = replace(self.f, isolated=False)
        self.reject(replace(self.e, repeat=replace(self.e.repeat, observation=other)), Verdict.REVIEW)

    def test_unverified_provider(self):
        report = replace(self.f.comparison, renderer="ffmpeg version test / api / library / coretext")
        self.reject(self.changed(comparison=report))
        self.reject(self.changed(isolated=False))

    def test_host_face(self):
        selected = replace(self.choice.selected, file="host.ttf", digest=None)
        trace = (replace(self.batch, choices=(replace(self.choice, selected=selected),)),)
        self.reject(self.changed(original=trace, candidate=trace))

    def test_incomplete_or_divergent_trace(self):
        self.reject(self.changed(original=(), candidate=()))
        self.reject(self.changed(candidate=()))

    def test_pixels_and_aliases(self):
        r = self.f.comparison
        sample = replace(r.samples[0], candidate_digest="e"*64)
        self.reject(self.changed(comparison=replace(r, samples=(sample,)+r.samples[1:])))
        self.reject(self.changed(comparison=replace(r, covered_aliases=())))

    def test_glyph_diagnostics(self):
        for message in ("missing glyph", "glyph fallback"):
            trace = (replace(self.batch, diagnostics=((1, message),)),)
            self.reject(self.changed(original=trace, candidate=trace), Verdict.REVIEW)

    def test_stale_inventory_and_policy(self):
        old = capture_receipt(self.e)
        e = replace(self.e, inventory=replace(self.proof, checksums_digest="e"*64))
        self.assertIs(self.assess(e, old).verdict, Verdict.STALE_EVIDENCE)
        self.reject(replace(self.e, schema="publication-v3"), Verdict.STALE_EVIDENCE)

    def test_read_only(self):
        with ExitStack() as stack:
            for name in ("builtins.open", "io.open", "os.open", "os.mkdir", "subprocess.Popen",
                         "kurina.engine.runtime.process_plan", "kurina.engine.runtime.validate_output",
                         "kurina.engine.runtime.build_mkvmerge_command"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertIs(self.assess().verdict, Verdict.READY)
