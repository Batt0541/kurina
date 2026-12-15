"""Invented ASS fragments, independent of private calibration material."""
from dataclasses import FrozenInstanceError
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kurina.domain.inference import Confidence
from kurina.source_fusion.ass import parse_ass, read_ass
from kurina.source_fusion.semantics import Role, analyse


HEADER = """[Script Info]
PlayResX: 1280
PlayResY: 720
[V4+ Styles]
Format: Name, Fontname, Alignment, MarginV
Style: Default,Test Sans,2,20
Style: Default top,Test Sans,8,40
[Events]
Format: Layer, Start, End, Style, Actor, MarginL, MarginR, MarginV, Effect, Text
"""


def cue(style, text, start=0, end=100, actor="", layer=0):
    def time(t):
        return f"0:00:{t//100:02d}.{t%100:02d}"
    return f"Dialogue: {layer},{time(start)},{time(end)},{style},{actor},10,0,20,,{text}\n"


def track(*rows, language="en", source=None):
    return parse_ass(HEADER + "".join(rows), source=source or language, language=language)


def moments(*rows):
    return analyse(track(*rows)).tracks[0].moments


class AssEvidenceTests(unittest.TestCase):
    def test_authored_event_is_preserved(self):
        text = r"{\an8\pos(12,30)\bord3}A, B\NC"
        row = cue("Default", text, 25, 150, "Sam", 3)
        t = track(row)
        e, = t.events
        self.assertEqual(e.text, text)
        self.assertEqual(e.raw, row.rstrip())
        self.assertEqual(e.visible, "A, B C")
        self.assertEqual((e.layer, e.actor, e.margins), (3, "Sam", (10, 0, 20)))
        self.assertEqual((e.start_ms, e.end_ms), (250, 1500))
        self.assertEqual(e.position, (12, 30))
        self.assertEqual(t.alignment(e), 8)
        self.assertEqual(dict(t.script_info)["playresy"], "720")
        self.assertEqual(dict(t.styles[0])["fontname"], "Test Sans")
        self.assertIs(analyse(t).tracks[0].moments[0].events[0], e)
        with self.assertRaises(FrozenInstanceError):
            e.style = "Changed"

    def test_reordered_fields_and_comments(self):
        t = track("Format: Style, End, Start, Name, Text\nComment: ignore\n"
                  "Dialogue: Default,0:00:02.03,0:00:00.01,N,Left, right")
        self.assertEqual(t.events[0].actor, "N")
        self.assertEqual(t.events[0].text, "Left, right")

    def test_reversed_timing_rejected(self):
        with self.assertRaisesRegex(ValueError, "Line"):
            track(cue("Default", "Oops", 200, 100))

    def test_zero_duration_preserved_and_flagged(self):
        record, = moments(cue("OP Romanji", "a", 30, 30))
        self.assertTrue(record.review)
        self.assertEqual(record.start, record.end)

    def test_read_only_repeatable_no_outputs(self):
        with TemporaryDirectory() as directory:
            p = Path(directory) / "dialogue.ass"
            for encoding in ("utf-8-sig", "utf-16"):
                content = (HEADER + cue("Default", "Ready?")).encode(encoding)
                p.write_bytes(content)
                before = p.stat().st_mtime_ns
                first = analyse(read_ass(p, language="en"))
                self.assertEqual(first, analyse(read_ass(p, language="en")))
                self.assertEqual(p.read_bytes(), content)
                self.assertEqual(p.stat().st_mtime_ns, before)
                self.assertEqual(list(p.parent.iterdir()), [p])


