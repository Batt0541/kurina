"""Opt-in checks for the recovered ASS set. No subtitle text or paths in reports."""
import hashlib
from pathlib import Path
import unittest

from kurina.source_fusion.ass import read_ass
from kurina.source_fusion.semantics import Role, analyse


ROOT = Path(__file__).resolve().parents[2] / "local-fixtures/source-fusion/Subtitle_Fixtures"


def snapshot(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).digest() for p in folder.iterdir() if p.is_file()}


class RecoveredAssTests(unittest.TestCase):
    def episode(self, number):
        folder = ROOT / f"Bleach {number:02d}"
        self.assertTrue(folder.is_dir(), "Private ASS fixtures missing for requested episode")
        before = snapshot(folder)
        tracks = {p.stem: read_ass(p, language=p.stem.split()[0]) for p in sorted(folder.glob("*.ass"))}
        result = analyse(*tracks.values())
        self.assertTrue(result == analyse(*tracks.values()), "Non-deterministic analysis")
        self.assertEqual(before, snapshot(folder))
        analyses = {Path(a.track.source).stem: a for a in result.tracks}
        for name, a in analyses.items():
            expected = {"English Forced": "SIGNS / SONGS", "French Forced": "DIALOGUE-ONLY"}
            self.assertEqual(a.track_role, expected.get(name, "FULL"))
            self.assertCountEqual([e.line for e in a.track.events],
                                  [e.line for m in a.moments for e in m.events])
            if name.endswith("Full"):
                known = {m.role for m in a.moments}
                self.assertTrue({r for r in Role if r.value.startswith(("KRN.OP.", "KRN.ED."))} <= known)
        return result, analyses

    def test_episode_01(self):
        _, items = self.episode(1)
        self.assertEqual(set(items), {"English Full", "French Full", "English Forced"})
        ms = items["English Full"].moments
        signs = [m for m in ms if m.role == Role.EXTRA and m.events[0].position]
        self.assertTrue(any(a.events[0].line in b.overlaps and
                            a.events[0].position != b.events[0].position for a in signs for b in signs))
        self.assertEqual(sum(m.transferred for m in ms), 2)

        def extra_groups(name):
            return {frozenset(e.line for e in m.events) for m in items[name].moments
                    if m.role == Role.EXTRA}

        french = extra_groups("French Full")
        for start in (3887, 3890, 3894):
            self.assertIn(frozenset(range(start, start + 3)), french)
        self.assertIn(frozenset(range(4191, 4205)), french)
        english = extra_groups("English Full")
        for lines in (range(102, 116), (232, 234), (233, 235), range(513, 517),
                      range(525, 531), range(531, 537)):
            self.assertIn(frozenset(lines), english)

    def test_episode_12(self):
        _, items = self.episode(12)
        self.assertEqual(len(items), 4)
        top = [m for m in items["English Full"].moments if m.events[0].style == "Default top"]
        self.assertEqual(sum(m.role == Role.SECONDARY for m in top), 3)
        self.assertTrue(any(m.role == Role.EXTRA and "Info/Translation" in m.reasons for m in top))
        self.assertEqual(items["French Forced"].track_role, "DIALOGUE-ONLY")

    def test_episode_13(self):
        episode, items = self.episode(13)
        self.assertEqual(len(items), 4)
        ms = items["English Full"].moments
        self.assertTrue(any(m.role == Role.EXTRA and len(m.events) == 7 for m in ms))
        self.assertEqual(sum(m.transferred and m.role == Role.SPECIAL for m in ms), 13)
        by_line = {e.line: m for m in ms for e in m.events}
        for line in (235, 358, 418, 348, 360):
            self.assertEqual(by_line[line].role, Role.PRIMARY)
        for role, name in ((Role.SECONDARY, "English Full"), (Role.SPECIAL, "French Full")):
            self.assertEqual(Path(episode.evidence_sources(role)[0]).stem, name)
        self.assertEqual({m.role for m in ms if not m.review}, set(Role) - {Role.UNKNOWN})
