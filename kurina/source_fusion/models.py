"""Immutable evidence for one Base/Donor pair. All times are seconds."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from kurina.domain.inference import Confidence


class Identity(str, Enum):
    SAME = "SAME_EPISODE"
    LIKELY = "SAME_EPISODE_LIKELY"
    UNCERTAIN = "UNCERTAIN"
    CONFLICT = "IDENTITY_CONFLICT"
    DIFFERENT = "DIFFERENT_EPISODE"


class Timeline(str, Enum):
    MATCH = "MATCH"
    OFFSET = "OFFSET"
    DRIFT = "DRIFT"
    CUT = "CUT DIFFERENCE"
    INCOMPATIBLE = "INCOMPATIBLE"


@dataclass(frozen=True)
class Source:
    path: Path
    episode: int | None = None
    season: int | None = None  # None with an episode denotes absolute numbering.


@dataclass(frozen=True)
class Anchor:
    base: float
    donor: float
    distance: float


@dataclass(frozen=True)
class Evidence:
    base_duration: float
    donor_duration: float
    samples: int
    anchors: tuple[Anchor, ...]
    coverage: float
    median_distance: float
    p90_distance: float


@dataclass(frozen=True)
class EpisodeIdentity:
    verdict: Identity
    visual_score: int  # 0.1.8 heuristic out of 100, not a probability
    reason: str


@dataclass(frozen=True)
class Step:
    base: float
    residual_change: float


@dataclass(frozen=True)
class Fit:
    """Observed donor time = slope * base time + intercept."""
    slope: float
    intercept: float
    residual_p90: float
    inlier_ratio: float
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Correction:
    """Diagnostic inverse map: base time = scale * donor time + delay."""
    scale: float
    delay: float
    confidence: Confidence


@dataclass(frozen=True)
class Comparison:
    base: Source
    donor: Source
    identity: EpisodeIdentity
    timeline: Timeline
    reason: str
    evidence: Evidence
    fit: Fit | None
    correction: Correction | None
    blocking_reasons: tuple[str, ...]

    @property
    def safe_to_continue(self) -> bool:
        """Permission for further analysis only."""
        return not self.blocking_reasons
