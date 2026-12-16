"""Private R4 diagnostic. Isolate each square in memory, never as publication evidence."""
from hashlib import sha256
import os
from pathlib import Path
import unittest

from kurina.source_fusion import controlled_render as cr, render_validation as rgb
from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import transform
from kurina.source_fusion.font_assets import inventory
from kurina.source_fusion.font_selection import Probe, diagnose
from kurina.source_fusion.semantics import analyse

if __package__:
    from .acceptance_controlled_render import ROOT, corpus_paths, snapshot
    from .container_evidence import evidence
else:
    from acceptance_controlled_render import ROOT, corpus_paths, snapshot
    from container_evidence import evidence


def squares(data):
    lines = data.decode("utf-8").splitlines(True)
    static = [line for line in lines if not line.startswith("Dialogue:")]
    for number, line in enumerate(lines, 1):
        if "\u2b1b" in line:
            fields = line.rstrip().split(",", 9)
            # Retain styles and overrides, remove competing Dialogue layers.
            yield number, fields, ("".join(static) + line).encode()


class GlyphAcceptance(unittest.TestCase):
    def test_squares(self):
        pack = Path(os.environ.get("KURINA_FONT_ROOT", ROOT.parent / "Font_Authority")) / "Bleach_01"
        for folder in (ROOT, pack):
            self.addCleanup(self.assertTrueSnapshot, folder, snapshot(folder))
        root = pack / "attachments"
        assets = inventory(root)
        paths = [p for p in corpus_paths(ROOT) if p.parent.name == "Bleach 01"]
        evidence(pack, assets, [p for p in paths if p.stem.startswith("English")])
        self.assertEqual(len(assets), 166)
        names = {name.casefold() for asset in assets for face in asset.faces
                 for name in face.families + face.full_names + face.postscript}
        self.assertNotIn("tin doghouse", names)
        # Counterfactual probes only. Never pass a reduced pack to the gate.
        probes = (Probe("Candara"), Probe("Candara", italic=True))
        light = tuple(a.path for a in assets if any("Candara Light" in f.families for f in a.faces))
        self.assertEqual(len(light), 2)
        ordinary = diagnose(root, probes)
        without_light = diagnose(root, probes, exclude=light)
        for regular, alternate in zip(ordinary, without_light, strict=True):
            left, right = regular.runs[0], alternate.runs[0]
            if "coretext" in left.renderer:
                self.skipTest("CoreText cannot isolate this font pack")
            for result in (regular, alternate):
                self.assertTrue(result.deterministic)
                self.assertEqual(result.runs[0].isolation, "ISOLATED")
                self.assertFalse(result.runs[0].diagnostics)
            self.assertNotEqual(left.selections[0].digest, right.selections[0].digest)
            self.assertNotEqual(left.frame_hash, right.frame_hash)
            print("R4 Candara", left.selections[0].reported_name, right.selections[0].reported_name,
                  "different pixels", flush=True)
        tracks = analyse(*(parse_ass(p.read_text(encoding="utf-8-sig"), source=p.stem,
                                     language=p.stem.split()[0]) for p in paths)).tracks
        for path, track in zip(paths, tracks, strict=True):
            if not path.stem.startswith("English"):
                continue
            data = path.read_bytes()
            doc = parse_document(data)
            plan = plan_document(doc, track)
            candidate = transform(doc, plan).candidate
            left, right = list(squares(data)), list(squares(candidate))
            first = 162 if path.stem == "English Forced" else 191
            self.assertEqual([n for n, _, _ in left], list(range(first, first+41)))
            times = (239261, 240590, 241919) if first == 191 else (
                239261, 239925, 240590, 241255, 241919)
            points = tuple(rgb.Point(ms, ()) for ms in times)
            runs = []
            for _ in range(2):
                observations = []
                with cr._private_fonts(root, assets) as (env, files, checked):
                    self.assertTrue(checked)
                    binary = rgb.renderer_input.renderer(env)

                    def probe(payload):
                        traces = []

                        def observe(points, details, log):
                            if "coretext" in details:
                                self.skipTest("CoreText cannot isolate this font pack")
                            traces.append(cr._trace(points, details, log, files))

                        pixels = rgb._render(payload, (768, 576), points,
                                             env, binary, observe)[0]
                        trace, = traces
                        size = 768*576*3
                        self.assertEqual(len(pixels), size*len(times))
                        frames = [pixels[i:i+size] for i in range(0, len(pixels), size)]
                        return trace, tuple(sha256(f).digest() for f in frames), all(
                            f.count(f[:3]) != size//3 for f in frames)

                    for (n, a, original), (m, b, copy) in zip(left, right, strict=True):
                        self.assertEqual(a[1:4], ["0:03:59.26", "0:04:01.92", "Sign"])
                        self.assertEqual(a[9].split("}")[-1], "\u2b1b")
                        self.assertEqual(a[9].count("\u2b1b"), 1)
                        self.assertEqual(a[9], b[9])
                        observed = probe(original)
                        self.assertEqual(observed, probe(copy))
                        trace, digest, visible = observed
                        slant = 100 if r"\i1" in a[9] else 0
                        self.assertTrue(visible)
                        # Independent negative control, never a candidate or receipt input.
                        # A second unsupported character can identify placeholder-like
                        # pixels, but libass does not expose the terminal glyph index.
                        control, hashes, _ = probe(original.replace("\u2b1b".encode(), "\U0010fffd".encode()))
                        self.assertTrue(any("failed to find any fallback with glyph 0x10FFFD"
                                            in msg for _, msg in control.diagnostics))
                        self.assertEqual(digest, hashes)
                        self.assertEqual(trace.choices, control.choices)
                        request = f"(Tin Doghouse, 400, {slant})"
                        messages = [msg for _, msg in trace.diagnostics]
                        self.assertTrue(any("Glyph 0x2B1B not found" in msg and request in msg
                                            for msg in messages))
                        self.assertTrue(any("failed to find any fallback with glyph 0x2B1B" in msg
                                            and request in msg for msg in messages))
                        self.assertTrue(trace.choices)
                        for choice in trace.choices:
                            s = choice.selected
                            self.assertEqual((s.family, s.reported_name, s.index),
                                             ("Tin Doghouse", "XPZiba", 0))
                            self.assertTrue(choice.fallback)
                            self.assertTrue(s.face.unicode_ranges)
                            self.assertFalse(any(lo <= 0x2B1B <= hi for lo, hi in s.face.unicode_ranges))
                        observations.append((n, m, a[9].index("\u2b1b"), observed))
                runs.append(observations)
            self.assertTrue(runs[0] == runs[1])
            visible = sum(row[3][2] for row in runs[0])
            print("R4", path.stem, "visible", visible, "of", len(left),
                  "candidate lines", right[0][0], right[-1][0],
                  "zero-based text offsets", [r[2] for r in runs[0]], flush=True)

    def assertTrueSnapshot(self, folder, before):
        self.assertTrue(snapshot(folder) == before)
