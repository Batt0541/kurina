"""Synthetic observations only. No private acceptance media or historical scores as input."""
import random
import unittest
from dataclasses import replace
from pathlib import Path

from kurina.domain.inference import Confidence
from kurina.source_fusion import Identity, Source, Timeline
from kurina.source_fusion.alignment import collect
from kurina.source_fusion.models import Anchor, Evidence
from kurina.source_fusion.scanner import assess
from kurina.source_fusion.video import FPS, FRAME_SIZE, fingerprint


BASE = Source(Path("base.mkv"), episode=30)
DONOR = Source(Path("other.mkv"), episode=3, season=2)


def observations(slope=1.0, offset=0.0):
    anchors = tuple(Anchor(i, slope * i + offset, 0.05) for i in range(100))
    return Evidence(100, 100 * slope + offset, 100, anchors, 1, 0.05, 0.05)


class ResolutionTests(unittest.TestCase):
    def assert_blocked(self, result):
        self.assertFalse(result.safe_to_continue)
        self.assertTrue(result.blocking_reasons)
        self.assertIsNone(result.correction)

    def test_exact_match(self):
        result = assess(BASE, replace(DONOR, season=None, episode=30), observations())
        self.assertEqual(result.identity.verdict, Identity.SAME)
        self.assertEqual(result.timeline, Timeline.MATCH)
        self.assertTrue(result.safe_to_continue)
        self.assertIsNone(result.correction)

    def test_same_number_does_not_establish_identity(self):
        result = assess(BASE, BASE, collect((), ()))
        self.assertEqual(result.identity.verdict, Identity.UNCERTAIN)
        self.assertEqual(result.timeline, Timeline.INCOMPATIBLE)
        self.assertIsNone(result.fit)
        self.assert_blocked(result)

    def test_different_numbering_with_donor_lead_in(self):
        result = assess(BASE, DONOR, observations(offset=3))
        self.assertEqual(result.identity.verdict, Identity.LIKELY)
        self.assertEqual(result.timeline, Timeline.OFFSET)
        self.assertEqual(result.correction.delay, -3)
        self.assertEqual(result.correction.confidence, Confidence.HIGH)
        self.assertTrue(result.safe_to_continue)

    def test_scale_and_delay_map_donor_to_base(self):
        for slope in (0.99, 1.01):
            evidence = observations(slope, 2)
            result = assess(BASE, DONOR, evidence)
            self.assertEqual(result.timeline, Timeline.DRIFT)
            self.assertEqual(result.fit.steps, ())
            for anchor in evidence.anchors:
                self.assertAlmostEqual(anchor.donor * result.correction.scale
                                       + result.correction.delay, anchor.base)

    def test_numbering_conflict_blocks_even_a_good_timing_fit(self):
        result = assess(BASE, replace(DONOR, season=None), observations(offset=2))
        self.assertEqual(result.identity.verdict, Identity.CONFLICT)
        self.assertEqual(result.timeline, Timeline.OFFSET)
        self.assert_blocked(result)

    def test_partial_core_with_four_structural_changes(self):
        # Analogous to the stress fixture, using an invented visual distance and time series.
        anchors = tuple(Anchor(i * 2, i * 2 + 4 * (i // 10), 0.094) for i in range(48))
        evidence = Evidence(100, 116, 100, anchors, 0.48, 0.094, 0.094)
        result = assess(BASE, DONOR, evidence)
        self.assertEqual(result.identity.verdict, Identity.LIKELY)
        self.assertEqual(result.identity.visual_score, 86)
        self.assertEqual(result.timeline, Timeline.CUT)
        self.assertEqual(len(result.fit.steps), 4)
        self.assertIn("review", result.reason)
        self.assert_blocked(result)

    def test_insufficient_distributed_evidence(self):
        e = observations()
        for anchors in (e.anchors[:3], e.anchors[:75], e.anchors[:30] + e.anchors[55:]):
            result = assess(BASE, DONOR, replace(e, anchors=anchors, coverage=len(anchors)/100))
            self.assertEqual(result.timeline, Timeline.INCOMPATIBLE)
            self.assert_blocked(result)

    def test_small_persistent_jump_cannot_masquerade_as_drift(self):
        e = observations()
        anchors = tuple(replace(a, donor=a.donor + 0.625) if a.base >= 50 else a
                        for a in e.anchors)
        result = assess(BASE, DONOR, replace(e, anchors=anchors, donor_duration=100.625))
        self.assert_blocked(result)
        self.assertIn("jump", result.reason)

    def test_long_form_drift_cannot_be_ignored_as_near_unity(self):
        anchors = tuple(Anchor(i, i * 1.0006, 0.05) for i in range(1200))
        result = assess(BASE, DONOR, Evidence(1200, 1200.72, 1200, anchors, 1, 0.05, 0.05))
        self.assertEqual(result.timeline, Timeline.DRIFT)
        self.assertAlmostEqual(result.correction.scale, 1 / 1.0006)

    def test_boundaries_and_excess_drift(self):
        for e in (observations(offset=-3), observations(1.02),
                  replace(observations(), donor_duration=105)):
            self.assert_blocked(assess(BASE, DONOR, e))

    def test_unrelated_visual_sequences_with_identical_duration(self):
        rng = random.Random(72)
        def frames():
            return [fingerprint(rng.randbytes(FRAME_SIZE)) for _ in range(12 * FPS)]

        result = assess(BASE, replace(DONOR, season=None), collect(frames(), frames()))
        self.assertEqual(result.identity.verdict, Identity.DIFFERENT)
        self.assertEqual(result.timeline, Timeline.INCOMPATIBLE)
        self.assertIsNone(result.fit)
        self.assert_blocked(result)

    def test_static_video_cannot_establish_timing(self):
        for pixels in (bytes(FRAME_SIZE), random.Random(1).randbytes(FRAME_SIZE)):
            frames = [fingerprint(pixels)] * (FPS * 12)
            self.assert_blocked(assess(BASE, DONOR, collect(frames, frames)))
