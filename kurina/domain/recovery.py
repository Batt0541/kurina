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
    "manifest_mangled_name_evidence",
    "samba_hash2_alias",
    "resolve_recovery_evidence",
]

# Samba hash2 is the naming scheme Synology/Samba commonly exposes for long
# names containing Windows-illegal characters.  Computing the forward alias is
# deterministic, so a mangled 8.3 name can be matched back to one known long
# Kurina filename without touching the media itself.
_SAMBA_FNV1_PRIME = 0x01000193
_SAMBA_FNV1_INIT = 0xA6B93095
_SAMBA_BASECHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_SAMBA_ASCII_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-$~")


def samba_hash2_alias(name: str, mangle_prefix: int = 1) -> str:
    """Return Samba's deterministic hash2 8.3 alias for *name*.

    This intentionally models only the forward mapping Kurina needs for
    recovery.  It is side-effect free and works particularly well for the
    ASCII episode names produced by Kurina.
    """
    name = str(name or "")
    if not name:
        return ""
    try:
        mangle_prefix = max(1, min(6, int(mangle_prefix)))
    except (TypeError, ValueError):
        mangle_prefix = 1

    dot = name.rfind(".")
    dot_pos = dot if dot >= 0 else None
    if dot_pos is not None:
        ext = name[dot_pos + 1:]
        if not (1 <= len(ext) <= 3 and all(ch in _SAMBA_ASCII_NAME_CHARS for ch in ext)):
            dot_pos = None

    prefix_len = dot_pos if dot_pos is not None else len(name)
    # Samba uppercases before FNV-1.  Kurina-generated show/title names are
    # overwhelmingly ASCII; UTF-8 is still deterministic for any remaining
    # Unicode and exact-match evidence is only emitted when the alias agrees.
    data = name[:prefix_len].upper().encode("utf-8")
    value = _SAMBA_FNV1_INIT
    for byte in data:
        value = (value * _SAMBA_FNV1_PRIME) & 0xFFFFFFFF
        value ^= byte
    value &= 0x7FFFFFFF

    out = [""] * 8
    for i in range(mangle_prefix):
        if i < len(name) and name[i] in _SAMBA_ASCII_NAME_CHARS:
            out[i] = name[i].upper()
        else:
            out[i] = "_"
    v = value
    out[7] = _SAMBA_BASECHARS[v % 36]
    out[6] = "~"
    for i in range(5, mangle_prefix - 1, -1):
        v //= 36
        out[i] = _SAMBA_BASECHARS[v % 36]

    extension = ""
    if dot_pos is not None:
        chars = []
        for ch in name[dot_pos + 1:]:
            if len(chars) >= 3:
                break
            if ch in _SAMBA_ASCII_NAME_CHARS:
                chars.append(ch.upper())
        if chars:
            extension = "." + "".join(chars)
    return "".join(out) + extension


def manifest_mangled_name_evidence(
    *,
    path: Path,
    records: Sequence[dict],
    title_lookup: Optional[dict] = None,
) -> List[RecoveryEvidence]:
    """Identify an opaque file by forward-matching recorded long output names.

    This recovers the exact class of Synology/Samba aliases seen as
    ``NDSGHB~H.MKV`` even when the original source episode has been deleted.
    """
    observed = path.name.upper()
    matches: List[RecoveryIdentity] = []
    for record in records:
        output_path = str(record.get("output_path") or "").strip()
        if not output_path:
            continue
        long_name = Path(output_path).name
        if samba_hash2_alias(long_name).upper() != observed:
            continue
        identity = _identity_from_record(record, title_lookup)
        if identity is not None:
            matches.append(identity)
    unique = {item.key: item for item in matches}
    if len(unique) != 1:
        return []
    identity = next(iter(unique.values()))
    return [RecoveryEvidence(
        identity,
        100,
        f"Samba/Synology hash2 alias exactly matches Kurina's recorded long filename for {identity.code}",
        "samba-hash2-manifest",
    )]
