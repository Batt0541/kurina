from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, List, Optional


class Confidence(str, Enum):
    """Human-facing confidence band for one *specific* Kurina claim.

    Confidence is intentionally claim-scoped.  An unresolved audio preference
    must not reduce confidence in an otherwise proven episode identity.
    """

    CERTAIN = "CERTAIN"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class ResolutionAction(str, Enum):
    """What Kurina may do after reasoning about one claim."""

    AUTO = "AUTO"
    ASK = "ASK"
    BLOCK = "BLOCK"


class EvidenceDirection(str, Enum):
    SUPPORT = "support"
    CONTRADICT = "contradict"


class RiskSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    BLOCKER = "blocker"


@dataclass(frozen=True)
class Evidence:
    code: str
    message: str
    weight: int = 0
    direction: EvidenceDirection = EvidenceDirection.SUPPORT
    scope: str = "file"
    source: str = ""

    @property
    def supports(self) -> bool:
        return self.direction is EvidenceDirection.SUPPORT


@dataclass(frozen=True)
class RiskFlag:
    code: str
    message: str
    severity: RiskSeverity = RiskSeverity.WARNING
    remedy: str = ""
    scope: str = "file"

    @property
    def blocks(self) -> bool:
        return self.severity is RiskSeverity.BLOCKER


@dataclass
class Hypothesis:
    key: str
    label: str
    value: Any = None
    evidence: List[Evidence] = field(default_factory=list)
    flags: List[RiskFlag] = field(default_factory=list)

    @property
    def support_score(self) -> int:
        supports = sorted((max(0, int(e.weight)) for e in self.evidence if e.supports), reverse=True)
        if not supports:
            return 0
        # Strongest evidence establishes the baseline; independent evidence adds
        # confidence without allowing a pile of weak hints to create certainty.
        return min(100, supports[0] + sum(min(8, x // 5) for x in supports[1:4]))

    @property
    def contradiction_score(self) -> int:
        values = [max(0, int(e.weight)) for e in self.evidence if not e.supports]
        return max(values, default=0)

    @property
    def net_score(self) -> int:
        return max(0, self.support_score - self.contradiction_score)


@dataclass(frozen=True)
class ResolutionPolicy:
    auto_score: int = 78
    ask_score: int = 45
    auto_margin: int = 14
    blocker_contradiction: int = 80


@dataclass
class Resolution:
    concern: str
    hypothesis: Optional[Hypothesis] = None
    confidence: Confidence = Confidence.UNKNOWN
    action: ResolutionAction = ResolutionAction.BLOCK
    score: int = 0
    margin: int = 0
    alternatives: List[Hypothesis] = field(default_factory=list)
    flags: List[RiskFlag] = field(default_factory=list)
    reason: str = ""

    @property
    def evidence(self) -> List[Evidence]:
        return list(self.hypothesis.evidence) if self.hypothesis else []

    @property
    def safe_to_continue(self) -> bool:
        return self.action is ResolutionAction.AUTO


def confidence_for_score(score: int, *, certain: bool = False) -> Confidence:
    if certain and score >= 90:
        return Confidence.CERTAIN
    if score >= 78:
        return Confidence.HIGH
    if score >= 55:
        return Confidence.MEDIUM
    if score >= 30:
        return Confidence.LOW
    return Confidence.UNKNOWN


def resolve_hypotheses(
    concern: str,
    hypotheses: Iterable[Hypothesis],
    *,
    policy: ResolutionPolicy = ResolutionPolicy(),
) -> Resolution:
    """Resolve deterministic hypotheses without conflating score with certainty.

    A unique top score is *not* enough.  Strong contradictions or blocker flags
    win over arithmetic, and small margins stay reviewable.
    """

    ranked = sorted(list(hypotheses), key=lambda h: h.net_score, reverse=True)
    if not ranked:
        return Resolution(concern=concern, reason="No hypothesis could be formed")

    best = ranked[0]
    second_score = ranked[1].net_score if len(ranked) > 1 else 0
    margin = best.net_score - second_score
    flags = list(best.flags)

    if any(flag.blocks for flag in flags) or best.contradiction_score >= policy.blocker_contradiction:
        action = ResolutionAction.BLOCK
    elif best.net_score >= policy.auto_score and (len(ranked) == 1 or margin >= policy.auto_margin):
        action = ResolutionAction.AUTO
    elif best.net_score >= policy.ask_score:
        action = ResolutionAction.ASK
    else:
        action = ResolutionAction.BLOCK

    certain = (
        action is ResolutionAction.AUTO
        and best.net_score >= 92
        and best.contradiction_score == 0
        and not any(flag.severity is not RiskSeverity.INFO for flag in flags)
    )
    confidence = confidence_for_score(best.net_score, certain=certain)
    return Resolution(
        concern=concern,
        hypothesis=best,
        confidence=confidence,
        action=action,
        score=best.net_score,
        margin=margin,
        alternatives=ranked[1:],
        flags=flags,
        reason=(
            "Strongest supported interpretation has no blocking contradiction"
            if action is ResolutionAction.AUTO
            else "Evidence requires review before Kurina can continue automatically"
        ),
    )


__all__ = [
    "Confidence",
    "Evidence",
    "EvidenceDirection",
    "Hypothesis",
    "Resolution",
    "ResolutionAction",
    "ResolutionPolicy",
    "RiskFlag",
    "RiskSeverity",
    "confidence_for_score",
    "resolve_hypotheses",
]
