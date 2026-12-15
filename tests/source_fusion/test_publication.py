"""Synthetic gate inputs. No font installation, subprocess or real media needed."""
from contextlib import ExitStack
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
import unittest
from unittest.mock import patch

from kurina.source_fusion import controlled_render as cr, font_assets, render_validation as rgb
from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.font_authority import Kind, Provenance, requests
from kurina.source_fusion.font_selection import Selection
from kurina.source_fusion.publication import (
    Evidence, Scope, Verdict, capture_receipt, evaluate_publication_readiness,
)
from kurina.source_fusion.semantics import analyse
from .test_font_authority import sfnt
from .test_render_validation import FONT, cue, script


def fixture(text):
    doc = parse_document(text.encode())
    analysis, = analyse(parse_ass(text, source="one", language="en")).tracks
    plan = plan_document(doc, analysis)
    t = transform(doc, plan)
    scope = Scope("episode", "a"*64, "1", "b"*64, doc.digest)
    points = rgb.select_points(analysis.track, plan)
    samples = tuple(rgb.RenderSample(p, "c"*64, "c"*64, rgb.Metrics(0, 0, 0, 0, None), True)
                    for p in points)
    host = rgb.RenderValidation(doc.digest, t.candidate_digest, rgb.State.UNVERIFIED,
                                "ffmpeg version test / api / library / fontconfig", (320, 240),
                                rgb.FontContext(rgb.FontStatus.PARTIAL), points, samples, (),
                                tuple(a.alias for a in plan.aliases))
    asset = font_assets._read("font.ttf", sfnt(family=FONT))
    pin = Provenance(asset.path, Kind.ORIGINAL, (doc.digest,), True, container=scope.container,
                     track="1", uid="100", attachment_id="1", extraction=scope.extraction,
                     recovered_digest=asset.digest)
    selection = Selection(FONT, 400, 0, asset.digest+".ttf", asset.digest, 0, "DemoPS", asset.faces[0])
    trace = (cr.Batch(tuple(p.ms for p in points), (cr.Choice(selection, False),), ()),)
    variants = tuple(dict.fromkeys((r.authored, r.weight, r.italic) for r in requests(doc)))
    result = cr.ControlledRender(doc.digest, t.candidate_digest, (pin,), True, True, variants,
                                 trace, trace, host, cr.Verdict.CONTROLLED_EQUIVALENT, "exact")
    return Evidence(scope, analysis, (), plan, t, host, (asset,), result)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.source = script().encode()
        self.e = fixture(self.source.decode())
        self.t = self.e.transformation
        self.f = self.e.controlled
        self.h = self.e.host
        self.pin, = self.f.provenance
        self.receipt = capture_receipt(self.e)

    def evaluate(self, e=None, receipt=None):
        value = e or self.e
        return evaluate_publication_readiness(self.source, value.transformation.candidate,
                                              self.e.scope, value, receipt or self.receipt)

    def reject(self, **changes):
        # Even if an upstream validator mistakenly pins bad data, enforce invariants.
        e = replace(self.e, **changes)
        result = self.evaluate(e, capture_receipt(e))
        self.assertIn(result.verdict, (Verdict.BLOCKED, Verdict.STALE_EVIDENCE, Verdict.UNSUPPORTED))

    def test_exact_ready_deterministic_immutable(self):
        before = capture_receipt(self.e)
        result = self.evaluate()
        self.assertEqual(result.verdict, Verdict.READY, result.checks)
        self.assertEqual(result, self.evaluate())
        self.assertEqual(before, capture_receipt(self.e))
        with self.assertRaises(FrozenInstanceError):
            result.verdict = Verdict.BLOCKED

    def test_no_io_remux_or_logging(self):
        with ExitStack() as stack:
            for name in ("builtins.open", "io.open", "os.open", "os.mkdir", "os.replace",
                         "os.rename", "os.remove", "os.system", "subprocess.Popen", "logging.Logger._log",
                         "kurina.engine.runtime.build_mkvmerge_command",
                         "kurina.engine.runtime.process_plan", "kurina.engine.runtime.validate_output"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertEqual(self.evaluate().verdict, Verdict.READY)

    def test_source_modified(self):
        self.source += b"\n"
        self.assertEqual(self.evaluate().verdict, Verdict.STALE_EVIDENCE)

    def test_source_digest(self):
        self.reject(transformation=replace(self.t, source_digest="0"*64))

    def test_candidate_digest(self):
        self.reject(transformation=replace(self.t, candidate_digest="0"*64))

    def test_candidate_modified_after_validation(self):
        result = evaluate_publication_readiness(self.source, self.t.candidate+b"\n", self.e.scope,
                                                self.e, self.receipt)
        self.assertEqual(result.verdict, Verdict.STALE_EVIDENCE)

    def test_foreign_analysis(self):
        self.reject(analysis=fixture(script(cue(text="Different."))).analysis)

    def test_semantic_drift(self):
        self.reject(analysis=replace(self.e.analysis, moments=()))

    def test_foreign_plan(self):
        self.reject(plan=fixture(script(cue(text="Different."))).plan)

    def test_transform_version(self):
        self.reject(transformation=replace(self.t, transform_version="future"))

    def test_changed_rules(self):
        self.reject(schema="future")

    def test_missing_evidence(self):
        for key in ("analysis", "plan", "host", "controlled"):
            with self.subTest(key=key):
                self.assertEqual(self.evaluate(replace(self.e, **{key: None})).verdict, Verdict.BLOCKED)

    def test_missing_receipt(self):
        self.assertEqual(evaluate_publication_readiness(
            self.source, self.t.candidate, self.e.scope, self.e, None).verdict, Verdict.BLOCKED)

    def test_replaced_toolchain_receipt(self):
        host = replace(self.h, renderer=self.h.renderer.replace("test", "new"))
        self.assertEqual(self.evaluate(replace(self.e, host=host)).verdict, Verdict.STALE_EVIDENCE)

    def test_unknown_state(self):
        self.reject(host=replace(self.h, state="future"))

    def test_replay_rejects_noncanonical_edits(self):
        rows = (cue()+cue(text="Second.")+cue("Odd", "??")+cue(text=r"{\p1\clip()}m 0 0 l 1 1")
                +cue(text="Comment.").replace("Dialogue:", "Comment:"))
        text = script(rows, ("Default", "Odd"))
        self.source = text.encode()
        self.e = fixture(text)
        t = self.e.transformation
        data = t.candidate
        alias = self.e.plan.aliases[0].alias.encode()
        clone = next(line for line in data.splitlines(True) if line.startswith(b"Style: "+alias))
        first, second = [line for line in data.splitlines(True) if line.startswith(b"Dialogue:")][:2]
        self.assertEqual([e.state.name for e in self.e.plan.events[-3:]],
                         ["REVIEW_REQUIRED", "BLOCKED", "UNCHANGED"])
        changes = {
            "text": data.replace(b"Hello", b"Hallo"),
            "timestamp": data.replace(b"01.00", b"02.00"),
            "order": data.replace(first+second, second+first),
            "comment": data.replace(b"Comment.", b"Note."),
            "review": data.replace(b"??", b"!!"),
            "blocked": data.replace(b"l 1 1", b"l 2 2"),
            "missing alias": data.replace(clone, b""),
            "collision": data.replace(clone, clone+clone),
            "capture": data.replace(b"Style: Default,", b"Style: "+alias+b","),
            "missing style": data.replace(b",Odd,", b",Lost,"),
            "malformed": b"\xff"+data,
            "encoding": data.decode().encode("utf-16"),
            "newline": data.replace(b"\n", b"\r\n"),
            "bom": b"\xef\xbb\xbf"+data,
            "trailing": data.rstrip(),
            "visual": data.replace(b",24,", b",25,"),
            "alias rename": data.replace(alias, b"Other"),
        }
        for field, raw in changes.items():
            with self.subTest(field=field):
                self.assertNotEqual(data, raw)
                self.reject(transformation=replace(t, candidate=raw, candidate_digest=sha256(raw).hexdigest()))

    def test_stale_host(self):
        self.reject(host=replace(self.h, source_digest="d"*64))

    def test_host_pixel_mismatch(self):
        first = replace(self.h.samples[0], candidate_digest="e"*64)
        self.reject(host=replace(self.h, samples=(first,)+self.h.samples[1:]))

    def test_sample_loss(self):
        self.reject(host=replace(self.h, samples=self.h.samples[:-1]))

    def test_alias_coverage(self):
        self.reject(host=replace(self.h, covered_aliases=()))

    def test_stale_controlled(self):
        self.reject(controlled=replace(self.f, candidate_digest="e"*64))

    def test_controlled_pixels(self):
        self.reject(controlled=replace(self.f, comparison=replace(self.h, state=rgb.State.MISMATCH)))

    def test_trace_mismatch(self):
        self.reject(controlled=replace(self.f, candidate=()))

    def test_uncontrolled_selection(self):
        self.reject(controlled=replace(self.f, isolated=False))

    def test_foreign_face(self):
        batch, = self.f.original
        choice, = batch.choices
        trace = (replace(batch, choices=(replace(choice, selected=replace(choice.selected, digest=None)),)),)
        self.reject(controlled=replace(self.f, original=trace, candidate=trace))

    def test_wrong_episode(self):
        self.reject(scope=replace(self.e.scope, episode="other"))

    def test_wrong_container_or_track(self):
        for change in (dict(container="e"*64), dict(track="2"), dict(extraction="e"*64),
                       dict(recovered_digest="f"*64), dict(documents=())):
            self.reject(controlled=replace(self.f, provenance=(replace(self.pin, **change),)))

    def test_unassociated_revision_cannot_gain_authority(self):
        self.e = replace(self.e, scope=replace(self.e.scope, track=None, extraction=None))
        self.reject(controlled=self.f)
        pin = replace(self.pin, track="", extraction="", documents=())
        f = replace(self.f, provenance=(pin,), associated=False, verdict=cr.Verdict.PROVENANCE_UNVERIFIED)
        e = replace(self.e, controlled=f)
        self.assertEqual(self.evaluate(e, capture_receipt(e)).verdict, Verdict.REVIEW)

    def test_fallback_review(self):
        batch, = self.f.original
        trace = (replace(batch, diagnostics=((0, "fallback"),)),)
        f = replace(self.f, original=trace, candidate=trace)
        self.reject(controlled=f)
        e = replace(self.e, controlled=replace(f, verdict=cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK))
        self.assertEqual(self.evaluate(e, capture_receipt(e)).verdict, Verdict.REVIEW)

    def test_coretext_cannot_supply_controlled_evidence(self):
        report = replace(self.h, renderer=self.h.renderer.replace("fontconfig", "coretext"))
        e = replace(self.e, controlled=replace(self.f, comparison=report))
        self.assertEqual(self.evaluate(e, capture_receipt(e)).verdict, Verdict.UNSUPPORTED)

    def test_coretext_host_with_valid_prior_controlled_evidence(self):
        e = replace(self.e, host=replace(self.h, renderer=self.h.renderer.replace("fontconfig", "coretext")))
        self.assertEqual(self.evaluate(e, capture_receipt(e)).verdict, Verdict.READY)

    def test_duplicate_attachment_identity_requires_review(self):
        second = replace(self.e.assets[0], path="copy.ttf")
        copy = replace(self.pin, path=second.path, attachment_id="2", uid="200")
        e = replace(self.e, assets=self.e.assets+(second,),
                    controlled=replace(self.f, provenance=(self.pin, copy)))
        result = self.evaluate(e, capture_receipt(e))
        self.assertEqual(result.verdict, Verdict.REVIEW)
        self.assertEqual(result.checks[-1].code, "ambiguous_authority")

    def test_unrecorded_provider_capability(self):
        e = replace(self.e, controlled=None, host=replace(
            self.h, renderer=self.h.renderer.replace("fontconfig", "coretext")))
        self.assertEqual(self.evaluate(e, capture_receipt(e)).verdict, Verdict.UNSUPPORTED)

    def test_coretext_block(self):
        f = replace(self.f, verdict=cr.Verdict.BLOCKED, reason="Unverified font provider",
                    comparison=None, isolated=False, original=(), candidate=())
        e = replace(self.e, controlled=f)
        self.assertEqual(self.evaluate(e, capture_receipt(e)).verdict, Verdict.UNSUPPORTED)

    def test_obsolete_sampling(self):
        self.reject(host=replace(self.h, version="old"))

    def test_unknown_controlled_state(self):
        self.reject(controlled=replace(self.f, verdict="unknown"))

    def test_unrecorded_substitution(self):
        batch, = self.f.original
        choice, = batch.choices
        trace = (replace(batch, choices=(replace(choice, selected=replace(
            choice.selected, family="Different")),)),)
        self.reject(controlled=replace(self.f, original=trace, candidate=trace))

    def test_incomplete_controlled_timestamp(self):
        batch, = self.f.original
        trace = (replace(batch, timestamps=batch.timestamps[1:]),)
        self.reject(controlled=replace(self.f, original=trace, candidate=trace))

    def test_source_with_missing_reference(self):
        self.source = script(cue()+cue("Lost")).encode()
        self.e = fixture(self.source.decode())
        result = self.evaluate(self.e, capture_receipt(self.e))
        self.assertEqual(result.verdict, Verdict.BLOCKED)
        self.assertEqual(result.checks[-1].code, "structure")

    def test_receipt_binds_peer_set_even_when_classification_unchanged(self):
        peer = replace(self.e.analysis.track, source="other")
        e = replace(self.e, peers=(peer,))
        self.assertEqual(self.evaluate(e).verdict, Verdict.STALE_EVIDENCE)

    def test_candidate_with_embedded_fonts(self):
        self.source = script().encode() + b"[Fonts]\nfontname: extra\n"
        e = fixture(self.source.decode())
        self.e = e
        self.assertEqual(self.evaluate(e, capture_receipt(e)).verdict, Verdict.BLOCKED)

    def test_unverified_face_index(self):
        batch, = self.f.original
        choice, = batch.choices
        trace = (replace(batch, choices=(replace(choice, selected=replace(choice.selected, index=1)),)),)
        self.reject(controlled=replace(self.f, original=trace, candidate=trace))

    def test_mismatched_host_timestamp(self):
        first = replace(self.h.samples[0], point=rgb.Point(12345, ("wrong",)))
        self.reject(host=replace(self.h, samples=(first,)+self.h.samples[1:]))

    def test_receipt_rejects_replaced_pixel_hashes_even_with_exact_metrics(self):
        first = replace(self.h.samples[0], source_digest="d"*64, candidate_digest="d"*64)
        host = replace(self.h, samples=(first,)+self.h.samples[1:])
        self.assertEqual(self.evaluate(replace(self.e, host=host)).verdict, Verdict.STALE_EVIDENCE)
