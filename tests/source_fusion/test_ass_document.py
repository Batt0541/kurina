"""Synthetic physical document evidence only."""
import codecs
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kurina.source_fusion.ass import parse_ass
from kurina.source_fusion.ass_document import UnsupportedEncoding, parse_document
from kurina.source_fusion.semantics import analyse


STYLES = "[V4+ Styles]\nFormat: Fontname, Name, Encoding, Custom\nStyle: Mono,Label,128, x\n"
EVENTS = "[Events]\nFormat: Style, Layer, End, Start, Actor, MarginL, MarginR, MarginV, Effect, Text\n"
ROW = r"Dialogue: Label,02,0:00:01.00,0:00:01.00,A,001,00,0,,{\pos(1,2)}Gate, A"
SOURCE = STYLES + EVENTS + ROW


class DocumentTests(unittest.TestCase):
    def check_bytes(self, data):
        doc = parse_document(data)
        self.assertEqual(doc.reconstruct(), data)
        for record in doc.records:
            self.assertEqual(record.raw, data[record.start:record.stop])
        return doc

    def codes(self, text):
        return [i.code for i in self.check_bytes(text.encode()).diagnostics]

    def test_round_trip(self):
        self.assertFalse(self.codes(SOURCE))

    def test_bom(self):
        doc = self.check_bytes(codecs.BOM_UTF8 + SOURCE.encode())
        self.assertEqual(doc.bom, codecs.BOM_UTF8)

    def test_utf16(self):
        for codec, bom in (("utf-16-le", codecs.BOM_UTF16_LE), ("utf-16-be", codecs.BOM_UTF16_BE)):
            doc = self.check_bytes(bom + (SOURCE + " 星🌟\r\n").encode(codec))
            self.assertEqual((doc.encoding, doc.bom), (codec, bom))

    def test_crlf(self):
        self.assertEqual(self.check_bytes(b"; hi\r\n").records[0].ending, "\r\n")

    def test_lf(self):
        self.assertEqual(self.check_bytes(b"; hi\n").records[0].ending, "\n")

    def test_mixed(self):
        doc = self.check_bytes(b"; a\r\n; b\n; c\r; d")
        self.assertEqual([r.ending for r in doc.records], ["\r\n", "\n", "\r", ""])

    def test_final_newline(self):
        self.assertTrue(self.check_bytes(b"\n").final_newline)

    def test_no_final_newline(self):
        self.assertFalse(self.check_bytes(SOURCE.encode()).final_newline)

    def test_blank(self):
        doc = self.check_bytes(b"\n \n\n")
        self.assertEqual([r.identity.kind for r in doc.records], ["blank"] * 3)

    def test_annotations(self):
        self.assertEqual(self.check_bytes(b" ; note").records[0].identity.kind, "annotation")

    def test_aegisub(self):
        self.assertFalse(self.codes("[Aegisub Project Garbage]\nScroll Position: 20\n"))

    def test_unknown_section(self):
        self.assertEqual(self.codes("[Future]\nDialogue: opaque"), ["opaque_section"])

    def test_reordered_fields(self):
        r = self.check_bytes(SOURCE.encode()).records[-1]
        self.assertEqual((r.field("layer"), r.field("marginl"), r.field("actor")), ("02", "001", "A"))

    def test_commas_and_inline_comments(self):
        r = self.check_bytes((SOURCE + "{annotation}").encode()).records[-1]
        self.assertEqual(r.field("text"), r"{\pos(1,2)}Gate, A{annotation}")

    def test_comment_event(self):
        doc = self.check_bytes((SOURCE + "\n" + ROW.replace("Dialogue", "Comment")).encode())
        self.assertEqual(doc.records[-1].identity.kind, "comment")
        self.assertEqual(doc.records[-1].identity.ordinal, 2)

    def test_zero_duration(self):
        self.assertTrue(self.check_bytes(SOURCE.encode()).records[-1].zero_duration)

    def test_script_info(self):
        self.assertFalse(self.codes("[Script Info]\nVendor Option: X: Y\n"))

    def test_style_encoding(self):
        r = self.check_bytes(STYLES.encode()).records[-1]
        self.assertEqual((r.identity.style_name, r.field("encoding"), r.field("custom")), ("Label", "128", " x"))

    def test_duplicate_style(self):
        self.assertIn("duplicate_style", self.codes(STYLES + "Style: Sans,LABEL,0,y"))

    def test_missing_style(self):
        self.assertIn("missing_style", self.codes(EVENTS + ROW))

    def test_malformed(self):
        for bad in ("Dialogue: short", ROW.replace("0:00:01.00", "bad"), ROW.replace("001", "x")):
            self.assertIn("malformed", self.codes(STYLES + EVENTS + bad))

    def test_ambiguous_format(self):
        for fmt in ("Start,End,Text,Style", "Start,End,Style,Style,Text", "Name,Actor,Style,Start,End,Text"):
            self.assertIn("ambiguous_format", self.codes("[Events]\nFormat: " + fmt))

    def test_unsupported_encoding(self):
        for data in (b"\xff", b"\x00a", SOURCE.encode("utf-32")):
            with self.assertRaises(UnsupportedEncoding):
                parse_document(data)

    def test_identity(self):
        a, b = self.check_bytes((SOURCE + "\n" + ROW + "\n").encode()).records[-2:]
        self.assertNotEqual(a.identity, b.identity)
        self.assertEqual(a.identity.fingerprint, b.identity.fingerprint)

    def test_determinism(self):
        d = self.check_bytes(SOURCE.encode())
        self.assertEqual(d, parse_document(d.reconstruct()))

    def test_digest(self):
        d = self.check_bytes(SOURCE.encode())
        self.assertEqual(d.digest, hashlib.sha256(SOURCE.encode()).hexdigest())
        self.assertTrue(all(r.identity.document == d.digest for r in d.records))

    def test_phase2_members(self):
        row = ROW.replace("Label", "Sign").replace("01.00", "02.00", 1)
        text = STYLES.replace("Label", "Sign") + EVENTS + row + "\n" + row
        track = parse_ass(text, source="synthetic", language="en")
        ids = parse_document(text.encode()).phase2_identities(track)
        moment, = analyse(track).tracks[0].moments
        self.assertEqual([ids[e.line].ordinal for e in moment.events], [1, 2])
        with self.assertRaises(ValueError):
            parse_document(SOURCE.encode()).phase2_identities(track)

    def test_no_output(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "input.ass"
            path.write_bytes(SOURCE.encode())
            self.check_bytes(path.read_bytes())
            self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertEqual(path.read_bytes(), SOURCE.encode())

    def test_opaque_vector(self):
        text = SOURCE.replace(r"\pos(1,2)", r"\p1\clip()")
        self.assertEqual(self.codes(text), ["empty_clip"])

    def test_opaque_line(self):
        self.assertEqual(self.codes("[Events]\nnot understood"), ["opaque_record"])