class ClassificationTests(unittest.TestCase):
    def test_primary_dialogue_and_label_independence(self):
        t = track(cue("Default", "Good morning."), source="[Forced]")
        a, = analyse(t).tracks
        self.assertEqual(a.track_role, "DIALOGUE-ONLY")
        self.assertEqual(a.moments[0].role, Role.PRIMARY)

    def test_concurrent_sibling(self):
        main, alt = moments(cue("Default", "Listen."), cue("Default top", "Over here!", 20))
        self.assertEqual(main.role, Role.PRIMARY)
        self.assertEqual(alt.role, Role.SECONDARY)
        self.assertEqual(alt.overlaps, (main.events[0].line,))

    def test_top_position_alone_is_not_secondary(self):
        m, = moments(cue("Default", r"{\an8}Hello!"))
        self.assertEqual(m.role, Role.PRIMARY)

    def test_top_sibling_and_note_can_share_style(self):
        ms = moments(cue("Default", "Hello."), cue("Default top", "Come back!"),
                     cue("Default top", "Note: cielo means sky in Spanish.", 120, 200))
        self.assertEqual([m.role for m in ms], [Role.PRIMARY, Role.SECONDARY, Role.EXTRA])
        self.assertIn("Info/Translation", ms[-1].reasons)

    def test_explanation_is_speech(self):
        for text in ("This means we can leave.", "In other words, we won!"):
            self.assertEqual(moments(cue("Default", text))[0].role, Role.PRIMARY)

    def test_authored_technique(self):
        self.assertEqual(moments(cue("Spell", "Moon Shield!"))[0].role, Role.SPECIAL)

    def test_style_alone_does_not_make_special(self):
        for style in ("Attack", "Default"):
            m, = moments(cue(style, r"{\bord6\frz45}It was just a normal day."))
            self.assertNotEqual(m.role, Role.SPECIAL)

    def test_unresolved_text(self):
        m, = moments(cue("Style17", "x"))
        self.assertEqual(m.role, Role.UNKNOWN)
        self.assertTrue(m.review)

    def test_labels_remain_distinct(self):
        ms = moments(cue("Sign", r"{\pos(50,20)}EXIT"), cue("Sign", r"{\pos(350,20)}EXIT"))
        self.assertEqual([m.role for m in ms], [Role.EXTRA, Role.EXTRA])

    def test_layered_caption_is_not_speech(self):
        a, = analyse(track(cue("Title", r"{\blur2}A new day."),
                           cue("Title", r"{\blur4}A new day.", layer=1))).tracks
        self.assertEqual(a.track_role, "SIGNS / SONGS")
        self.assertEqual(len(a.moments[0].events), 2)

    def test_seven_jitter_records_one_object(self):
        m, = moments(*(cue("Sign", rf"{{\pos(30,{y})}}North", i*5, i*5+5)
                       for i, y in enumerate((5, 40, 4, 33, 7, 25, 11))))
        self.assertEqual(len(m.events), 7)
        self.assertEqual(m.role, Role.EXTRA)

    def test_animated_technique_fragments_keep_provenance(self):
        m, = moments(cue("Spell", "Ice Wall!"), cue("Spell", "Ice", 10), cue("Spell", "Wall", 30))
        self.assertEqual(m.role, Role.SPECIAL)
        self.assertEqual(len(m.events), 3)
        self.assertFalse(m.overlaps)

    def test_all_six_lyric_layers(self):
        for region in ("OP", "ED"):
            ms = moments(cue(f"{region} Romaji", r"{\k20}yume"),
                         cue(f"{region} Kanji", "夢"), cue(f"{region} Translation", "Dream"))
            self.assertEqual([m.role.value for m in ms],
                             [f"KRN.{region}.{layer}" for layer in ("Romaji", "Kanji", "Translation")])
            self.assertTrue(all(m.song_region == region for m in ms))

    def test_script_overrides_layer_hint(self):
        m, = moments(cue("Opening Romaji", r"{\k30}空"))
        self.assertEqual(m.role, Role.OP_KANJI)

    def test_song_name_alone_does_not_prove_lyrics(self):
        self.assertTrue(moments(cue("ED Translation", "Can you hear me?"))[0].review)

    def test_unknown_lyric_layer(self):
        m, = moments(cue("OP", r"{\k10}La"))
        self.assertTrue(m.review)
        self.assertEqual(m.song_region, "OP")


