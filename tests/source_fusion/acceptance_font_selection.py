"""Private F2 diagnostics on the shared recovered pack. Requires no MKV."""
import os
import unittest

from kurina.source_fusion import renderer_input
from kurina.source_fusion.font_assets import inventory
from kurina.source_fusion.font_selection import Probe, diagnose, styling_evidence

if __package__:
    from .acceptance_provider import Capability, capability, require_controlled
    from .acceptance_ass_document import ROOT, corpus_paths
    from .container_evidence import evidence
else:
    from acceptance_provider import Capability, capability, require_controlled
    from acceptance_ass_document import ROOT, corpus_paths
    from container_evidence import evidence


CASES = (
    Probe("Qlassik Bold"), Probe("QlassikBold"), Probe("Raleigh LT Std"),
    Probe("Baar108"), Probe("Baar108", True),
    *(Probe(family, bold, italic) for family in ("Jester108", "Candara")
      for bold in (False, True) for italic in (False, True)),
    Probe("Candara Light"), Probe("Candara Light", False, True),
    Probe("olivier"), Probe("Helvetica", True), Probe("Helvetica", True, True),
    Probe("Haettenschweiler"),
)


class SelectionAcceptance(unittest.TestCase):
    def check_primary(self, results):
        self.assertEqual(len(results), len(CASES))
        capabilities = set()
        for result in results:
            self.assertTrue(result.deterministic)
            run = result.runs[0]
            self.assertTrue(run.renderer)
            active = capability(run.renderer[-1])
            capabilities.add(active)
            if active == Capability.RENDER_ONLY:
                self.assertEqual(run.isolation, "HOST_CONTAMINATION_POSSIBLE")
                self.assertEqual(result.verdict, "UNVERIFIED")
            else:
                self.assertEqual(run.isolation, "ISOLATED")
        require_controlled(capabilities)

    def test_selection(self):
        bundle = ROOT.parent / "Font_Authority/Bleach_12"
        root = bundle / "attachments"
        assets = inventory(root)
        self.assertEqual(len(assets), 166)
        paths = [p for p in corpus_paths(ROOT) if p.parent.name == "Bleach 12"]
        records = evidence(bundle, assets, paths)["English Full.ass"]
        copies = [p for p in records if p.attachment_id in ("47", "130")]
        self.assertEqual(len(copies), 2)
        self.assertEqual(len({p.uid for p in copies}), 2)
        self.assertEqual(len({p.recovered_digest for p in copies}), 1)
        try:
            print(renderer_input.version(renderer_input.renderer(os.environ), os.environ))
            results = diagnose(root, CASES)
            print("Renderer", results[0].runs[0].renderer)
            for result in results:
                r = result.runs[0]
                candidates = [a.filename for a in assets for f in a.faces
                              if r.request.family.casefold() in
                              {n.casefold() for n in f.families + f.full_names + f.postscript}]
                print(r.request, "candidates", candidates, result.verdict, r.isolation,
                      "stable", result.deterministic, "fallback", r.fallback, r.diagnostics,
                      "ink", r.ink, "slope", round(r.row_slope, 4), "frame", r.frame_hash,
                      "synthesis", styling_evidence(results, r.request))
                for s in r.selections:
                    print("selected", s.source, s.family, s.weight, s.slant, s.file, s.digest, s.index,
                          s.reported_name, s.face.families if s.face else None,
                          s.face.full_names if s.face else None,
                          [(a.filename, a.digest[:12]) for a in assets if a.digest == s.digest])
                if r.isolation == "ISOLATED":
                    self.assertGreater(r.ink, 0)
                    for selection in r.selections:
                        self.assertIn(selection.digest, {a.digest for a in assets})
            self.check_primary(results)
            singles = []
            for omitted in copies:
                result, = diagnose(root, (Probe("olivier"),), exclude=(omitted.path,))
                self.assertTrue(result.deterministic)
                self.assertEqual(result.runs[0].isolation, "ISOLATED")
                singles.append(result.runs[0])
            self.assertEqual(singles[0], singles[1])
            self.assertEqual(singles[0].selections[0].digest, copies[0].recovered_digest)
            print("olivier equivalent binary", [(p.attachment_id, p.uid) for p in copies])

            lighter = tuple(a.path for a in assets if a.filename.startswith(("085_", "086_")))
            controls = diagnose(root, (Probe("Candara"), Probe("Candara", False, True)), exclude=lighter)
            for case in controls:
                self.assertTrue(case.deterministic)
                r = case.runs[0]
                self.assertEqual(r.isolation, "ISOLATED")
                print("Without Light", r.request, r.isolation,
                      [(s.reported_name, s.digest) for s in r.selections], r.frame_hash)

            alternate = diagnose(root, CASES, source_order=True)
            for first, second in zip(results, alternate):
                self.assertTrue(second.deterministic)
                a, b = first.runs[0], second.runs[0]
                self.assertEqual(b.isolation, "ISOLATED")
                if (a.frame_hash != b.frame_hash or a.fallback != b.fallback
                        or [(s.digest, s.index) for s in a.selections] !=
                           [(s.digest, s.index) for s in b.selections]):
                    print("Order sensitive", a.request, b.isolation,
                          [(s.reported_name, s.digest) for s in b.selections])
        finally:
            self.assertEqual(assets, inventory(root))
