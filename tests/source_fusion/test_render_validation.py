"""Public rendering controls. Integration requires a known fontconfig face."""
from hashlib import sha256
from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import patch

from kurina.source_fusion import renderer_input
from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.render_validation import (
    FontStatus, State, compare, metrics, select_points, validate,
)
from .test_canonical_plan import cue, style
from .test_canonical_transform import prepare, source


HEADER = "[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 240\n"
FONT = "DejaVu Sans"


def script(rows=cue(), names=("Default",)):
    return HEADER + source(rows, "".join(style(n, FONT) for n in names))


def points(text, budget=96):
    return select_points(parse_ass(text, source="test", language="en"), budget=budget)


class RenderLogicTests(unittest.TestCase):
    def test_exact(self):
        delta = metrics(bytes(6), bytes(6), 2, 1)
        self.assertTrue(delta.exact)
        self.assertIsNone(delta.bounds)

    def test_metrics(self):
        delta = metrics(bytes(12), bytes([0]*3+[1, 2, 3, 0, 0, 6, 0, 0, 0]), 2, 2)
        self.assertEqual((delta.pixels, delta.percent, delta.maximum, delta.mean), (2, 50, 6, 1))
        self.assertEqual(delta.bounds, (0, 0, 2, 2))

    def test_single_channel_one_level_is_mismatch(self):
        delta = metrics(bytes(12), bytes(11)+b"\1", 2, 2)
        self.assertFalse(delta.exact)
        self.assertEqual(delta.bounds, (1, 1, 2, 2))

    def test_bad_frame(self):
        with self.assertRaises(ValueError):
            metrics(b"", b"", 1, 1)

    def test_zero_duration(self):
        self.assertEqual([p.ms for p in points(script(cue().replace("00.00", "01.00")))],
                         [999, 1000, 1001])

    def test_sample_determinism(self):
        text = script(cue(text=r"{\move(10,20,50,90)}X"))
        self.assertEqual(points(text), points(text))
        self.assertEqual([p.ms for p in points(text)], [1, 250, 500, 750, 999])

    def test_bound(self):
        self.assertLessEqual(len(points(script(cue()*10), 3)), 3)

    def test_overlap(self):
        self.assertTrue(any("overlap" in p.reasons for p in points(script(cue()*2))))

    def test_no_renderer(self):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(compare(script().encode(), script().encode()).state, State.BLOCKED)

    def test_resolution(self):
        raw = script().encode()
        self.assertEqual(compare(raw, raw.replace(b"320", b"640")).state, State.BLOCKED)

    def test_bad_document(self):
        self.assertEqual(compare(b"bad", b"bad").state, State.BLOCKED)


class RendererTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("fc-list"):
            raise unittest.SkipTest("FFmpeg and fontconfig required")
        try:
            renderer_input.renderer(os.environ)
        except ValueError as exc:
            if str(exc).startswith("Renderer unavailable:"):
                raise unittest.SkipTest(str(exc)) from exc
            raise
        families = subprocess.check_output(["fc-list", ":","family"]).decode()
        if FONT not in families.splitlines():
            raise unittest.SkipTest("Requires FFmpeg subtitles filter and DejaVu Sans")
        probe = compare(script().encode(), script().encode())
        if probe.fonts.status != FontStatus.COMPLETE and probe.state != State.BLOCKED:
            raise unittest.SkipTest("Renderer cannot verify the synthetic font context")

    def equivalent(self, rows=cue(), names=("Default",)):
        text = script(rows, names)
        doc, plan = prepare(text)
        result = validate(text.encode(), transform(doc, plan), plan)
        self.assertEqual(result.state, State.EQUIVALENT, result.reasons)
        self.assertTrue(all(s.delta.exact for s in result.samples))
        self.assertTrue(any(s.visible for s in result.samples))
        return result

    def change(self, index, value):
        raw = script()
        old = style(font=FONT)
        fields = old.rstrip().split(",")
        fields[index] = value
        modified = raw.replace(old, ",".join(fields)+"\n")
        result = compare(raw.encode(), modified.encode())
        self.assertEqual(result.state, State.MISMATCH, result.reasons)
        self.assertTrue(result.mismatches)

    def test_identical(self):
        data = script().encode()
        self.assertEqual(compare(data, data).state, State.EQUIVALENT)

    def test_alias(self):
        self.assertEqual(len(self.equivalent().covered_aliases), 1)

    def test_size(self):
        self.change(2, "36")

    def test_colour(self):
        self.change(3, "&H000000FF")

    def test_alignment(self):
        self.change(18, "8")

    def test_margin(self):
        self.change(21, "50")

    def test_bare_reset(self):
        self.equivalent(cue(text=r"{\fs40}A{\r}normal"))

    def test_named_reset(self):
        self.equivalent(cue(text=r"{\fs40}A{\rOther}normal"), ("Default", "Other"))

    def test_primary_special(self):
        result = self.equivalent(cue()+cue(text="Bankai!"))
        self.assertEqual(len(result.covered_aliases), 2)

    def test_secondary_extra(self):
        result = self.equivalent(cue("Secondary")+cue("Secondary", "Note: example"), ("Secondary",))
        self.assertEqual(len(result.covered_aliases), 2)

    def test_position(self):
        self.equivalent(cue(text=r"{\pos(120,90)}Text."))

    def test_motion(self):
        result = self.equivalent(cue(text=r"{\move(40,70,200,170)}Text."))
        self.assertGreater(len({s.source_digest for s in result.samples}), 1)

    def test_fad(self):
        self.equivalent(cue(text=r"{\fad(500,500)}Text."))

    def test_fade(self):
        self.equivalent(cue(text=r"{\fade(255,0,255,0,400,600,1000)}Text."))

    def test_transform(self):
        self.equivalent(cue(text=r"{\t(0,1000,\fs40)}Text."))

    def test_alpha(self):
        self.equivalent(cue(text=r"{\alpha&H80&}Text."))

    def test_colour_override(self):
        self.equivalent(cue(text=r"{\1c&HFF00FF&}Text."))

    def test_karaoke(self):
        result = self.equivalent(cue("OP Romaji", r"{\kf50}la{\kf50}la"), ("OP Romaji",))
        self.assertGreater(len({s.source_digest for s in result.samples}), 1)

    def test_translation(self):
        self.equivalent(cue("ED Translation", r"{\k100}A line"), ("ED Translation",))

    def test_drawing(self):
        self.equivalent(cue()+cue("Sign", r"{\pos(120,80)\p1}m 0 0 l 50 0 50 50 0 50"), ("Default","Sign"))

    def test_clip(self):
        self.equivalent(cue(text=r"{\clip(0,0,160,240)}Hello."))

    def test_layered(self):
        self.equivalent(cue("Sign", r"{\blur3\pos(50,90)}ABC")+
                        cue("Sign", r"{\bord0\pos(50,90)}ABC").replace("Dialogue: 0", "Dialogue: 1"),
                        ("Sign",))

    def test_missing_font(self):
        raw = script().replace(FONT, "Kurina Missing Font 123").encode()
        self.assertEqual(compare(raw, raw).state, State.UNVERIFIED)

    def test_repeated(self):
        self.assertEqual(self.equivalent(), self.equivalent())

    def test_immutable_temporary_input(self):
        data = script().encode()
        doc, plan = prepare(script())
        result = transform(doc, plan)
        with TemporaryDirectory() as folder:
            with patch.dict("os.environ", {"FFREPORT": f"file={folder}/trace.log", "TMPDIR": folder}):
                with patch.object(renderer_input, "render", wraps=renderer_input.render) as render:
                    self.assertEqual(validate(data, result, plan).state, State.EQUIVALENT)
                self.assertEqual([c.args[1] for c in render.call_args_list], [data, result.candidate])
            self.assertEqual(list(Path(folder).iterdir()), [])
        self.assertEqual(sha256(data).hexdigest(), result.source_digest)
        self.assertEqual(sha256(result.candidate).hexdigest(), result.candidate_digest)

    def test_kanji(self):
        font = "Noto Sans CJK JP"
        if font not in subprocess.check_output(["fc-list", ":", "family"]).decode().splitlines():
            self.skipTest("Japanese-script control requires Noto Sans CJK JP")
        text = script(cue("OP Kanji", r"{\kf50}星{\kf50}空"), ("OP Kanji",)).replace(FONT, font)
        doc, plan = prepare(text)
        result = validate(text.encode(), transform(doc, plan), plan)
        self.assertEqual(result.state, State.EQUIVALENT, result.fonts)
        self.assertTrue(result.covered_aliases[0].startswith("KRN.OP.Kanji."))
        self.assertGreater(len({s.source_digest for s in result.samples}), 1)

    def test_overlap_rendering(self):
        result = self.equivalent(cue()+cue("Secondary", r"{\an8}Second line."), ("Default", "Secondary"))
        self.assertTrue(any("overlap" in p.reasons for p in result.points))

    def test_blank_frames_unverified(self):
        raw = script(cue().replace("00.00", "01.00")).encode()
        self.assertEqual(compare(raw, raw).state, State.UNVERIFIED)