class ReconciliationTests(unittest.TestCase):
    def test_special_transfer_preserves_target_and_explanation(self):
        fr = track(cue("Attaque", "Mur de glace !"), language="fr")
        en = track(cue("Default", "Ice Wall!"), cue("Default", "This means danger!", 95, 250))
        episode = analyse(fr, en)
        promoted, other = episode.tracks[1].moments
        self.assertEqual(promoted.role, Role.SPECIAL)
        self.assertTrue(promoted.transferred)
        self.assertEqual(promoted.corroboration[0].language, "fr")
        self.assertEqual(promoted.events, (en.events[0],))
        self.assertEqual(other.role, Role.PRIMARY)
        self.assertEqual(episode.evidence_sources(Role.SPECIAL), ("fr",))
        self.assertEqual(analyse(en, fr).tracks[0], episode.tracks[1])

    def test_no_language_preference(self):
        en = track(cue("Technique", "Ice Wall!"))
        fr = track(cue("Default", "Mur de glace !"), language="fr")
        self.assertTrue(analyse(en, fr).tracks[1].moments[0].transferred)

    def test_secondary_corroboration_requires_local_support(self):
        en = track(cue("Secondary", "Wait!"))
        fr = track(cue("Default top", "Attends !"), cue("Default top", "Vite !", 100, 200),
                   cue("Default", "Un.", 200, 300), cue("Default", "Deux.", 300, 400), language="fr")
        self.assertEqual(analyse(fr).tracks[0].moments[0].confidence, Confidence.MEDIUM)
        first = analyse(en, fr).tracks[1].moments[0]
        self.assertEqual(first.role, Role.SECONDARY)
        self.assertEqual(first.confidence, Confidence.HIGH)
        self.assertEqual(first.corroboration[0].source, "en")
        plain = track(cue("Default", "Vite !"), language="fr")
        self.assertEqual(analyse(en, plain).tracks[1].moments[0].role, Role.PRIMARY)

    def test_conflicting_sources_require_review(self):
        result = analyse(track(cue("Spell", "Stone!")), track(cue("Secondary", "Vite!"), language="fr"),
                         track(cue("Default", "Stein!"), language="de"))
        self.assertTrue(result.tracks[-1].moments[0].review)

    def test_reject_duplicate_track_ids(self):
        with self.assertRaises(ValueError):
            analyse(track(), track())

    def test_timing_alone_cannot_promote_an_explanation(self):
        en = track(cue("Default", "In other words, we failed!"))
        fr = track(cue("Attaque", "Mur de glace !"), language="fr")
        self.assertEqual(analyse(en, fr).tracks[0].moments[0].role, Role.PRIMARY)

    def test_unknown_language_and_same_language_cannot_teach(self):
        target = track(cue("Default", "Snow Shield!"))
        for language in ("und", "en"):
            other = track(cue("Spell", "Snow Shield!"), source="other", language=language)
            self.assertFalse(analyse(target, other).tracks[0].moments[0].transferred)

    def test_aligned_speech_cannot_overwrite_a_sign(self):
        target = track(cue("Sign", "Danger!"))
        other = track(cue("Spell", "Tempête !"), language="fr")
        self.assertEqual(analyse(target, other).tracks[0].moments[0].role, Role.EXTRA)

    def test_concurrent_override_with_shared_style(self):
        first, second = moments(cue("Default", "I am here.", actor="Ed"),
                                cue("Default", r"{\an8}Me too!", actor="Lee"))
        self.assertEqual(first.role, Role.PRIMARY)
        self.assertEqual(second.role, Role.SECONDARY)

    def test_paired_speakers_are_not_a_dedicated_visual_lane(self):
        combined = track(cue("Default", r"- Oui.\N- Non."), language="fr")
        separate = track(cue("Secondary", "Yes!"))
        episode = analyse(combined, separate)
        paired, = episode.tracks[0].moments
        self.assertTrue(paired.shared_speaker_cue)
        self.assertEqual(paired.role, Role.SECONDARY)
        self.assertEqual(episode.evidence_sources(Role.SECONDARY)[0], "en")

    def test_name_list_needs_corroborating_content(self):
        teacher = track(cue("Spell", "Luna, Nova!"), language="fr")
        call = track(cue("Default", "Lune, Nova..."))
        other = track(cue("Default", "Rain, Snow..."))
        self.assertTrue(analyse(teacher, call).tracks[1].moments[0].transferred)
        self.assertFalse(analyse(teacher, other).tracks[1].moments[0].transferred)


