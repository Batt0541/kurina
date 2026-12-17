"""Bleach 01 French Full revision diagnostics. No publication evidence issued."""
from collections import Counter
from difflib import SequenceMatcher
from hashlib import sha256
import os
import re
from pathlib import Path
import unittest

from kurina.source_fusion import controlled_render as cr, render_validation as rgb
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.font_assets import inventory

if __package__:
    from .acceptance_controlled_render import ROOT, snapshot
    from .container_evidence import association, evidence
    from .revision_evidence import align, fonts, records
else:
    from acceptance_controlled_render import ROOT, snapshot
    from container_evidence import association, evidence
    from revision_evidence import align, fonts, records


def midpoint(row):
    def ms(value):
        h, m, s = value.split(":")
        return (int(h)*3600 + int(m)*60)*1000 + int(s.replace(".", ""))*10
    return (ms(row[1])+ms(row[2]))//2


def omit(doc, indices):
    """In-memory ablation control for attributing differences to specific events."""
    dialogue = iter(range(len(records(doc, "dialogue"))))
    return doc.bom + b"".join(row.raw for row in doc.records
                              if row.identity.kind != "dialogue" or next(dialogue) not in indices)


def frames(payload, times, env, files):
    def observe(points, details, log):
        if "coretext" in details:
            raise unittest.SkipTest("Controlled font isolation unavailable on CoreText")
        cr._trace(points, details, log, files)

    size = 1440*1080*3
    binary = rgb.renderer_input.renderer(env)
    result = {}
    for start in range(0, len(times), 12):
        points = tuple(rgb.Point(t, ()) for t in times[start:start+12])
        pixels = rgb._render(payload, (1440, 1080), points, env, binary, observe)[0]
        if len(pixels) != size*len(points):
            raise ValueError("Missing frames")
        for i, point in enumerate(points):
            result[point.ms] = sha256(pixels[i*size:(i+1)*size]).digest()
    return result


