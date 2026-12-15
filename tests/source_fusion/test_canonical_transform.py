"""Synthetic ASS candidate contracts. Only in-memory documents are used."""
import codecs
from dataclasses import replace
from hashlib import sha256
import unittest
from unittest.mock import patch

from kurina.source_fusion.ass import EVENT_FORMAT, STYLE_FORMAT, parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_models import State
from kurina.source_fusion.canonical_plan import plan_document
from kurina.source_fusion.canonical_transform import CandidateError, transform
from kurina.source_fusion.semantics import analyse
from .test_canonical_plan import cue, style


def source(rows=cue(), styles=style()):
    return f"[V4+ Styles]\nFormat: {STYLE_FORMAT}\n{styles}[Events]\nFormat: {EVENT_FORMAT}\n{rows}"


def prepare(text, encoding="utf-8", bom=b""):
    doc = parse_document(bom + text.encode(encoding))
    track = parse_ass(text, source="synthetic", language="en")
    return doc, plan_document(doc, analyse(track).tracks[0])


def candidate(text):
    return transform(*prepare(text)).candidate


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.doc, self.plan = prepare(source())
        self.alias = self.plan.aliases[0].alias
        self.result = transform(self.doc, self.plan)

    def test_insert_after_last_style(self):
        self.assertEqual(self.result.candidate.decode().splitlines()[3], style(self.alias).rstrip())

    def test_event_reference(self):
        self.assertTrue(self.result.candidate.endswith(cue(self.alias).encode()))

    def test_original_style(self):
        self.assertIn(style().encode(), self.result.candidate)

    def test_two_roles(self):
        result = transform(*prepare(source(cue()+cue(text="Bankai!"))))
        self.assertEqual((result.aliases_inserted, result.references_changed), (2, 2))

    def test_two_variants(self):
        text = source(cue("Sign")+cue("Label"), style("Sign")+style("Label", "Serif"))
        data = candidate(text)
        self.assertEqual(data.count(b"Style: KRN.Extra."), 2)
        self.assertIn(b",Serif,", data)

    def test_reordered_styles(self):
        text = source().replace("Name, Fontname", "Fontname, Name").replace("Default,Mono", "Mono,Default")
        doc, plan = prepare(text)
        self.assertIn("Style: Mono,"+plan.aliases[0].alias+",24,", transform(doc, plan).candidate.decode())

    def test_reordered_events(self):
        text = source().replace("Style, Name", "Name, Style").replace(",Default,,", ",Actor, Default ,")
        self.assertIn(",Actor, "+self.alias+" ,0,0,0,,", candidate(text).decode())

    def check_encoding(self, encoding, bom):
        text = source(cue(text="星, café."))
        doc, plan = prepare(text, encoding, bom)
        expected = source(cue(self.alias, "星, café."), style()+style(self.alias))
        self.assertEqual(transform(doc, plan).candidate, bom+expected.encode(encoding))

    def test_utf8(self):
        self.check_encoding("utf-8", b"")

    def test_utf8_bom(self):
        self.check_encoding("utf-8", codecs.BOM_UTF8)

    def test_utf16_le(self):
        self.check_encoding("utf-16-le", codecs.BOM_UTF16_LE)

    def test_utf16_be(self):
        self.check_encoding("utf-16-be", codecs.BOM_UTF16_BE)

    def test_crlf(self):
        self.assertEqual(candidate(source().replace("\n", "\r\n")), self.result.candidate.replace(b"\n", b"\r\n"))

    def test_lf(self):
        self.assertNotIn(b"\r", self.result.candidate)

    def test_mixed(self):
        text = source().replace(style(), style().rstrip()+"\r\n")
        self.assertEqual(candidate(text).count(b"\r\n"), 2)
        self.assertTrue(candidate(text).endswith(cue(self.alias).encode()))

    def test_final_newline(self):
        self.assertTrue(self.result.candidate.endswith(b"\n"))
        self.assertEqual(candidate(source().rstrip()), self.result.candidate.rstrip())

    def test_annotation(self):
        self.assertIn(b"; preserved  \n", candidate(source("; preserved  \n"+cue())))

    def test_blank_lines(self):
        self.assertIn(b"\n \n\n", candidate(source(" \n\n"+cue())))

    def test_opaque_section(self):
        text = source()+"[Vendor]\nopaque\n"
        self.assertEqual(candidate(text), text.encode())

    def test_aegisub(self):
        metadata = "[Aegisub Project Garbage]\nScroll Position: 9\n"
        self.assertEqual(candidate(metadata+source()), metadata.encode()+self.result.candidate)

    def test_review(self):
        row = cue("Odd", "??")
        doc, plan = prepare(source(cue()+row, style()+style("Odd")))
        self.assertEqual(plan.events[-1].state, State.REVIEW_REQUIRED)
        self.assertTrue(transform(doc, plan).candidate.endswith(row.encode()))

    def test_blocked(self):
        row = cue(text=r"{\p1\clip()}m 0 0 l 1 1")
        self.assertTrue(candidate(source(cue()+row)).endswith(row.encode()))

    def test_comment_event(self):
        row = cue().replace("Dialogue:", "Comment:")
        self.assertTrue(candidate(source(cue()+row)).endswith(row.encode()))

    def test_zero_duration(self):
        row = cue().replace("01.00", "00.00")
        self.assertTrue(candidate(source(cue()+row)).endswith(row.encode()))

    def test_named_reset(self):
        row = cue(text=r"{\rOther\blur1}A")
        data = candidate(source(row, style()+style("Other")))
        self.assertIn(style("Other").encode(), data)
        self.assertIn(rb"{\rOther\blur1}A", data)

    def test_bare_reset(self):
        self.assertIn(rb"{\r}A", candidate(source(cue(text=r"{\r}A"))))

    def test_reset_capture(self):
        doc, plan = prepare(source(cue()+cue(text="{\\r"+self.alias+"}A")))
        with self.assertRaises(CandidateError):
            transform(doc, plan)

    def test_unresolved_reset_unchanged(self):
        row = cue(text=r"{\rMissing}Text")
        self.assertEqual(candidate(source(row)), source(row).encode())

    def test_namespace_collision(self):
        with self.assertRaises(CandidateError):
            candidate(source(styles=style()+style(self.alias.lower())))

    def test_stale_digest(self):
        with self.assertRaises(CandidateError):
            transform(parse_document(self.doc.reconstruct()+b"\n"), self.plan)

    def test_wrong_version(self):
        with self.assertRaises(CandidateError):
            transform(self.doc, replace(self.plan, version="unknown"))

    def test_style_identity(self):
        s, = self.plan.styles
        with self.assertRaises(CandidateError):
            transform(self.doc, replace(self.plan, styles=(replace(s, identity=replace(s.identity, line=99)),)))

    def test_event_identity(self):
        e, = self.plan.events
        with self.assertRaises(CandidateError):
            transform(self.doc, replace(self.plan, events=(replace(e, identity=replace(e.identity, ordinal=2)),)))

    def test_missing_alias(self):
        with self.assertRaises(CandidateError):
            transform(self.doc, replace(self.plan, aliases=()))

    def test_duplicate_alias(self):
        with self.assertRaises(CandidateError):
            transform(self.doc, replace(self.plan, aliases=self.plan.aliases*2))

    def test_single_clone(self):
        self.assertEqual(candidate(source(cue()*3)).count(style(self.alias).encode()), 1)

    def test_idempotence(self):
        doc = parse_document(self.result.candidate)
        replay = transform(doc, self.plan, original=self.doc)
        self.assertTrue(replay.replayed)
        self.assertEqual(replay.candidate, self.result.candidate)
        self.assertEqual(replay.differences, self.result.differences)
        self.assertEqual(transform(self.doc, self.plan), self.result)

    def test_replay_needs_original(self):
        with self.assertRaises(CandidateError):
            transform(parse_document(self.result.candidate), self.plan)

    def test_user_namespace(self):
        user = style("KRN.Extra.V_123.S1")
        data = candidate(source(styles=style()+user))
        self.assertEqual(data.count(user.encode()), 1)
        self.assertIn(style(self.alias).encode(), data)

    def test_no_io(self):
        with patch("builtins.open", side_effect=AssertionError), patch("io.open", side_effect=AssertionError):
            transform(self.doc, self.plan)

    def test_source_unchanged(self):
        self.assertEqual(self.doc, parse_document(source().encode()))

    def test_plan_unchanged(self):
        self.assertEqual(self.plan, prepare(source())[1])

    def test_permitted_differences(self):
        self.assertEqual([(d.source.line, d.candidate_line, d.column) for d in self.result.differences],
                         [(3, 4, "Name"), (6, 7, "Style")])
        self.assertEqual(self.result.unchanged_records, 5)

    def test_candidate_reparse(self):
        d = parse_document(self.result.candidate)
        self.assertFalse(d.diagnostics)
        self.assertEqual(d.digest, sha256(self.result.candidate).hexdigest())

    def test_event_order(self):
        rows = cue(text="Late.").replace("00.00", "00.50")+cue(text="Early.")
        data = candidate(source(rows))
        self.assertTrue(data.endswith(rows.replace(",Default,", ","+self.alias+",").encode()))

    def test_override_lexical_preservation(self):
        text = r"{\an8\move(1,2,3,4)\fad(10,20)\t(0,20,\alpha&H10&)\kf30}Hi, there"
        doc, plan = prepare(source(cue("OP Romaji", text), style("OP Romaji")))
        alias = plan.events[0].planned_name
        self.assertTrue(alias.startswith("KRN.OP.Romaji."))
        self.assertTrue(transform(doc, plan).candidate.endswith(cue(alias, text).encode()))

    def test_karaoke_without_region(self):
        text = source(cue(text=r"{\kf30}Hi, there"))
        doc, plan = prepare(text)
        self.assertEqual(plan.events[0].state, State.REVIEW_REQUIRED)
        self.assertEqual(transform(doc, plan).candidate, text.encode())

    def test_reject_unexpected_differences(self):
        for old, new in ((b"Hello", b"Other"), (b",Mono,", b",Sans,"), (b"01.00", b"01.01"),
                         (b"Dialogue:", b"Dialogue: "), (b"[Events]", b";note\n[Events]")):
            altered = self.result.candidate.replace(old, new)
            with self.subTest(old=old), self.assertRaises(CandidateError):
                transform(parse_document(altered), self.plan, original=self.doc)

    def test_missing_section(self):
        d = parse_document(b"[Events]\n")
        with self.assertRaises(CandidateError):
            transform(d, plan_document(d, None))

    def test_ambiguous_format(self):
        d = parse_document(b"[V4+ Styles]\nFormat: Name,Name\nStyle: A,A\n")
        with self.assertRaises(CandidateError):
            transform(d, plan_document(d, None))
