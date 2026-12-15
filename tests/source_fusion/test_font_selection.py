"""Portable log/metric regressions. Real recovered faces use opt-in acceptance."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import font_selection as fs
from kurina.source_fusion.font_authority import State, match
from . import acceptance_font_selection as acceptance
from .test_font_authority import discover, sfnt

Probe = fs.Probe


class SelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "sample.ttf"
        self.file.write_bytes(sfnt())
        self.asset, = fs.inventory(self.root)
        self.face, = self.asset.faces

    def observe(self, p, family=None, weight=400, italic=False, index=0, provider="fontconfig",
                path=None, extra="", checked=True, sub="Regular", aliases=()):
        family = family or p.family
        face = replace(self.face, families=(family, *aliases), weight=weight, italic=italic,
                       subfamilies=(sub,), index=index)
        asset = replace(self.asset, faces=(face,))
        log = (f"Using font provider {provider}\nfontselect: ({p.family}, {p.weight}, "
               f"{100 if p.italic else 0}) -> {path or self.file}, {index}, DemoPS\n{extra}")
        with patch.object(fs.renderer_input, "render", return_value=(bytes([255])*640*160*3, log)) as run:
            result = fs._observe(p, {}, {str(self.file): asset}, checked, "ffmpeg")
        self.assertIn(f"Probe,{p.family},64", run.call_args.args[1].decode())
        return result

    def pair(self, bold, italic):
        results = []
        for b in (False, True):
            for i in (False, True):
                r = self.observe(Probe("Jester108", b, i))
                r = replace(r, ink=100+20*b, row_slope=0.2-0.3*i, frame_hash=str((b, i)))
                results.append(fs.Result((r, r)))
        return fs.styling_evidence(tuple(results), Probe("Jester108", bold, italic))

    def test_isolation(self):
        with patch.object(fs, "_inventory", side_effect=lambda env: {
                (str(next((Path(env["HOME"])/"fonts").iterdir())), "0"): {"demo"}}):
            with fs._private_fonts(self.root, (self.asset,)) as (env, files, checked):
                xml = Path(env["FONTCONFIG_FILE"]).read_text()
                self.assertTrue(checked)
                self.assertNotIn("<include", xml)
                self.assertIn(str(Path(next(iter(files))).parent), xml)
                self.assertNotIn("fontsdir", xml)

    def test_foreign_inventory(self):
        with patch.object(fs, "_inventory", return_value={("foreign", "0"): set()}):
            with fs._private_fonts(self.root, (self.asset,)) as (_, _, checked):
                self.assertFalse(checked)

    def test_identity(self):
        s, = self.observe(Probe("Demo")).selections
        self.assertEqual((s.digest, s.file), (sha256(sfnt()).hexdigest(), "sample.ttf"))

    def test_index(self):
        s, = self.observe(Probe("Demo"), index=2).selections
        self.assertEqual(s.index, 2)

    def test_named_weight(self):
        r = self.observe(Probe("Qlassik Bold"), weight=700)
        self.assertEqual(r.verdict, "OBSERVED_NAMED_WEIGHT")
        self.assertFalse(r.fallback)

    def test_raleigh(self):
        r = self.observe(Probe("Raleigh LT Std"), weight=600, sub="Demi")
        self.assertEqual(r.verdict, "OBSERVED_NONDEFAULT_WEIGHT")

    def test_baar_regular(self):
        self.assertEqual(self.observe(Probe("Baar108")).verdict, "OBSERVED_EXACT")

    def test_baar_bold(self):
        r = self.observe(Probe("Baar108", True))
        self.assertEqual(r.verdict, "OBSERVED_BASE_FACE")
        self.assertEqual(fs.styling_evidence((fs.Result((r, r)),), r.request), "UNRESOLVED")

    def test_jester_regular(self):
        self.assertEqual(self.observe(Probe("Jester108")).verdict, "OBSERVED_EXACT")

    def test_jester_italic(self):
        self.assertEqual(self.pair(False, True), "INFERRED_OBLIQUE")

    def test_jester_bold(self):
        self.assertEqual(self.pair(True, False), "INFERRED_BOLD")

    def test_jester_combined(self):
        self.assertEqual(self.pair(True, True), "INFERRED_BOLD_OBLIQUE")

    def test_candara(self):
        self.assertFalse(self.observe(Probe("Candara")).fallback)

    def test_candara_italic(self):
        r = self.observe(Probe("Candara", False, True), italic=True)
        self.assertEqual((r.selections[0].slant, r.verdict), (100, "OBSERVED_EXACT"))

    def test_candara_light_alias(self):
        r = self.observe(Probe("Candara Light"), "Candara", aliases=("Candara Light",))
        self.assertFalse(r.fallback)
        self.assertIn("Candara Light", r.selections[0].face.families)

    def test_duplicate_olivier(self):
        other = self.root / "duplicate.ttf"
        other.write_bytes(self.file.read_bytes())
        with patch.object(fs, "_inventory", return_value={}):
            with fs._private_fonts(self.root, fs.inventory(self.root)) as (_, files, _):
                self.assertEqual(len(files), 1)
        self.assertEqual(len(fs.inventory(self.root)), 2)

    def test_helvetica(self):
        self.assertTrue(self.observe(Probe("Helvetica", True), "Helvetica Neue").fallback)

    def test_haettenschweiler(self):
        self.assertEqual(self.observe(Probe("Haettenschweiler"), "XP Ziba").verdict, "OBSERVED_FALLBACK")

    def test_external_path(self):
        r = self.observe(Probe("Demo"), path="/outside/sample.ttf")
        self.assertEqual(r.isolation, "HOST_CONTAMINATION_POSSIBLE")
        self.assertIsNone(r.selections[0].digest)
        self.assertEqual(r.verdict, "UNVERIFIED")

    def test_coretext_acceptance_skip(self):
        run = self.observe(Probe("Demo"), provider="coretext")
        self.assertEqual(run.verdict, "UNVERIFIED")
        with self.assertRaisesRegex(unittest.SkipTest, "CoreText"):
            acceptance.SelectionAcceptance().check_primary([fs.Result((run, run))] * 19)

    def test_fontconfig_contamination_fails_acceptance(self):
        run = self.observe(Probe("Demo"), checked=False)
        with self.assertRaises(AssertionError):
            acceptance.SelectionAcceptance().check_primary([fs.Result((run, run))] * 19)

    def test_unknown_provider_fails_acceptance(self):
        run = self.observe(Probe("Demo"), provider="unknown")
        with self.assertRaisesRegex(AssertionError, "Unknown"):
            acceptance.SelectionAcceptance().check_primary([fs.Result((run, run))] * 19)

    def test_wrong_provider(self):
        self.assertEqual(self.observe(Probe("Demo"), provider="coretext").verdict, "UNVERIFIED")

    def test_glyph_fallback(self):
        r = self.observe(Probe("Demo"), extra="Glyph 0x1234 not found, selecting one more font")
        self.assertTrue(r.fallback)
        self.assertIn("0x1234", r.diagnostics[0])

    def test_repeated(self):
        r = self.observe(Probe("Demo"))
        self.assertTrue(fs.Result((r, r, r)).deterministic)
        self.assertFalse(fs.Result((r, replace(r, frame_hash="different"))).deterministic)
        self.assertFalse(fs.Result((r, replace(r, fallback=True))).deterministic)

    def test_cleanup_on_error(self):
        with patch.object(fs, "_inventory", return_value={}):
            with self.assertRaises(RuntimeError):
                with fs._private_fonts(self.root, (self.asset,)) as (env, _, _):
                    path = Path(env["HOME"])
                    raise RuntimeError
        self.assertFalse(path.exists())

    def test_no_install_or_publication(self):
        before = dict(os.environ)
        with patch.object(fs, "_inventory", return_value={}):
            with fs._private_fonts(self.root, (self.asset,)) as (env, files, _):
                self.assertTrue(all(Path(f).is_relative_to(env["HOME"]) for f in files))
                self.assertEqual({p.suffix for p in Path(env["HOME"]).rglob("*") if p.is_file()},
                                 {".conf", ".ttf"})
        self.assertEqual(dict(os.environ), before)
        self.assertEqual(self.file.read_bytes(), sfnt())
        self.assertEqual(list(self.root.iterdir()), [self.file])

    def test_changed_binary(self):
        self.file.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            with fs._private_fonts(self.root, (self.asset,)):
                self.fail()

    def test_f1_stays_strict(self):
        asset = replace(self.asset, faces=(replace(self.face, weight=700),))
        self.assertEqual(match(discover()[0], (asset,)).state, State.MISSING)

    def test_no_external_subtitle_input(self):
        with self.assertRaises(ValueError):
            fs._fixture(Probe("Demo\nDialogue: injected"))

    def test_style_flags(self):
        self.assertIn(b",-1,-1,0,0,", fs._fixture(Probe("Demo", True, True)))

    def test_minimum_runs(self):
        with self.assertRaises(ValueError):
            fs.diagnose(self.root, (Probe("Demo"),), 1)
