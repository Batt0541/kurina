from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from kurina.domain.inference import (
    Confidence,
    Evidence,
    EvidenceDirection,
    Hypothesis,
    Resolution,
    ResolutionAction,
    RiskFlag,
    RiskSeverity,
    resolve_hypotheses,
)
from kurina.domain.discovery import DiscoveryManifest
from kurina.domain.media import EpisodeIdentity, TitleDB
from kurina.domain.text import normalise_text


class NumberingInterpretation(str, Enum):
    ABSOLUTE = "absolute"
    SEASON_EPISODE = "season-episode"


@dataclass(frozen=True)
class EpisodeMapping:
    path: Path
    identity: EpisodeIdentity
    interpretation: NumberingInterpretation
    resolution: Resolution


@dataclass
class EpisodeBatchInference:
    """Claim-scoped reasoning for episode identities in one selected batch."""

    selected_root: Path
    mappings: Dict[Path, EpisodeMapping] = field(default_factory=dict)
    batch_resolution: Optional[Resolution] = None
    batch_flags: List[RiskFlag] = field(default_factory=list)
    numeric_file_count: int = 0
    candidate_file_count: int = 0
    other_series_aliases: Dict[str, str] = field(default_factory=dict)

    def mapping_for(self, path: Path) -> Optional[EpisodeMapping]:
        try:
            key = path.resolve()
        except OSError:
            key = path
        return self.mappings.get(key)

    @property
    def applies(self) -> bool:
        return self.numeric_file_count > 0

    @property
    def auto_count(self) -> int:
        return sum(1 for m in self.mappings.values() if m.resolution.action is ResolutionAction.AUTO)

    @property
    def blocked_count(self) -> int:
        return sum(1 for m in self.mappings.values() if m.resolution.action is ResolutionAction.BLOCK)

    @property
    def ask_count(self) -> int:
        return sum(1 for m in self.mappings.values() if m.resolution.action is ResolutionAction.ASK)

    def summary_lines(self) -> List[str]:
        if not self.applies:
            return []
        lines = [
            "Collection episode identity inference",
            f"  Episode-ordinal candidates: {self.numeric_file_count}/{self.candidate_file_count}",
        ]
        if self.batch_resolution and self.batch_resolution.hypothesis:
            lines.append(f"  Baseline: {self.batch_resolution.hypothesis.label}")
            lines.append(
                f"  Confidence: {self.batch_resolution.confidence.value} · "
                f"Action: {self.batch_resolution.action.value}"
            )
        lines.append(
            f"  Resolved automatically: {self.auto_count} · Review: {self.ask_count} · Blocked: {self.blocked_count}"
        )
        for flag in self.batch_flags:
            prefix = "⚠" if flag.severity is not RiskSeverity.INFO else "ⓘ"
            lines.append(f"  {prefix} {flag.message}")
            if flag.remedy:
                lines.append(f"    Remedy: {flag.remedy}")
        return lines


_NUMERIC_STEM_RE = re.compile(r"^0*(\d{1,4})$")
_SEASON_NUMBER_RE = re.compile(
    r"(?i)^(?:season|saison|staffel|temporada|stagione|seizoen|sezon|säsong|sesong|сезон|シーズン|s)"
    r"[\s._-]*0*(\d{1,3})(?:\s*[-–—._:]\s*.*)?$"
)


def numeric_episode_number(path: Path) -> Optional[int]:
    match = _NUMERIC_STEM_RE.fullmatch(path.stem.strip())
    if not match:
        return None
    value = int(match.group(1))
    return value if value > 0 else None


def parse_season_number(value: str) -> Optional[int]:
    match = _SEASON_NUMBER_RE.fullmatch(str(value or "").strip())
    if not match:
        return None
    value = int(match.group(1))
    return value if value >= 0 else None


