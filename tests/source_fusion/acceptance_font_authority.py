"""Opt-in historical request inventory. A passing inventory grants no rendering verdict."""
from collections import Counter, defaultdict
from hashlib import sha256
import unittest

from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.font_assets import inventory
from kurina.source_fusion.font_authority import State, document_state, match, requests

if __package__:
    from .container_evidence import container_match, evidence
    from .acceptance_ass_document import ROOT, corpus_paths
else:
    from container_evidence import container_match, evidence
    from acceptance_ass_document import ROOT, corpus_paths


class AuthorityAcceptance(unittest.TestCase):
    def test_inventory(self):
        paths = corpus_paths(ROOT)
        self.assertEqual(len(paths), 11)
        root = ROOT.parent / "Font_Authority"
        bundle = root / "Bleach_12"
        assets = inventory(bundle / "attachments")
        episode = [p for p in paths if p.parent.name == "Bleach 12"]
        proofs = {}
        if bundle.exists():
            binaries = Counter(a.digest for a in assets)
            print("files", len(assets), "valid", sum(bool(a.faces) and not a.issues for a in assets),
                  "distinct", len(binaries), "duplicates", len(assets)-len(binaries),
                  "distinct faces", len({(a.digest, f.index) for a in assets for f in a.faces}),
                  "collection faces", sum(f.collection for a in assets for f in a.faces))
            for a in assets:
                print(a.path, a.digest, a.issues,
                      [(f.index, f.families, f.postscript, f.weight, f.italic) for f in a.faces])
            proofs = evidence(bundle, assets, episode)
        else:
            print("Bleach_12 bundle absent, container authority unavailable")
        others = tuple(a for a in inventory(root) if not a.path.startswith("Bleach_12/"))

        names = defaultdict(set)
        documents = defaultdict(set)
        inline = Counter()
        for path in paths:
            label = path.relative_to(ROOT).as_posix()
            doc = parse_document(path.read_bytes())
            unique = {}
            for r in requests(doc):
                if r.origin in ("style", "inline"):
                    names[r.origin].add(r.authored)
                    documents[r.authored, r.effective, r.origin].add(label)
                if r.origin == "inline":
                    inline[r.authored] += 1
                unique.setdefault((r.authored, r.weight, r.italic), r)
            matches = []
            for key, req in sorted(unique.items(), key=lambda item: repr(item[0])):
                result = (container_match(req, assets, proofs.get(path.name, ())) if path in episode
                          else match(req, others))
                matches.append(result)
                print(label, key, result.state.value,
                      [(c.digest, c.face.index, c.state.value) for c in result.candidates])
            counts = Counter(m.state for m in matches)
            after = sha256(path.read_bytes()).hexdigest()
            print(label, "authority", document_state(tuple(matches)).value,
                  {s.value: counts[s] for s in State}, "unresolved", len(matches)-counts[State.AUTHORITATIVE],
                  "before", doc.digest, "after", after)
            self.assertEqual(doc.digest, after)
        for key, labels in sorted(documents.items()):
            print(key, sorted(labels))
        print("Style", len(names["style"]), "inline", inline, "distinct", len(set.union(*names.values())))
        self.assertEqual(len(names["style"]), 22)
        self.assertEqual(inline, Counter({"international playboy": 68}))
        self.assertEqual(len(names["style"] | names["inline"]), 23)
        self.assertEqual(inventory(bundle / "attachments"), assets)
        self.assertEqual(tuple(a for a in inventory(root) if not a.path.startswith("Bleach_12/")), others)