class GraphicalObjectTests(unittest.TestCase):
    def test_layered_caption_without_style_hint(self):
        rows = [cue("Opaque", rf"{{\pos(45,70)\fad(100,50){effect}}}Beyond the gate.")
                for effect in (r"\blur6", r"\be3", r"\bord0\blur1")]
        m, = moments(*rows)
        self.assertEqual(m.role, Role.EXTRA)
        self.assertEqual([e.raw for e in m.events], [row.rstrip() for row in rows])

    def test_ordinary_repetitions_stay_primary(self):
        rows = [cue("Default", rf"{{\pos(45,70)\fad(100,50)\blur{i}}}Wait for me.", i*50, i*50+50)
                for i in range(3)]
        self.assertEqual([m.role for m in moments(*rows)], [Role.PRIMARY] * 3)

    def test_simultaneous_signs_and_different_regions_stay_separate(self):
        ms = moments(cue("Sign", r"{\pos(10,30)}A", 0, 10),
                     cue("Sign", r"{\pos(80,30)}A", 0, 10),
                     cue("Sign", r"{\pos(20,30)}AB", 10, 30))
        self.assertEqual(len(ms), 3)

    def test_progressive_reveal(self):
        m, = moments(*(cue("Sign", r"{\pos(10,30)}" + text, i*10, i*10+10)
                       for i, text in enumerate(("A", "AB", "ABC"))))
        self.assertEqual([e.visible for e in m.events], ["A", "AB", "ABC"])

    def test_interleaved_layers_preserve_external_overlaps(self):
        a, b = moments(cue("Sign", r"{\pos(10,30)\blur3}A"),
                       cue("Sign", r"{\pos(80,30)}B"),
                       cue("Sign", r"{\pos(10,30)\bord0}A"))
        self.assertEqual(a.overlaps, (b.events[0].line,))
        self.assertEqual(b.overlaps, tuple(e.line for e in a.events))
        self.assertEqual(len(a.events), 2)

    def test_motion_connects_at_both_ends(self):
        m, = moments(cue("Sign", r"{\move(0,30,10,30)}A", 0, 10),
                     cue("Sign", r"{\pos(10,30)}A", 10, 90),
                     cue("Sign", r"{\move(10,30,80,30)}A", 90, 100))
        self.assertEqual(len(m.events), 3)

    def test_disconnected_motion_keeps_original_events(self):
        t = track(cue("Sign", r"{\move(0,30,100,30)}A", 0, 10),
                  cue("Sign", r"{\pos(0,30)}A", 10, 90))
        a, b = analyse(t).tracks[0].moments
        self.assertEqual(a.events + b.events, t.events)

    def test_deterministic_interleaved_reveal(self):
        t = track(cue("Sign", r"{\pos(10,30)}A", 0, 10),
                  cue("Sign", r"{\pos(80,30)}B", 0, 10),
                  cue("Sign", r"{\pos(10,30)}ABC", 10, 50))
        result = analyse(t)
        self.assertEqual(result, analyse(t))
        self.assertEqual(result.tracks[0].moments[0].events, t.events[::2])
