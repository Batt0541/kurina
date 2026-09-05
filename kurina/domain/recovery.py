from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class RecoveryIdentity:
    """Canonical episodic identity proposed by the recovery engine."""

    season: int
    episode: int
    title: str = ""
    absolute: Optional[int] = None

    @property
    def key(self) -> Tuple[int, int]:
        return int(self.season), int(self.episode)

    @property
    def code(self) -> str:
        return f"S{int(self.season):02d}E{int(self.episode):02d}"


@dataclass(frozen=True)
class RecoveryEvidence:
    identity: RecoveryIdentity
    strength: int
    message: str
    kind: str = "support"


@dataclass
class RecoveryDecision:
    path: Path
    identity: Optional[RecoveryIdentity] = None
    confidence: str = "UNKNOWN"
    score: int = 0
    evidence: List[str] = field(default_factory=list)
    competing: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    proposed_filename: str = ""


SHORT_ORPHAN_PATTERNS = (
    # DOS/8.3-style or filesystem-generated short names such as NWLMDF~X.MKV.
    r"(?i)^[a-z0-9]{1,8}~[a-z0-9]{1,3}$",
    # Common opaque temporary/generated identifiers.
    r"(?i)^[a-f0-9]{16,64}$",
    r"(?i)^[a-z0-9_-]{20,}$",
)


def looks_like_opaque_episode_name(path: Path) -> bool:
    import re

    stem = path.stem.strip()
    if not stem:
        return True
    return any(re.fullmatch(pattern, stem) for pattern in SHORT_ORPHAN_PATTERNS)


def _identity_from_record(record: dict, title_lookup: Optional[dict] = None) -> Optional[RecoveryIdentity]:
    try:
        season = int(record.get("season"))
        episode = int(record.get("episode"))
    except (TypeError, ValueError):
        return None
    if season < 0 or episode <= 0:
        return None
    absolute = record.get("absolute")
    try:
        absolute = int(absolute) if absolute is not None else None
    except (TypeError, ValueError):
        absolute = None
    title = str(record.get("title") or "").strip()
    if not title and title_lookup:
        title = str(title_lookup.get((season, episode)) or "").strip()
    return RecoveryIdentity(season=season, episode=episode, title=title, absolute=absolute)


def manifest_size_evidence(
    *,
    path: Path,
    file_size: int,
    records: Sequence[dict],
    tagged_incomplete: bool,
    title_lookup: Optional[dict] = None,
) -> List[RecoveryEvidence]:
    """Return identity evidence from historical Kurina manifest records.

    Exact output byte size is deliberately accepted only when it maps to one
    unique episode identity.  A Finder incomplete tag strengthens provenance but
    never provides identity by itself.
    """

    matches: List[Tuple[dict, RecoveryIdentity]] = []
    for record in records:
        try:
            output_size = int(record.get("output_size", -1))
        except (TypeError, ValueError):
            continue
        if output_size != int(file_size) or output_size <= 0:
            continue
        identity = _identity_from_record(record, title_lookup)
        if identity is not None:
            matches.append((record, identity))

    identities = {identity.key for _record, identity in matches}
    if len(identities) != 1:
        return []

    record, identity = matches[0]
    strength = 88 if tagged_incomplete else 80
    message = f"Exact byte size matches one Kurina processing record for {identity.code}"
    if tagged_incomplete:
        message += "; the file also carries Kurina's Incomplete Finder tag"
    evidence = [RecoveryEvidence(identity, strength, message, "manifest-size")]

    recorded_output = str(record.get("output_path") or "").strip()
    if recorded_output:
        try:
            if Path(recorded_output).expanduser().resolve() == path.expanduser().resolve():
                evidence.append(
                    RecoveryEvidence(identity, 100, "The current path exactly matches Kurina's recorded output path", "manifest-path")
                )
            elif not Path(recorded_output).expanduser().exists():
                evidence.append(
                    RecoveryEvidence(identity, 38, "The recorded canonical output path is no longer present", "manifest-missing-path")
                )
        except OSError:
            pass

    quality = str(record.get("quality_status") or "").strip().lower()
    if tagged_incomplete and quality == "incomplete":
        evidence.append(
            RecoveryEvidence(identity, 35, "Manifest quality status and Finder Incomplete tag agree", "quality-provenance")
        )
    return evidence


def resolve_recovery_evidence(path: Path, evidence: Iterable[RecoveryEvidence], reasons: Optional[Iterable[str]] = None) -> RecoveryDecision:
    grouped: dict[Tuple[int, int], List[RecoveryEvidence]] = {}
    for item in evidence:
        grouped.setdefault(item.identity.key, []).append(item)

    decision = RecoveryDecision(path=path, reasons=list(reasons or []))
    if not grouped:
        return decision

    ranked = []
    for key, items in grouped.items():
        max_strength = max(int(item.strength) for item in items)
        support_bonus = min(9, max(0, len(items) - 1) * 3)
        score = min(100, max_strength + support_bonus)
        ranked.append((score, max_strength, key, items))
    ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)

    best_score, best_strength, _best_key, best_items = ranked[0]
    second_score = ranked[1][0] if len(ranked) > 1 else -1
    margin = best_score - second_score if second_score >= 0 else 100

    # A near-tie means Kurina has evidence but not enough identity certainty to
    # propose a rename.  Expose the alternatives instead of guessing.
    if len(ranked) > 1 and margin < 12:
        decision.competing = [
            f"{items[0].identity.code} ({score})" for score, _max_strength, _key, items in ranked[:4]
        ]
        decision.evidence = [item.message for item in best_items]
        decision.score = best_score
        return decision

    identity = best_items[0].identity
    decision.identity = identity
    decision.score = best_score
    decision.evidence = [item.message for item in sorted(best_items, key=lambda item: item.strength, reverse=True)]

    if best_strength >= 98:
        decision.confidence = "CERTAIN"
    elif best_strength >= 80 and margin >= 12:
        decision.confidence = "HIGH"
    elif best_strength >= 50 and margin >= 12:
        decision.confidence = "POSSIBLE"
    else:
        decision.confidence = "UNKNOWN"
    return decision


__all__ = [
    "RecoveryDecision",
    "RecoveryEvidence",
    "RecoveryIdentity",
    "looks_like_opaque_episode_name",
    "manifest_size_evidence",
    "resolve_recovery_evidence",
]