class RevisionAcceptance(unittest.TestCase):
    def test_revision(self):
        pack = Path(os.environ.get("KURINA_FONT_ROOT", ROOT.parent / "Font_Authority")) / "Bleach_01"
        for folder in (ROOT, pack):
            self.addCleanup(self.check_snapshot, folder, snapshot(folder))
        path = ROOT / "Bleach 01/French Full.ass"
        extracted = pack / "extracted-subtitles" / path.name
        root = pack / "attachments"
        assets = inventory(root)
        self.assertEqual(len(assets), 166)
        # Bind the extraction to its own record sequence, never the older fixture.
        pins = evidence(pack, assets, [extracted])[path.name]
        self.assertEqual({p.track for p in pins}, {"5"})
        a, b = path.read_bytes(), extracted.read_bytes()
        historical, recovered = parse_document(a), parse_document(b)
        self.assertTrue(historical.digest != recovered.digest)
        self.assertTrue(all(pin.extraction == recovered.digest and
                            pin.documents == (recovered.digest,) for pin in pins))
        headers = [tuple(line for line in raw.decode("utf-8-sig").split("[Aegisub")[0].splitlines()
                         if line and not line.startswith(";")) for raw in (a, b)]
        self.assertEqual(len(headers[0]), 15)  # section heading plus 14 fields
        self.assertTrue(headers[0] == headers[1])
        with self.assertRaises(ValueError):
            association(historical, recovered)
        old, new = (records(d, "style") for d in (historical, recovered))
        self.assertTrue(old[:-1] == new)
        self.assertEqual((len(new), old[-1][0].strip()), (16, "Default 2"))
        fields = next(r.columns for r in historical.records if r.identity.kind == "style")
        self.assertEqual({name for name, u, v in zip(fields, old[-1], new[0], strict=True) if u != v},
                         {"Name", "Bold", "Outline", "Shadow", "MarginL", "MarginR", "MarginV"})
        comments, other = (records(d, "comment") for d in (historical, recovered))
        self.assertEqual(len(comments), 99)
        self.assertTrue(Counter(comments) == Counter(other))
        self.assertTrue(comments != other)
        x, y = (records(d, "dialogue") for d in (historical, recovered))
        pairs = align(x, y)
        self.assertEqual((len(x), len(y), len(pairs.exact), len(pairs.style_only),
                          len(pairs.end_only)), (5249, 5250, 4948, 284, 17))
        self.assertFalse(pairs.unmatched_left)
        added, = pairs.unmatched_right
        self.assertEqual(y[added][3], "Pseudo")
        self.assertEqual({(x[i][3], y[j][3]) for i, j in pairs.style_only}, {("Default 2", "Default")})
        self.assertTrue(all(x[i][1] == x[i][2] and y[j][2] > y[j][1] for i, j in pairs.end_only))
        self.assertEqual(SequenceMatcher(None, x, y, autojunk=False).find_longest_match().size, 61)
        self.assertEqual(len(set(x) & set(y)), 4948)
        self.assertEqual(len(set(r[1:3]+r[9:] for r in x) & set(r[1:3]+r[9:] for r in y)), 5232)
        tags = Counter(tuple(re.findall(r"\{[^{}]*\}", r[9])) for r in x if "{" in r[9])
        self.assertEqual((sum(tags.values()), len(tags), sum(n == 1 for n in tags.values())),
                         (5007, 2798, 2085))
        before, after = fonts(historical), fonts(recovered)
        self.assertEqual(before - after, {("Jester108", 400, False): 330,
                                          ("Jester108", 400, True): 52})
        self.assertEqual(after - before, {("Jester108", 700, False): 329,
                                          ("Jester108", 700, True): 52,
                                          ("Haettenschweiler", 400, False): 1})
        self.assertEqual(set(before)-set(after),
                         {("Jester108", 400, False), ("Jester108", 400, True)})
        groups = {"style": [midpoint(x[i]) for i, _ in pairs.style_only],
                  "fx": [midpoint(y[j]) for _, j in pairs.end_only],
                  "added": [midpoint(y[added])], "shared": [2000, 118000, 144000, 1287850]}
        times = sorted(set(sum(groups.values(), [])))
        with cr._private_fonts(root, assets) as (env, files, checked):
            self.assertTrue(checked)
            self.assertEqual(len(times), 306)
            left = frames(a, times, env, files)
            right = frames(b, times, env, files)
            for name, points in groups.items():
                changed = [t for t in points if left[t] != right[t]]
                print("R5", name, len(points), len(set(points)), "different", len(changed),
                      changed[:20], flush=True)
                self.assertEqual(len(changed), 0 if name == "shared" else len(points))
            # Change just the style reference in a diagnostic memory buffer.
            # No edits to the real fixture, recovered track or canonical candidate.
            switched = b"".join(row.raw.replace(b",Default 2,", b",Default,", 1)
                                if row.identity.kind == "dialogue" and row.field("style") == "Default 2"
                                else row.raw for row in historical.records)
            restored = frames(switched, times, env, files)
            print("R5 style-only residual", sum(restored[t] != right[t] for t in groups["style"]),
                  flush=True)
            self.assertTrue(all(restored[t] == right[t] for t in groups["style"]))
            indices = {j for _, j in pairs.end_only} | {added}
            edited = sorted(groups["fx"]+groups["added"])
            control = frames(omit(recovered, indices), edited, env, files)
            print("R5 removed FX/added", [t for t in edited if control[t] != right[t]],
                  "residual", [t for t in edited if control[t] != left[t]], flush=True)
            self.assertTrue(all(control[t] == left[t] != right[t] for t in edited))
            # Reverse only comment placement, leaving Dialogue order intact.
            blocks = [r.raw for r in historical.records if r.identity.kind == "comment"]
            reverse = b"".join(blocks.pop() if r.identity.kind == "comment" else r.raw
                               for r in historical.records)
            self.assertEqual(left, frames(reverse, times, env, files))

    def check_snapshot(self, folder, prior):
        self.assertTrue(snapshot(folder) == prior)