def season_context_for_path(path: Path, selected_root: Path) -> Optional[int]:
    """Find a structural season label only on the path between file and root."""
    try:
        root = selected_root.resolve()
    except OSError:
        root = selected_root
    current = path.parent
    while True:
        season = parse_season_number(current.name)
        if season is not None:
            return season
        try:
            current_resolved = current.resolve()
        except OSError:
            current_resolved = current
        if current_resolved == root or current.parent == current:
            break
        # Do not walk above the selected root.
        try:
            current_resolved.relative_to(root)
        except ValueError:
            break
        current = current.parent
    # The selected root itself may be Season 03.
    return parse_season_number(selected_root.name)


def explicit_season_from_path(path: Path) -> Optional[int]:
    for parent in [path.parent, *path.parents]:
        season = parse_season_number(parent.name)
        if season is not None:
            return season
    return None


def parse_explicit_season_episode(filename: str, folder_season: Optional[int]) -> Optional[Tuple[int, int]]:
    stem = Path(filename).stem
    patterns = [
        r"(?i)\bs0*(\d{1,2})[\s._-]*e0*(\d{1,3})\b",
        r"(?i)\b(\d{1,2})x0*(\d{1,3})\b",
        r"(?i)\bseason[\s._-]*0*(\d{1,2}).{0,12}?episode[\s._-]*0*(\d{1,3})\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, stem)
        if match:
            return int(match.group(1)), int(match.group(2))
    if folder_season is not None:
        for pattern in [
            r"(?i)\bepisode[\s._-]*0*(\d{1,3})\b",
            r"(?i)\bep[\s._-]*0*(\d{1,3})\b",
            r"(?i)\be[\s._-]*0*(\d{1,3})\b",
        ]:
            match = re.search(pattern, stem)
            if match:
                return folder_season, int(match.group(1))
    return None


def parse_explicit_absolute(filename: str, show_tokens: Iterable[str], max_episode: int = 9999) -> Optional[int]:
    stem = Path(filename).stem

    # Explicit episode markers are semantically stronger than title-adjacent
    # numbers. This prevents a series name such as "Albator 84" from stealing
    # the identity from the actual E01 ordinal in the same filename.
    for pattern in [
        r"(?i)\bepisode[\s._-]*0*(\d{1,4})\b",
        r"(?i)\bep[\s._-]*0*(\d{1,4})\b",
        r"(?i)\be[\s._-]*0*(\d{1,4})\b",
    ]:
        match = re.search(pattern, stem)
        if match:
            value = int(match.group(1))
            if 1 <= value <= int(max_episode):
                return value

    for token in show_tokens:
        token_re = re.escape(str(token))
        match = re.search(rf"(?i)\b{token_re}[\s._-]*(\d{{1,4}})\b", stem)
        if match:
            value = int(match.group(1))
            if 1 <= value <= int(max_episode):
                return value
    return None


def absolute_to_season_episode(absolute: int, counts: Sequence[int]) -> Tuple[int, int]:
    remaining = int(absolute)
    for season, count in enumerate(counts, start=1):
        if remaining <= int(count):
            return season, remaining
        remaining -= int(count)
    raise ValueError(f"Absolute episode {absolute} is outside the configured season map")


def _ordinal_absolute_map(titles: TitleDB) -> Dict[int, Tuple[int, int, str]]:
    """Conservative fallback when TVDB cache lacks an explicit absolute order.

    Season 0/specials are excluded because mixing specials into ordinary episode
    ordinals would be unsafe.  This is weaker evidence than an explicit provider
    absolute order and is labelled accordingly.
    """
    regular = [
        (season, episode, title)
        for (season, episode), title in titles.by_season_episode.items()
        if int(season) > 0 and int(episode) > 0
    ]
    regular.sort(key=lambda row: (int(row[0]), int(row[1])))
    return {idx: row for idx, row in enumerate(regular, start=1)}


def _path_key(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


def build_episode_batch_inference(
    *,
    files: Sequence[Path],
    selected_root: Path,
    profile: Mapping[str, object],
    titles: TitleDB,
    other_series_aliases: Optional[Mapping[str, str]] = None,
    discovery_manifest: Optional[DiscoveryManifest] = None,
) -> EpisodeBatchInference:
    """Infer safe baseline episode numbering for numeric-only source filenames.

    Core baseline:
      series folder + ``01.mkv`` -> absolute episode 1
      Season 03 folder + ``01.mkv`` -> S03E01

    The baseline is then tested against provider mappings and batch structure.
    Contradictions lower confidence or block only the affected claim instead of
    forcing an opaque global REVIEW state.
    """
    result = EpisodeBatchInference(
        selected_root=selected_root,
        candidate_file_count=len(files),
        other_series_aliases=dict(other_series_aliases or {}),
    )
    numeric_rows: List[Tuple[Path, int, Optional[int]]] = []
    for path in files:
        # Prefer the collection-level grammar learned during Discovery. Fall
        # back to numeric-only stems for compatibility and partial workflows.
        number = discovery_manifest.episode_ordinal_for(path) if discovery_manifest is not None else None
        if number is None:
            number = numeric_episode_number(path)
        if number is None:
            continue
        numeric_rows.append((path, number, season_context_for_path(path, selected_root)))
    result.numeric_file_count = len(numeric_rows)
    if not numeric_rows:
        return result

    season_contexts = {season for _path, _num, season in numeric_rows if season is not None}
    unseasoned = [(path, num) for path, num, season in numeric_rows if season is None]
    all_numeric = len(numeric_rows) == len(files) and bool(files)

    if unseasoned and not season_contexts:
        label = "inferred filename ordinal = absolute episode (no Season folder in selected path)"
        mode = NumberingInterpretation.ABSOLUTE
    elif not unseasoned and len(season_contexts) == 1:
        season = next(iter(season_contexts))
        label = f"inferred filename ordinal = episode within Season {season:02d}"
        mode = NumberingInterpretation.SEASON_EPISODE
    else:
        label = "filename ordinals interpreted from each file's structural Season context"
        mode = NumberingInterpretation.SEASON_EPISODE if season_contexts else NumberingInterpretation.ABSOLUTE

    batch_evidence = [
        Evidence(
            "episode.ordinal-grammar",
            f"{len(numeric_rows)} candidate file(s) expose one consistent episode ordinal through filename/batch structure",
            72 if discovery_manifest is not None and discovery_manifest.episode_grammar is not None else 62,
            scope="batch",
            source="discovery-manifest" if discovery_manifest is not None and discovery_manifest.episode_grammar is not None else "filename-pattern",
        ),
        Evidence(
            "episode.series-resolved",
            "Series identity was resolved before episode numbering inference",
            72,
            scope="series",
            source="resolved-profile",
        ),
    ]
    if all_numeric:
        batch_evidence.append(Evidence(
            "episode.uniform-pattern",
            "Every episode-candidate file in the selected batch exposes the same episode-ordinal grammar",
            54,
            scope="batch",
            source="batch-structure",
        ))
    if season_contexts:
        batch_evidence.append(Evidence(
            "episode.season-context",
            "Structural Season folder context is available and constrains numeric filenames",
            78,
            scope="path",
            source="folder-structure",
        ))
    else:
        batch_evidence.append(Evidence(
            "episode.no-season-context",
            "No structural Season folder occurs between the numeric files and selected series folder",
            48,
            scope="path",
            source="folder-structure",
        ))

    batch_hypothesis = Hypothesis("numeric-baseline", label, value=mode.value, evidence=batch_evidence)
    batch_resolution = resolve_hypotheses("episode-numbering-scheme", [batch_hypothesis])
    # A resolved profile + uniform structural convention is strong enough to use
    # automatically; provider-range validation below can still block individual files.
    if batch_resolution.action is ResolutionAction.ASK and all_numeric:
        batch_resolution.action = ResolutionAction.AUTO
        batch_resolution.confidence = Confidence.HIGH
        batch_resolution.reason = "Uniform numeric batch under a resolved series has a clear structural baseline"
    result.batch_resolution = batch_resolution

    # Prefer provider's explicit absolute map.  Fall back to regular-episode
    # ordinal order only when the provider cache has no absolute map at all.
    absolute_map = dict(titles.by_absolute)
    absolute_map_source = "provider-absolute-order"
    if not absolute_map:
        absolute_map = _ordinal_absolute_map(titles)
        absolute_map_source = "provider-regular-episode-ordinal"

    # Detect duplicate numeric claims in the same structural context.
    duplicate_keys: set[Tuple[Optional[int], int]] = set()
    seen: set[Tuple[Optional[int], int]] = set()
    for _path, number, season in numeric_rows:
        key = (season, number)
        if key in seen:
            duplicate_keys.add(key)
        seen.add(key)

    if unseasoned and absolute_map:
        max_provider_absolute = max(absolute_map)
        max_seen = max(number for _path, number in unseasoned)
        if max_seen > max_provider_absolute:
            result.batch_flags.append(RiskFlag(
                "episode.numeric-range-exceeds-provider",
                f"Numeric filenames reach {max_seen}, but the selected provider mapping ends at {max_provider_absolute}",
                RiskSeverity.WARNING,
                "Review files beyond the provider range or choose a different episode order/series identity.",
                "batch",
            ))
        if len(unseasoned) > len(absolute_map):
            result.batch_flags.append(RiskFlag(
                "episode.file-count-exceeds-provider",
                f"The selected folder contains {len(unseasoned)} unseasoned numeric files but only {len(absolute_map)} mapped provider episodes",
                RiskSeverity.WARNING,
                "Check whether extras/specials or another series are mixed into the selected folder.",
                "batch",
            ))

    # Provider feedback strengthens (or contradicts) the collection hypothesis.
    # Exact count agreement is corroboration, not a requirement: partial batches
    # remain valid and should not be penalised merely for containing fewer files.
    regular_provider_count = len([pair for pair in titles.by_season_episode if int(pair[0]) > 0 and int(pair[1]) > 0])
    if (
        discovery_manifest is not None
        and discovery_manifest.episode_grammar is not None
        and len(numeric_rows) == len(files)
        and regular_provider_count > 0
        and len(numeric_rows) == regular_provider_count
    ):
        batch_hypothesis.evidence.append(Evidence(
            "episode.provider-count-corroboration",
            f"The discovered batch contains {len(numeric_rows)} episode ordinals and the selected provider order contains {regular_provider_count} regular episodes",
            88,
            scope="provider",
            source="metadata",
        ))
        # Re-resolve after provider corroboration so the printed confidence and
        # evidence reflect the same final claim consumed by planning.
        result.batch_resolution = resolve_hypotheses("episode-numbering-scheme", [batch_hypothesis])
        if result.batch_resolution.action is ResolutionAction.ASK:
            result.batch_resolution.action = ResolutionAction.AUTO
            result.batch_resolution.confidence = Confidence.HIGH
            result.batch_resolution.reason = "Collection grammar is corroborated by the selected provider episode count"

    for path, number, season in numeric_rows:
        discovered_number = discovery_manifest.episode_ordinal_for(path) if discovery_manifest is not None else None
        if discovered_number is not None and numeric_episode_number(path) is None:
            ordinal_evidence = Evidence(
                "episode.discovery-ordinal",
                f"Collection grammar isolates {number} as the changing episode ordinal in {path.name!r}",
                88,
                source="discovery-manifest",
            )
        else:
            ordinal_evidence = Evidence(
                "episode.numeric-stem", f"Filename {path.name!r} is the integer {number}", 66, source="filename"
            )
        evidence = [
            ordinal_evidence,
            Evidence("episode.series-context", "Series identity is already resolved for this selected batch", 72, scope="series", source="resolved-profile"),
        ]
        flags: List[RiskFlag] = []
        identity: Optional[EpisodeIdentity] = None
        interpretation: NumberingInterpretation

        if (season, number) in duplicate_keys:
            flags.append(RiskFlag(
                "episode.duplicate-numeric-identity",
                "More than one file claims the same numeric episode identity in the same structural context",
                RiskSeverity.BLOCKER,
                "Remove the duplicate/release alternative or use explicit filenames so Kurina can distinguish them.",
            ))

        if season is not None:
            interpretation = NumberingInterpretation.SEASON_EPISODE
            pair = (int(season), int(number))
            evidence.append(Evidence(
                "episode.season-folder",
                f"Folder structure supplies Season {season:02d}; numeric filename therefore means episode {number}",
                88,
                scope="path",
                source="folder-structure",
            ))
            title = titles.by_season_episode.get(pair, "")
            if titles.by_season_episode and pair not in titles.by_season_episode:
                evidence.append(Evidence(
                    "episode.provider-pair-missing",
                    f"The selected provider order does not contain S{season:02d}E{number:02d}",
                    92,
                    EvidenceDirection.CONTRADICT,
                    scope="provider",
                    source="metadata",
                ))
                flags.append(RiskFlag(
                    "episode.provider-pair-missing",
                    "Numeric episode identity is outside the selected provider episode map",
                    RiskSeverity.BLOCKER,
                    "Verify the Season folder/series identity or select a different episode order.",
                ))
            else:
                evidence.append(Evidence(
                    "episode.provider-pair-confirmed",
                    f"The selected provider order contains S{season:02d}E{number:02d}",
                    90,
                    scope="provider",
                    source="metadata",
                ))
                absolute = next((a for a, row in titles.by_absolute.items() if row[:2] == pair), None)
                identity = EpisodeIdentity(absolute=absolute, season=season, episode=number, title=title)
        else:
            interpretation = NumberingInterpretation.ABSOLUTE
            evidence.append(Evidence(
                "episode.series-folder-baseline",
                "No Season folder constrains the number; baseline convention is absolute numbering within the resolved series",
                78,
                scope="path",
                source="folder-structure",
            ))
            row = absolute_map.get(number)
            if row is None:
                evidence.append(Evidence(
                    "episode.provider-absolute-missing",
                    f"Absolute episode {number} is not present in the selected provider mapping",
                    94,
                    EvidenceDirection.CONTRADICT,
                    scope="provider",
                    source="metadata",
                ))
                flags.append(RiskFlag(
                    "episode.provider-absolute-missing",
                    "Numeric episode identity is outside the selected provider episode map",
                    RiskSeverity.BLOCKER,
                    "Verify the series/folder contents or choose the correct episode order.",
                ))
            else:
                mapped_season, mapped_episode, title = row
                evidence.append(Evidence(
                    "episode.provider-absolute-confirmed",
                    f"Absolute episode {number} maps uniquely to S{mapped_season:02d}E{mapped_episode:02d} in the selected provider data",
                    94 if absolute_map_source == "provider-absolute-order" else 80,
                    scope="provider",
                    source=absolute_map_source,
                ))
                if absolute_map_source != "provider-absolute-order":
                    flags.append(RiskFlag(
                        "episode.absolute-order-derived",
                        "Provider cache has no explicit absolute order; Kurina derived the ordinal from regular season episodes",
                        RiskSeverity.INFO,
                        "An explicit provider absolute order would strengthen this mapping.",
                    ))
                identity = EpisodeIdentity(
                    absolute=number,
                    season=int(mapped_season),
                    episode=int(mapped_episode),
                    title=str(title or ""),
                )

        hypothesis = Hypothesis(
            f"episode:{path}",
            (
                f"{path.name} = S{identity.season:02d}E{identity.episode:02d}"
                if identity and identity.season is not None and identity.episode is not None
                else f"{path.name} follows {interpretation.value} numbering"
            ),
            value=identity,
            evidence=evidence,
            flags=flags,
        )
        resolution = resolve_hypotheses("episode-identity", [hypothesis])
        if identity is not None and not any(flag.blocks for flag in flags):
            # Numeric-only filenames are a baseline convention, not a proof from
            # the string alone. Provider confirmation + resolved series makes it
            # a safe HIGH-confidence additive-output inference.
            resolution.action = ResolutionAction.AUTO
            resolution.confidence = Confidence.HIGH
            resolution.reason = "Baseline numbering convention is confirmed by the selected provider episode map"
        result.mappings[_path_key(path)] = EpisodeMapping(path, identity or EpisodeIdentity(absolute=number), interpretation, resolution)

    return result


def known_series_alias_map(profiles: Iterable[Mapping[str, object]], current_profile: Mapping[str, object]) -> Dict[str, str]:
    """Return normalised aliases for *other* configured series.

    Used only as a red-flag source for explicit embedded container titles; it is
    never positive evidence for the current series, preventing sibling-style
    contamination from re-entering through this path.
    """
    current_id = str((current_profile.get("metadata") or {}).get("series_id") if isinstance(current_profile.get("metadata"), Mapping) else "")
    result: Dict[str, str] = {}
    for profile in profiles:
        metadata = profile.get("metadata") if isinstance(profile.get("metadata"), Mapping) else {}
        if current_id and str(metadata.get("series_id") or "") == current_id:
            continue
        display = str(profile.get("library_name") or profile.get("show_name") or profile.get("profile_name") or "").strip()
        candidates = [display, str(profile.get("profile_name") or ""), str(profile.get("show_name") or "")]
        episode_detection = profile.get("episode_detection") if isinstance(profile.get("episode_detection"), Mapping) else {}
        candidates.extend(str(v) for v in episode_detection.get("show_tokens", []) or [])
        candidates.extend(str(v) for v in profile.get("detection_aliases", []) or [])
        for candidate in candidates:
            key = normalise_text(candidate)
            if len(key) >= 4:
                result.setdefault(key, display or candidate)
    return result


def embedded_series_conflict(
    *,
    container_title: str,
    current_profile: Mapping[str, object],
    other_aliases: Mapping[str, str],
) -> Optional[RiskFlag]:
    """Detect an explicit other-series name in a Matroska container title.

    Absence of the current show name is *not* a contradiction; many releases use
    episode titles only.  We flag only positive evidence for a different known
    series, matching the user's requested red-flag philosophy.
    """
    text = normalise_text(container_title)
    if not text:
        return None
    current_candidates = [
        str(current_profile.get("library_name") or ""),
        str(current_profile.get("show_name") or ""),
        str(current_profile.get("profile_name") or ""),
    ]
    episode_detection = current_profile.get("episode_detection") if isinstance(current_profile.get("episode_detection"), Mapping) else {}
    current_candidates.extend(str(v) for v in episode_detection.get("show_tokens", []) or [])
    current_keys = [normalise_text(v) for v in current_candidates if len(normalise_text(v)) >= 4]
    if any(key and key in text for key in current_keys):
        return None
    matches = [(alias, name) for alias, name in other_aliases.items() if alias and alias in text]
    if not matches:
        return None
    # Longest alias is the most specific explanation.
    alias, name = max(matches, key=lambda row: len(row[0]))
    current = str(current_profile.get("library_name") or current_profile.get("show_name") or current_profile.get("profile_name") or "this series")
    return RiskFlag(
        "series.embedded-title-conflict",
        f"Embedded container title references {name!r}, which conflicts with resolved series {current!r}",
        RiskSeverity.BLOCKER,
        "Verify/move the conflicting media file, or correct the selected series identity before retrying.",
        "file",
    )


__all__ = [
    "EpisodeBatchInference",
    "EpisodeMapping",
    "NumberingInterpretation",
    "absolute_to_season_episode",
    "build_episode_batch_inference",
    "embedded_series_conflict",
    "explicit_season_from_path",
    "known_series_alias_map",
    "numeric_episode_number",
    "parse_explicit_absolute",
    "parse_explicit_season_episode",
    "parse_season_number",
    "season_context_for_path",
]
