"""Synthetic documents only. No private fixtures required."""
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kurina.domain.inference import Confidence
from kurina.source_fusion.ass import EVENT_FORMAT, STYLE_FORMAT, parse_ass
from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.canonical_models import State
from kurina.source_fusion.canonical_plan import _tokens, plan_document
from kurina.source_fusion.semantics import Role, analyse


def style(name="Default", font="Mono"):
    return (f"Style: {name},{font},24,&H00FFFFFF,&H00000000,&H00000000,&H00000000,"
            "0,0,0,0,100,100,0,0,1,2,0,2,10,10,20,1\n")


def cue(name="Default", text="Hello there."):
    return f"Dialogue: 0,0:00:00.00,0:00:01.00,{name},,0,0,0,,{text}\n"


def inputs(rows=cue(), styles=style(), source="one"):
    text = f"[V4+ Styles]\nFormat: {STYLE_FORMAT}\n{styles}[Events]\nFormat: {EVENT_FORMAT}\n{rows}"
    return parse_document(text.encode()), analyse(parse_ass(text, source=source, language="en")).tracks[0]


def plan(*args, **kwargs):
    return plan_document(*inputs(*args, **kwargs))


class CanonicalPlanTests(unittest.TestCase):
    def test_primary(self):
        p = plan()
        self.assertEqual(p.events[0].state, State.ELIGIBLE)
        self.assertTrue(p.events[0].planned_name.startswith("KRN.Dialogue.Primary.V_"))
        self.assertEqual(p.events[0].identity.document, p.digest)

    def test_extra_variants(self):
        p = plan(cue("Sign") + cue("Label"), style("Sign") + style("Label", "Serif"))
        self.assertEqual({a.role for a in p.aliases}, {Role.EXTRA})
        self.assertEqual(len({a.source.variant.digest for a in p.aliases}), 2)

    def test_shared_style(self):
        a, b = plan(cue() + cue(text="Note: detail")).events
        self.assertEqual(a.source, b.source)
        self.assertNotEqual(a.planned_name, b.planned_name)

    def test_special_primary(self):
        a, b = plan(cue() + cue(text="Bankai!")).events
        self.assertEqual((a.mapping.role, b.mapping.role), (Role.PRIMARY, Role.SPECIAL))
        self.assertEqual(a.source.variant, b.source.variant)

    def test_secondary_extra(self):
        p = plan(cue("Secondary") + cue("Secondary", "Note: detail"), style("Secondary"))
        self.assertEqual({a.role for a in p.aliases}, {Role.SECONDARY, Role.EXTRA})
        self.assertEqual(len({a.source.variant for a in p.aliases}), 1)

    def test_digest(self):
        v = plan().styles[0].variant
        self.assertEqual(len(v.digest), 64)
        self.assertEqual(v, plan().styles[0].variant)

    def test_excludes_name(self):
        self.assertNotIn("Name", dict(plan().styles[0].variant.fields))

    def test_equal_appearance(self):
        self.assertEqual(plan().styles[0].variant, plan(cue("Main"), style("Main")).styles[0].variant)

    def test_matching_definitions_stay_distinct(self):
        p = plan(cue("Sign") + cue("Label"), style("Sign") + style("Label"))
        self.assertEqual(len(p.aliases), 2)
        self.assertNotEqual(p.styles[0].identity, p.styles[1].identity)
        self.assertEqual(p.styles[0].variant, p.styles[1].variant)

    def test_preserve_lexical_values(self):
        other = plan(styles=style().replace(",24,", ",24.0,"))
        self.assertNotEqual(plan().styles[0].variant.digest, other.styles[0].variant.digest)

    def test_path_independent(self):
        self.assertEqual(plan(source="one").aliases, plan(source="two").aliases)

    def test_short_collision(self):
        a, b = "a"*64, "a"*63+"b"
        self.assertEqual(_tokens({a, b}), {a: a, b: b})

    def test_existing_namespace(self):
        name = plan().aliases[0].alias.lower()
        p = plan(styles=style() + style(name))
        self.assertFalse(p.aliases)
        self.assertEqual(p.events[0].state, State.BLOCKED)
        self.assertEqual(p.diagnostics[0].code, "namespace_collision")

    def test_unrelated_user_namespace_retained(self):
        p = plan(styles=style() + style("KRN.Custom"))
        self.assertEqual(p.styles[1].identity.style_name, "KRN.Custom")
        self.assertEqual(len(p.aliases), 1)

    def test_unknown(self):
        e, = plan(cue("Other", "??"), style("Other")).events
        self.assertEqual(e.evidence.role, Role.UNKNOWN)
        self.assertEqual(e.planned_name, "Other")
        self.assertIsNone(e.mapping)

    def test_low_confidence(self):
        d, a = inputs()
        weak = replace(a.moments[0], confidence=Confidence.LOW)
        e, = plan_document(d, replace(a, moments=(weak,))).events
        self.assertEqual(e.state, State.REVIEW_REQUIRED)
        self.assertIsNone(e.mapping)

    def test_missing_style(self):
        self.assertEqual(plan(cue("Missing")).events[0].state, State.BLOCKED)

    def test_duplicate_style(self):
        self.assertEqual(plan(styles=style()+style("default")).events[0].state, State.BLOCKED)

    def test_bare_reset(self):
        e, = plan(cue(text=r"{\r}Again")).events
        self.assertIsNone(e.resets[0].name)
        self.assertEqual(e.resets[0].target, e.source.identity)
        self.assertEqual(e.state, State.ELIGIBLE)

    def test_named_reset(self):
        p = plan(cue(text=r"{\rOther\blur1}A{\r}B"), style()+style("Other"))
        e, = p.events
        self.assertEqual([r.target for r in e.resets], [p.styles[1].identity, p.styles[0].identity])
        self.assertEqual(e.state, State.ELIGIBLE)

    def test_missing_reset(self):
        e, = plan(cue(text=r"{\rMissing}A")).events
        self.assertEqual(e.state, State.BLOCKED)
        self.assertIsNone(e.resets[0].target)

    def test_alias_cannot_capture_reset(self):
        name = plan().aliases[0].alias
        self.assertFalse(plan(cue()+cue(text=r"{\r"+name+"}x")).aliases)

    def test_opaque_clip(self):
        p = plan(cue(text=r"{\clip()}A") + cue())
        self.assertEqual([e.state for e in p.events], [State.BLOCKED, State.ELIGIBLE])
        self.assertEqual(p.events[0].issues[0].code, "empty_clip")

    def test_source_order_independent_of_moment_order(self):
        d, a = inputs(cue()+cue(text="Note: detail"))
        self.assertEqual(plan_document(d, a), plan_document(d, replace(a, moments=a.moments[::-1])))

    def test_alias_names_independent_of_event_order(self):
        first, second = cue(), cue(text="Bankai!")
        self.assertEqual([x.alias for x in plan(first+second).aliases],
                         [x.alias for x in plan(second+first).aliases])

    def test_repeatable(self):
        self.assertEqual(plan(), plan())

    def test_no_bytes(self):
        def check(value):
            self.assertNotIsInstance(value, (bytes, bytearray))
            if is_dataclass(value):
                for f in fields(value):
                    check(getattr(value, f.name))
            elif isinstance(value, tuple):
                for item in value:
                    check(item)
        check(plan())

    def test_no_output(self):
        with TemporaryDirectory() as folder:
            plan(source=str(Path(folder) / "source.ass"))
            self.assertFalse(list(Path(folder).iterdir()))

    def test_evidence_preserved(self):
        d, a = inputs()
        self.assertIs(plan_document(d, a).events[0].evidence, a.moments[0])
        self.assertEqual(a, inputs()[1])

    def test_document_unchanged(self):
        d, a = inputs()
        p = plan_document(d, a)
        self.assertEqual(d, inputs()[0])
        with self.assertRaises(FrozenInstanceError):
            p.version = "changed"

    def test_comment(self):
        p = plan(cue().replace("Dialogue:", "Comment:"))
        self.assertEqual(p.counts[State.UNCHANGED], 1)
        self.assertFalse(p.aliases)

    def test_bad_style(self):
        self.assertEqual(plan(styles=style(font="")).events[0].state, State.BLOCKED)

    def test_incomplete_evidence(self):
        d, a = inputs()
        for moments in ((), a.moments*2):
            self.assertEqual(plan_document(d, replace(a, moments=moments)).events[0].state, State.BLOCKED)

    def test_mismatched_analysis(self):
        d, _ = inputs()
        _, other = inputs(cue(text="Different words."))
        self.assertEqual(plan_document(d, other).events[0].state, State.BLOCKED)

    def test_missing_analysis(self):
        d, _ = inputs()
        self.assertEqual(plan_document(d, None).events[0].state, State.REVIEW_REQUIRED)

    def test_malformed_layout(self):
        doc = parse_document(b"[Events]\nFormat: Style,Style,Text\nDialogue: A,B,C")
        p = plan_document(doc, None)
        self.assertEqual(p.events[0].state, State.BLOCKED)
        self.assertIn("ambiguous_format", {d.code for d in p.diagnostics})

    def test_unknown_section_is_not_clearance(self):
        d, a = inputs()
        doc = parse_document(d.reconstruct() + b"[Vendor]\nOpaque\n")
        self.assertEqual(plan_document(doc, a).events[0].state, State.BLOCKED)

    def test_malformed_override(self):
        self.assertEqual(plan(cue(text=r"{\rMissing")).events[0].state, State.BLOCKED)

    def test_unsupported_visual_field(self):
        d, a = inputs()
        data = d.reconstruct().replace(b"Encoding\n", b"Encoding,Vendor\n").replace(b",1\n[Events]", b",1,X\n[Events]")
        doc = parse_document(data)
        track = parse_ass(data.decode(), source="one", language="en")
        p = plan_document(doc, analyse(track).tracks[0])
        self.assertEqual(p.events[0].state, State.BLOCKED)
        self.assertIn("unsupported_style", {i.code for i in p.diagnostics})
