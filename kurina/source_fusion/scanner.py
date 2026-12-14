"""Experimental single-pair analysis. No track decisions or media output."""
from __future__ import annotations

import re
from pathlib import Path

from kurina.domain.inference import Confidence

from .alignment import collect, fit_timeline
from .models import Comparison, Correction, EpisodeIdentity, Evidence, Fit, Identity, Source, Timeline
from .video import read_video


def _source(value: Path | Source) -> Source:
    if isinstance(value, Source):
        return value
    # A caller with resolved discovery evidence can bypass these weak filename hints.
    season = re.search(r"(?i)(?<![a-z0-9])s(\d{1,3})[ ._-]*e(\d{1,4})(?![a-z0-9])", value.stem)
    if season:
        return Source(value, int(season[2]), int(season[1]))
    absolute = re.search(r"(?i)(?:^|[ ._-])(?:episode|ep|e)[ ._-]*(\d{1,4})(?![a-z0-9])", value.stem)
    if not absolute:
        absolute = re.search(r"[ ._-](\d{1,3})$", value.stem)
    return Source(value, int(absolute[1]) if absolute else None)


def _identity(base: Source, donor: Source, e: Evidence) -> EpisodeIdentity:
    # 0.1.8 identity weighting saturates well before full timeline coverage.
    score = 100 * (
        0.43 * max(0, 1 - e.median_distance / 0.25)
        + 0.22 * max(0, 1 - e.p90_distance / 0.36)
        + 0.25 * min(1, e.coverage / 0.35)
        + 0.10 * min(1, e.coverage / 0.18)
    )
    if e.coverage >= 0.42 and e.median_distance <= 0.18:
        score += 8
    elif e.coverage >= 0.18 and e.median_distance <= 0.24:
        score += 3
    score = min(100, round(score)) if len(e.anchors) >= 4 and e.coverage >= 0.18 else 0
    comparable = (base.episode is not None and donor.episode is not None
                  and (base.season is None) == (donor.season is None))
    if comparable and (base.season, base.episode) != (donor.season, donor.episode):
        verdict = Identity.CONFLICT if score >= 82 else Identity.DIFFERENT
        return EpisodeIdentity(verdict, score, "Episode numbers conflict. Verify the pairing.")
    if comparable and score >= 68:
        return EpisodeIdentity(Identity.SAME, score, "Episode numbering and visual evidence agree.")
    if score >= 82:
        return EpisodeIdentity(Identity.LIKELY, score, "Strong visual agreement despite incomplete or different numbering.")
    return EpisodeIdentity(Identity.UNCERTAIN, score, "Insufficient visual identity evidence. Verify both sources.")


def _timeline(e: Evidence, fit: Fit) -> tuple[Timeline, str]:
    if fit.steps:
        return Timeline.CUT, "Persistent residual discontinuities require review. No piecewise repair."
    if e.coverage < 0.68 or e.median_distance > 0.16 or e.p90_distance > 0.23:
        return Timeline.INCOMPATIBLE, "Insufficient high-quality visual coverage across the pair."
    times = [0.0, *(a.base for a in e.anchors), e.base_duration]
    if max(b - a for a, b in zip(times, times[1:])) > max(3, min(30, e.base_duration * 0.1)):
        return Timeline.INCOMPATIBLE, "Unverified span in the Base timeline. Review missing evidence."
    if fit.residual_p90 > 0.75 or fit.inlier_ratio < 0.72 or abs(fit.slope - 1) > 0.012:
        return Timeline.INCOMPATIBLE, "Timing fit unstable or outside the supported drift range."
    errors = [a.donor - (fit.slope * a.base + fit.intercept) for a in e.anchors]
    if max(map(abs, errors)) > 0.75:
        return Timeline.INCOMPATIBLE, "Unexplained local timing error requires review."
    # A short local shift may pass the global p90 test or fall below the
    # prototype's major-step threshold. Withhold an automatic timing claim.
    if any(abs(a - b) >= 0.5 for a, b in zip(errors, errors[1:])):
        return Timeline.INCOMPATIBLE, "Unresolved local timing jump requires review."
    tail = e.donor_duration - (fit.slope * e.base_duration + fit.intercept)
    if fit.intercept < -1.25 or tail < -1.25:
        return Timeline.INCOMPATIBLE, "Donor does not cover the Base boundaries."
    if tail > 1.25:
        return Timeline.INCOMPATIBLE, "Extra Donor tail requires review."
    if abs(fit.slope - 1) > 0.0008 or abs(fit.slope - 1) * e.base_duration > 0.30:
        return Timeline.DRIFT, "Distributed anchors support stable linear drift."
    if abs(fit.intercept) > 0.30:
        return Timeline.OFFSET, "Distributed anchors support a constant timing offset."
    return Timeline.MATCH, "Distributed anchors agree within scanner timing tolerances."


def assess(base: Source, donor: Source, evidence: Evidence) -> Comparison:
    """Resolve collected observations without decoding or modifying any files."""
    identity = _identity(base, donor, evidence)
    fit = correction = None
    if len(evidence.anchors) < 4 or evidence.coverage < 0.18 or evidence.median_distance > 0.34:
        timeline = Timeline.INCOMPATIBLE
        reason = "Too few reliable visual correspondences to establish a timing map."
    else:
        fit = fit_timeline(evidence.anchors)
        timeline, reason = _timeline(evidence, fit)

    blockers = []
    if identity.verdict not in (Identity.SAME, Identity.LIKELY):
        blockers.append(identity.reason)
    if timeline in (Timeline.INCOMPATIBLE, Timeline.CUT):
        blockers.append(reason)
    if not blockers and fit and timeline in (Timeline.OFFSET, Timeline.DRIFT):
        if timeline == Timeline.OFFSET:
            correction = Correction(1.0, -fit.intercept, Confidence.HIGH)
        else:
            correction = Correction(1 / fit.slope, -fit.intercept / fit.slope, Confidence.HIGH)
    return Comparison(base, donor, identity, timeline, reason, evidence, fit, correction, tuple(blockers))


def compare(base: Path | Source, donor: Path | Source) -> Comparison:
    """Compare two local videos. Decode failures raise ScanError before any verdict."""
    left, right = _source(base), _source(donor)
    return assess(left, right, collect(read_video(left.path), read_video(right.path)))
