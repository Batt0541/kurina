"""Portable trace checks plus opt-in-capable real FFmpeg mutation controls."""
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import renderer_input

from kurina.source_fusion import controlled_render as cr
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.font_authority import Kind, Provenance
from . import acceptance_controlled_render as acceptance
from .test_font_authority import sfnt
from .test_render_validation import FONT, prepare, script, style


def record(file, doc):
    return Provenance(file.name, Kind.ORIGINAL, documents=(doc.digest,), verified=True,
                      container="a"*64, track="1", uid="100", attachment_id="1",
                      recovered_digest=sha256(file.read_bytes()).hexdigest())


class TraceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "sample.ttf"
        self.file.write_bytes(sfnt())
        self.files = {str(self.file): cr.inventory(self.root)[0]}
        self.doc, self.plan = prepare(script())
        self.pins = (record(self.file, self.doc),)
        self.point = cr.rgb.Point(500, ("timeline",))
        self.line = f"fontselect: (Demo, 400, 0) -> {self.file}, 0, DemoPS"
        self.trace = self.parse(self.line)
        sample = cr.rgb.RenderSample(self.point, "a", "a", cr.rgb.metrics(bytes(3), bytes(3), 1, 1), True)
        self.rgb = cr.rgb.RenderValidation("a", "b", cr.rgb.State.UNVERIFIED, "test", (1, 1),
                                           cr.rgb.FontContext(cr.rgb.FontStatus.PARTIAL),
                                           (self.point,), (sample,), (), (self.plan.aliases[0].alias,))

    def parse(self, log):
        return (cr._trace((self.point,), ("fontconfig",), log, self.files),)

    def decide(self, rgb=None, left=None, right=None, associated=True):
        return cr._decide(rgb or self.rgb, left or self.trace, right or self.trace,
                          self.plan.aliases, associated)[0]

    def render(self, pins=None):
        raw = self.doc.reconstruct()
        return cr.compare(raw, raw, self.plan, self.root, pins or self.pins)

    def coretext(self):
        with patch.object(cr, "_private_fonts", return_value=nullcontext(({}, {}, True))), \
                patch.object(renderer_input, "renderer", return_value="ffmpeg"), \
                patch.object(renderer_input, "version", return_value="test"), \
                patch.object(cr.rgb, "_inventory", return_value={}), \
                patch.object(renderer_input, "render", return_value=(b"", "Using font provider coretext")):
            result = self.render()
        self.assertEqual(result.verdict, cr.Verdict.BLOCKED)
        self.assertEqual(result.reason, "Unverified font provider")
        return result

    def check_acceptance(self, result, host, provider="coretext"):
        active, _ = acceptance.ControlledAcceptance().check_document(
            result, {provider}, self.plan, host)
        acceptance.require_controlled({active})

    def test_coretext_render_only_skip(self):
        host = replace(self.rgb, renderer="test / coretext", points=self.rgb.points*96,
                       samples=self.rgb.samples*96)
        with self.assertRaisesRegex(unittest.SkipTest, "CoreText"):
            self.check_acceptance(self.coretext(), lambda: host)

    def test_process_failure_cannot_skip(self):
        result = replace(self.coretext(), reason="FFmpeg process failure")
        with self.assertRaises(AssertionError):
            self.check_acceptance(result, lambda: self.rgb)

    def test_coretext_pixel_failure_cannot_skip(self):
        changed = replace(self.rgb.samples[0], delta=cr.rgb.metrics(bytes(3), b"rgb", 1, 1))
        host = replace(self.rgb, renderer="test / coretext", points=self.rgb.points*96,
                       samples=(changed,)*96)
        with self.assertRaises(AssertionError):
            self.check_acceptance(self.coretext(), lambda: host)

    def test_fontconfig_trace_failure_cannot_skip(self):
        result = replace(self.coretext(), isolated=True, original=self.trace,
                         verdict=cr.Verdict.CONTROLLED_MISMATCH)
        with self.assertRaises(AssertionError):
            self.check_acceptance(result, lambda: self.rgb, "fontconfig")

    def test_mixed_providers_cannot_skip(self):
        with self.assertRaises(AssertionError):
            acceptance.require_controlled(set(acceptance.Capability))

    def test_missing_font(self):
        self.file.unlink()
        self.assertEqual(self.render().verdict, cr.Verdict.BLOCKED)

    def test_changed_bytes(self):
        self.file.write_bytes(sfnt(weight=700))
        self.assertEqual(self.render().verdict, cr.Verdict.BLOCKED)

    def test_mixed_containers(self):
        self.assertEqual(self.render(self.pins + (replace(self.pins[0], container="b"*64),)).verdict,
                         cr.Verdict.BLOCKED)

    def test_outside_selection(self):
        with self.assertRaises(ValueError):
            self.parse(self.line.replace(str(self.file), "/outside/font.ttf"))

    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            cr._trace((self.point,), ("coretext",), self.line, self.files)

    def test_altered_face(self):
        with self.assertRaises(ValueError):
            self.parse(self.line.replace(", 0, DemoPS", ", 1, DemoPS"))

    def test_postscript_mismatch(self):
        with self.assertRaises(ValueError):
            self.parse(self.line.replace("DemoPS", "Different"))

    def test_divergent_fallback(self):
        other = self.parse(self.line.replace("(Demo,", "(Missing,"))
        self.assertEqual(self.decide(right=other), cr.Verdict.CONTROLLED_MISMATCH)

    def test_same_fallback(self):
        other = self.parse(self.line.replace("(Demo,", "(Missing,"))
        self.assertEqual(self.decide(left=other, right=other),
                         cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)

    def test_failed_glyph_lookup(self):
        other = self.parse(self.line + "\nfontselect: failed to find any fallback with glyph 0x1234 "
                           "for font: (Demo, 400, 0)")
        self.assertEqual(self.decide(right=other), cr.Verdict.CONTROLLED_MISMATCH)
        self.assertEqual(self.decide(left=other, right=other),
                         cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)

    def test_weight_divergence(self):
        self.assertEqual(self.decide(right=self.parse(self.line.replace("400", "700"))),
                         cr.Verdict.CONTROLLED_MISMATCH)

    def test_slant_divergence(self):
        self.assertEqual(self.decide(right=self.parse(self.line.replace("400, 0", "400, 100"))),
                         cr.Verdict.CONTROLLED_MISMATCH)

    def test_incomplete_aliases(self):
        self.assertEqual(self.decide(replace(self.rgb, covered_aliases=())), cr.Verdict.BLOCKED)

    def test_no_trace_for_visible_batch(self):
        missing = (replace(self.trace[0], choices=()),)
        self.assertEqual(self.decide(left=missing, right=missing), cr.Verdict.BLOCKED)

    def test_partial_timestamp_trace(self):
        missing = (replace(self.trace[0], timestamps=()),)
        self.assertEqual(self.decide(left=missing, right=missing), cr.Verdict.BLOCKED)

    def test_conflicting_checksum(self):
        pins = (replace(self.pins[0], historical_checksum="b"*64),)
        self.assertEqual(self.render(pins).verdict, cr.Verdict.BLOCKED)

    def test_embedded_fonts(self):
        raw = self.doc.reconstruct()
        r = cr.compare(raw, raw + b"\n[Fonts]\n", self.plan, self.root, self.pins)
        self.assertEqual(r.verdict, cr.Verdict.BLOCKED)
        self.assertIn("Embedded", r.reason)

    def test_related_revision(self):
        self.assertEqual(self.decide(associated=False), cr.Verdict.PROVENANCE_UNVERIFIED)

    def test_changed_pixel_same_trace(self):
        sample = replace(self.rgb.samples[0], delta=cr.rgb.metrics(bytes(3), bytes([1, 0, 0]), 1, 1))
        self.assertEqual(self.decide(replace(self.rgb, samples=(sample,))), cr.Verdict.CONTROLLED_MISMATCH)

    def test_named_weight(self):
        other = self.parse(self.line.replace("400", "700"))
        self.assertEqual(self.decide(left=other, right=other), cr.Verdict.CONTROLLED_EQUIVALENT)


class MutationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(x) for x in ("fc-list", "fc-match")):
            raise unittest.SkipTest("Requires FFmpeg and fontconfig")
        path = Path(subprocess.check_output(["fc-match", "-f", "%{file}", FONT]).decode())
        if path.name != "DejaVuSans.ttf" or not path.is_file():
            raise unittest.SkipTest("Requires the synthetic control font DejaVu Sans")
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        file = cls.root / path.name
        shutil.copyfile(path, file)
        cls.doc, cls.plan = prepare(script())
        cls.raw = cls.doc.reconstruct()
        cls.pins = (record(file, cls.doc),)
        cls.candidate = transform(cls.doc, cls.plan)
        result = cr.validate(cls.raw, cls.candidate, cls.plan, cls.root, cls.pins)
        if result.reason == "Unverified font provider" or result.reason.startswith("Renderer unavailable:"):
            raise unittest.SkipTest("Requires fontconfig-backed libass")
        if result.verdict != cr.Verdict.CONTROLLED_EQUIVALENT:
            raise AssertionError(result.reason)

    def test_controlled_uses_shared_input(self):
        with patch.object(renderer_input, "render", wraps=renderer_input.render) as render:
            result = cr.validate(self.raw, self.candidate, self.plan, self.root, self.pins)
        self.assertEqual(result.verdict, cr.Verdict.CONTROLLED_EQUIVALENT)
        self.assertEqual([c.args[1] for c in render.call_args_list], [self.raw, self.candidate.candidate])

    def change(self, index, value):
        old = style(self.plan.aliases[0].alias, FONT)
        fields = old.rstrip().split(",")
        fields[index] = value
        modified = self.candidate.candidate.replace(old.encode(), (",".join(fields)+"\n").encode())
        self.assertNotEqual(modified, self.candidate.candidate)
        result = cr.compare(self.raw, modified, self.plan, self.root, self.pins)
        self.assertEqual(result.verdict, cr.Verdict.CONTROLLED_MISMATCH, result.reason)
        if index in (1, 7, 8):
            self.assertFalse(result.equal_traces)
        else:
            self.assertTrue(result.comparison.mismatches)

    def test_family(self):
        self.change(1, "Unattached")

    def test_bold(self):
        self.change(7, "-1")

    def test_italic(self):
        self.change(8, "-1")

    def test_font_size(self):
        self.change(2, "36")

    def test_colour(self):
        self.change(3, "&H000000FF")

    def test_alignment(self):
        self.change(18, "8")

    def test_margin(self):
        self.change(21, "50")
