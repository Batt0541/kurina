"""Small synthetic SFNT tables only. No installed fonts or rendering required."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest

from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.font_assets import inventory
from kurina.source_fusion.font_authority import (
    Kind, Provenance, State, document_state, match, requests,
)


def discover(text="plain"):
    return requests(parse_document((
        "[V4+ Styles]\nFormat: Name, Fontname, Bold, Italic\n"
        "Style: Main,Demo,0,0\nStyle: Other,@Vertical,-1,-1\n"
        "[Events]\nFormat: Start, End, Style, Text\n"
        "Dialogue: 0:00:00.00,0:00:01.00,Main," + text
    ).encode()))


def sfnt(offset=0, weight=400, italic=False, family="Demo", variable=False, cmap=None):
    names = {1: family, 2: "Regular", 4: "Full Face", 5: "v1", 6: "DemoPS", 16: "Alias"}
    base = 6 + 12*len(names)
    directory = pack(">HHH", 0, len(names), base)
    strings = b""
    for key, name in names.items():
        data = name.encode("utf-16-be")
        directory += pack(">6H", 3, 1, 1033, key, len(data), len(strings))
        strings += data
    tables = {
        b"name": directory + strings,
        b"OS/2": pack(">4xHH54xH", weight, 5, int(italic)),
        b"maxp": pack(">IH", 65536, 42),
    }
    if cmap:
        tables[b"cmap"] = pack(">HHHHI", 0, 1, 0, 4, 12) + cmap
    if variable:
        tables[b"fvar"] = pack(">I6H4siiiHH", 65536, 16, 2, 1, 20, 0, 8,
                               b"wght", 100<<16, 400<<16, 900<<16, 0, 256)
    header = pack(">IH6x", 65536, len(tables))
    body = b""
    for tag, data in tables.items():
        header += pack(">4sIII", tag, 0, offset + 12 + len(tables)*16 + len(body), len(data))
        body += data
    return header + body


def collection():
    first = sfnt(20)
    return pack(">4s4I", b"ttcf", 65536, 2, 20, 20+len(first)) + first + sfnt(20+len(first), 700)


class DiscoveryTests(unittest.TestCase):
    def test_style(self):
        r = discover()[0]
        self.assertEqual((r.authored, r.style, r.line, r.origin), ("Demo", "Main", 3, "style"))

    def test_inline(self):
        r = discover(r"{\fnNew Face}X")[-1]
        self.assertEqual((r.authored, r.origin, r.line), ("New Face", "inline", 7))

    def test_vertical(self):
        r = discover()[1]
        self.assertEqual((r.authored, r.effective, r.vertical), ("@Vertical", "Vertical", True))

    def test_bold(self):
        self.assertEqual(discover(r"{\b1}")[-1].weight, 700)

    def test_weight(self):
        self.assertEqual(discover(r"{\b600}")[-1].weight, 600)

    def test_italic(self):
        self.assertTrue(discover(r"{\i1}")[-1].italic)

    def test_both(self):
        r = discover(r"{\b1\i1}")[-1]
        self.assertEqual((r.weight, r.italic), (700, True))

    def test_resets(self):
        a, b, c, d = discover(r"{\rOther\fnNew\fn\r}")[-4:]
        self.assertEqual([r.authored for r in (a, b, c, d)], ["@Vertical", "New", "@Vertical", "Demo"])
        self.assertTrue(b.italic)
        self.assertFalse(d.italic)

    def test_unknown_reset(self):
        self.assertEqual(match(discover(r"{\rBroken}")[-1], ()).state, State.UNKNOWN)

    def test_nonfont_tags(self):
        self.assertEqual(len(discover(r"{\bord2\blur3\iclip(0,0,2,2)}")), 3)

    def test_unused_declaration(self):
        self.assertEqual(match(discover()[1], ()).state, State.MISSING)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "sample.ttf"
        self.path.write_bytes(sfnt())
        self.req = discover()[0]
        self.assets = inventory(self.root)
        self.proof = Provenance("sample.ttf", Kind.CHECKSUM, (self.req.document,), True,
                                sha256(sfnt()).hexdigest())

    def result(self, *proofs):
        return match(self.req, inventory(self.root), proofs)

    def test_digest(self):
        a, = self.assets
        self.assertEqual((a.digest, a.length, a.filename), (sha256(sfnt()).hexdigest(), len(sfnt()), "sample.ttf"))

    def test_metadata(self):
        f, = self.assets[0].faces
        self.assertEqual((f.width, f.glyph_count, f.versions, f.subfamilies), (5, 42, ("v1",), ("Regular",)))

    def test_aliases(self):
        for name in ("@Alias", "Full Face", "demops"):
            self.assertEqual(match(replace(self.req, authored=name), self.assets).state, State.LOCAL_UNVERIFIED)

    def test_different_hash_same_family(self):
        self.path.write_bytes(sfnt()+b"changed")
        self.assertEqual(self.result(self.proof).state, State.CONFLICT)

    def test_different_hash_same_postscript(self):
        self.req = replace(self.req, authored="DemoPS")
        self.path.write_bytes(sfnt(family="Other"))
        self.assertEqual(self.result(self.proof).state, State.CONFLICT)

    def test_duplicate_postscript(self):
        self.req = replace(self.req, authored="DemoPS")
        (self.root / "two.otf").write_bytes(sfnt(family="Other"))
        self.assertEqual(self.result().state, State.AMBIGUOUS)

    def test_duplicate_bytes(self):
        (self.root / "copy.OTF").write_bytes(sfnt())
        self.assertEqual(len(self.result().candidates), 1)

    def test_collection(self):
        self.path.rename(self.root / "faces.otc")
        (self.root / "faces.otc").write_bytes(collection())
        faces = inventory(self.root)[0].faces
        self.assertEqual([f.weight for f in faces if f.collection], [400, 700])

    def test_index(self):
        self.path.write_bytes(collection())
        self.req = replace(self.req, weight=700)
        c, = self.result().candidates
        self.assertEqual((c.digest, c.face.index), (sha256(collection()).hexdigest(), 1))

    def test_no_synthetic_italic(self):
        self.req = replace(self.req, italic=True)
        self.assertEqual(self.result().state, State.MISSING)

    def test_missing(self):
        self.req = replace(self.req, authored="Absent")
        self.assertEqual(self.result().state, State.MISSING)

    def test_local(self):
        self.assertEqual(self.result().state, State.LOCAL_UNVERIFIED)

    def test_verified(self):
        self.assertEqual(self.result(self.proof).state, State.AUTHORITATIVE)

    def test_wrong_checksum(self):
        self.assertEqual(self.result(replace(self.proof, historical_checksum="0"*64)).state, State.CONFLICT)

    def test_untrusted_checksum(self):
        self.assertEqual(self.result(replace(self.proof, verified=False)).state, State.PARTIAL)

    def test_incomplete(self):
        self.assertEqual(self.result(replace(self.proof, kind=Kind.ORIGINAL)).state, State.PARTIAL)

    def test_verified_attachment(self):
        p = replace(self.proof, kind=Kind.ORIGINAL, container="source", track="track", uid="uid",
                    historical_checksum="", recovered_digest=self.assets[0].digest)
        self.assertEqual(self.result(p).state, State.AUTHORITATIVE)

    def test_extraction(self):
        p = replace(self.proof, kind=Kind.EXTRACTION, container="source", extraction="record",
                    historical_checksum="", recovered_digest=self.assets[0].digest)
        self.assertEqual(self.result(p).state, State.AUTHORITATIVE)

    def test_other_document(self):
        self.assertEqual(self.result(replace(self.proof, documents=("other",))).state, State.LOCAL_UNVERIFIED)

    def test_ambiguous_authority(self):
        raw = sfnt()+b"second"
        (self.root / "second.ttf").write_bytes(raw)
        p = replace(self.proof, path="second.ttf", historical_checksum=sha256(raw).hexdigest())
        m = self.result(self.proof, p)
        self.assertEqual(m.state, State.AMBIGUOUS)
        self.assertEqual([c.state for c in m.candidates], [State.AUTHORITATIVE]*2)

    def test_conflicting_evidence(self):
        self.assertEqual(self.result(self.proof, replace(self.proof, recovered_digest="bad")).state, State.CONFLICT)

    def test_machine_independent(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / self.path.name).write_bytes(sfnt())
            self.assertEqual(inventory(Path(tmp)), self.assets)

    def test_repeat(self):
        self.assertEqual(inventory(self.root), self.assets)

    def test_pixels_cannot_grant_authority(self):
        p = replace(self.proof, kind=Kind.METADATA, notes="identical pixels and selection")
        self.assertEqual(self.result(p).state, State.PARTIAL)

    def test_bytes_preserved(self):
        self.result(self.proof)
        self.assertEqual(self.path.read_bytes(), sfnt())

    def test_no_files_created(self):
        self.assertEqual(inventory(self.root / "absent"), ())
        self.result()
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_nested_and_symlink(self):
        sub = self.root / "sub"
        sub.mkdir()
        (sub / "link.ttf").symlink_to(self.path)
        (sub / "font.TTC").write_bytes(collection())
        self.assertEqual([a.path for a in inventory(self.root)], ["sample.ttf", "sub/font.TTC"])

    def test_invalid(self):
        self.path.write_bytes(b"ttcf")
        self.assertEqual(self.result().state, State.UNKNOWN)

    def test_variable(self):
        self.path.write_bytes(sfnt(variable=True))
        self.assertEqual(inventory(self.root)[0].faces[0].axes, (("wght", 100, 400, 900),))
        self.assertEqual(self.result().state, State.UNKNOWN)

    def test_unicode_groups(self):
        cmap = pack(">HH5I", 12, 0, 28, 0, 1, 65, 67) + pack(">I", 0)
        self.path.write_bytes(sfnt(cmap=cmap))
        self.assertEqual(inventory(self.root)[0].faces[0].unicode_ranges, ((66, 67),))

    def test_unicode_segments(self):
        cmap = pack(">16H", 4, 32, 0, 4, 4, 1, 0, 67, 65535, 0, 65, 65535, 65472, 1, 0, 0)
        self.path.write_bytes(sfnt(cmap=cmap))
        self.assertEqual(inventory(self.root)[0].faces[0].unicode_ranges, ((65, 67),))

    def test_partial_document(self):
        self.assertEqual(document_state((self.result(self.proof), match(discover()[1], ()))), State.PARTIAL)


class ContainerEvidenceTests(unittest.TestCase):
    def setUp(self):
        import json
        from .container_evidence import evidence

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.path = root / "English Full.ass"
        self.path.write_bytes(b"[V4+ Styles]\nFormat: Name, Fontname, Bold, Italic\nStyle: Main,Demo,0,0\n"
                              b"[Events]\nFormat: Start, End, Style, Text\n"
                              b"Dialogue: 0:00:00.00,0:00:01.00,Main,A\n"
                              b"Dialogue: 0:00:00.00,0:00:01.00,Main,C\n"
                              b"Comment: 0:00:00.00,0:00:01.00,Main,B\n")
        self.extracted = root / "extracted-subtitles" / self.path.name
        self.extracted.parent.mkdir()
        self.extracted.write_bytes(self.path.read_bytes().replace(b"\n", b"\r\n"))
        self.asset = root / "attachments" / "001_test.ttf"
        self.asset.parent.mkdir()
        self.asset.write_bytes(sfnt())
        self.info = {"file_name": "sample.mkv",
                     "tracks": [{"type": "subtitles", "id": 2, "properties": {
                         "codec_id": "S_TEXT/ASS", "language": "eng", "forced_track": False}}],
                     "attachments": [{"id": 1, "properties": {"uid": 12}, "file_name": "test.ttf",
                                      "content_type": "font/ttf", "size": len(sfnt())}]}
        (root / "source-mkv.sha256").write_text("a"*64 + "  sample.mkv\n")
        (root / "attachments.sha256").write_text(sha256(sfnt()).hexdigest() + "  attachments/001_test.ttf\n")

        def check():
            (root / "mkvmerge-identification.json").write_text(json.dumps(self.info))
            assets = inventory(self.asset.parent)
            proof = evidence(root, assets, [self.path])[self.path.name]
            req = requests(parse_document(self.path.read_bytes()))[0]
            return match(req, assets, proof)
        self.check = check

    def test_serialization_difference(self):
        self.assertEqual(self.check().state, State.AUTHORITATIVE)

    def test_changed_style(self):
        self.extracted.write_bytes(self.path.read_bytes().replace(b"Demo", b"Other"))
        with self.assertRaises(ValueError):
            self.check()

    def test_reordered_events(self):
        lines = self.path.read_bytes().splitlines(True)
        self.extracted.write_bytes(b"".join(lines[:-3] + lines[-3:-1][::-1] + lines[-1:]))
        with self.assertRaises(ValueError):
            self.check()

    def test_extra_comment(self):
        self.extracted.write_bytes(self.path.read_bytes() + self.path.read_bytes().splitlines(True)[-1])
        with self.assertRaises(ValueError):
            self.check()

    def test_changed_bytes(self):
        self.asset.write_bytes(sfnt(weight=700))
        with self.assertRaises(ValueError):
            self.check()

    def test_competing_tracks(self):
        self.info["tracks"] *= 2
        with self.assertRaises(ValueError):
            self.check()

    def test_intact_comment_block_relocation(self):
        lines = self.path.read_bytes().splitlines(True)
        self.extracted.write_bytes(b"".join(lines[:-3] + lines[-1:] + lines[-3:-1]))
        self.assertEqual(self.check().state, State.AUTHORITATIVE)

    def test_interleaving_rejected(self):
        lines = self.path.read_bytes().splitlines(True)
        self.extracted.write_bytes(b"".join(lines[:-2] + lines[-2:][::-1]))
        with self.assertRaises(ValueError):
            self.check()

    def test_incomplete_cmap(self):
        self.asset.write_bytes(sfnt(cmap=b"\x00\x04"))
        face, = inventory(self.asset.parent)[0].faces
        self.assertIsNone(face.unicode_ranges)
        self.assertIn("Demo", face.families)

    def test_duplicate_attachment_identity(self):
        from .container_evidence import container_match
        req = discover()[0]
        assets = inventory(self.asset.parent)
        proof = Provenance(assets[0].path, Kind.ORIGINAL, (req.document,), True,
                           container="a"*64, track="2", uid="1", recovered_digest=assets[0].digest)
        self.assertEqual(container_match(req, assets, (proof, replace(proof, uid="2"))).state,
                         State.AMBIGUOUS)

    def test_terminal_sentinel(self):
        cmap = pack(">16H", 4, 32, 0, 4, 4, 1, 0, 67, 65535, 0, 65, 65535, 65472, 1, 0, 65535)
        self.asset.write_bytes(sfnt(cmap=cmap))
        self.assertEqual(inventory(self.asset.parent)[0].faces[0].unicode_ranges, ((65, 67),))
