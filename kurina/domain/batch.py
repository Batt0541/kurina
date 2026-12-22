from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Set, Tuple

from .media import EpisodePlan


class EpisodeTerminalState(str, Enum):
    """Terminal outcome for one episode in a preparation operation.

    Every episode accepted into a Kurina batch must finish the operation in one
    of these states.  In particular, there is intentionally no silent/dropped
    state.
    """

    SUCCESS = "SUCCESS"
    ALREADY_COMPLIANT = "ALREADY_COMPLIANT"
    UNRESOLVED = "UNRESOLVED"
    DEFERRED = "DEFERRED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    EXPLICITLY_EXCLUDED = "EXPLICITLY_EXCLUDED"


@dataclass(frozen=True)
class BatchExpectation:
    season: int
    episode: int
    title: str = ""
    source: Optional[Path] = None
    expected_output: Optional[Path] = None

    @property
    def pair(self) -> Tuple[int, int]:
        return (self.season, self.episode)

    @property
    def code(self) -> str:
        return f"S{self.season:02d}E{self.episode:02d}"


@dataclass(frozen=True)
class BatchEpisodeOutcome:
    expectation: BatchExpectation
    state: EpisodeTerminalState
    reason: str = ""
    actual_output: Optional[Path] = None


def expectations_from_plans(plans: Iterable[EpisodePlan]) -> List[BatchExpectation]:
    """Build the selected-operation identity contract from EpisodePlans.

    A plan without a season/episode identity cannot participate in a successful
    episodic batch.  We deliberately omit it here so callers can report it as a
    pre-flight identity blocker rather than inventing an identity.
    """
    result: List[BatchExpectation] = []
    for plan in plans:
        season = plan.identity.season
        episode = plan.identity.episode
        if season is None or episode is None:
            continue
        result.append(BatchExpectation(
            season=int(season),
            episode=int(episode),
            title=str(plan.identity.title or ""),
            source=plan.source,
            expected_output=plan.output,
        ))
    return result


def duplicate_expectation_pairs(expectations: Sequence[BatchExpectation]) -> Set[Tuple[int, int]]:
    seen: Set[Tuple[int, int]] = set()
    duplicates: Set[Tuple[int, int]] = set()
    for item in expectations:
        if item.pair in seen:
            duplicates.add(item.pair)
        seen.add(item.pair)
    return duplicates


def missing_expectations(
    expectations: Sequence[BatchExpectation],
    actual_pairs: Iterable[Tuple[int, int]],
) -> List[BatchExpectation]:
    actual = {(int(season), int(episode)) for season, episode in actual_pairs}
    return [item for item in expectations if item.pair not in actual]


@dataclass(frozen=True)
class RunOutcome:
    """One terminal result shared by the report, action history and session."""
    status: str
    dimensions: tuple = ()
    reasons: tuple = ()
    report: str = ""

    def __bool__(self):
        return self.status in {"success", "success_with_limitations"}

    @property
    def verdict(self):
        return {"success_with_limitations": "SUCCESS WITH KNOWN LIMITATIONS",
                "partial": "REVIEW REQUIRED / PARTIAL"}.get(self.status, self.status.replace("_", " ").upper())
