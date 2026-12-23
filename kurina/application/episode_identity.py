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
from .scoped_order import EMBEDDED, reconcile_scope
from .episode_order import OrderDecision, reconcile_order
from .series import ORDINAL, explicit_pairs, release_stem
from kurina.domain.media import EpisodeIdentity, TitleDB
from kurina.domain.text import normalise_text


class NumberingInterpretation(str, Enum):
    SCOPED_ABSOLUTE = "scoped-absolute"
    RELEASE = "noncanonical-season-relative"
    COLLECTION = "collection-local"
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
    unresolved_files: Tuple[Path, ...] = ()

    preview: Dict[Path, tuple] = field(default_factory=dict)
    preview_answered: bool = False
    translation: Optional[OrderDecision] = None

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
        if not self.candidate_file_count:
            return []
        lines = [
            "Collection episode identity inference",
            f"  Episode-ordinal candidates: {self.numeric_file_count}/{self.candidate_file_count}",
        ]
        if self.unresolved_files:
            lines.append(f"  No ordinal evidence: {len(self.unresolved_files)} (retained for individual review)")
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
    # Standalone years and display sizes need independent episode evidence.
    if 1900 <= value <= 2099 or value in {480, 576, 720, 1080, 2160}:
        return None
    return value if value > 0 else None


def parse_season_number(value: str) -> Optional[int]:
    match = _SEASON_NUMBER_RE.fullmatch(str(value or "").strip())
    if not match:
        groups = EMBEDDED.findall(str(value or ""))
        return int(groups[0]) if len(groups) == 1 else None
    return int(match.group(1))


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
    stem = release_stem(Path(filename).stem)
    pairs = explicit_pairs(stem)
    if pairs:
        return pairs[0]
    # Historical long-form releases may contain words between season and episode.
    match = re.search(r"(?i)\bseason[\s._-]*0*(\d{1,2}).{0,12}?episode[\s._-]*0*(\d{1,3})\b", stem)
    if match:
        return int(match[1]), int(match[2])
    marker = ORDINAL.search(stem)
    if folder_season is not None and marker:
        return folder_season, int(marker[1])
    return None


def parse_explicit_absolute(filename: str, show_tokens: Iterable[str], max_episode: int = 9999) -> Optional[int]:
    stem = release_stem(Path(filename).stem)
    marker = ORDINAL.search(stem)
    if marker:
        return int(marker[1]) if 1 <= int(marker[1]) <= max_episode else None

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


_GROUP = re.compile(r"^(chapter|arc|part|cour|volume|saga|disc)\b[\s._-]*(\d+)?\b(.*)", re.I)


def collection_folder(path, root):
    for folder in path.parents:
        if folder != root and root not in folder.parents:
            break
        if _GROUP.match(folder.name):
            return folder
    return None


def _collection_proposal(rows, root, names, titles):
    """Treat folder numbers as ordering evidence only. Require provider labels too."""
    groups = {}
    for path, number in rows:
        folder = collection_folder(path, root)
        if folder:
            groups.setdefault(folder, []).append((number, path))
    affected = {path for group in groups.values() for _, path in group}
    proposal = {}
    seasons = []
    previous = None
    approximate = 0
    for folder, entries in sorted(groups.items(), key=lambda item: min(item[1])):
        entries.sort()
        start = entries[0][0]
        if (previous is not None and start != previous + 1) or [n for n, _ in entries] != list(range(start, start + len(entries))):
            return affected, {}
        previous = entries[-1][0]
        words = set(re.findall(r"[^\W_]+", _GROUP.match(folder.name)[3].casefold()))
        context = set(re.findall(r"[^\W_]+", root.name.casefold()))
        matches = []
        for season, name in names.items():
            tokens = set(re.findall(r"[^\W_]+", name.casefold()))
            if not words or not tokens:
                continue
            # A spelling variant needs independent collection context and exact boundaries.
            shared = (context & tokens) - words - {"the", "of", "a", "chapter", "arc", "part", "season"}
            if not words <= tokens and not (shared and all(
                    len(w) >= 6 and any(len(t) >= 6 and w[:-2] == t[:-2] for t in tokens)
                    for w in words)):
                continue
            if {e for s, e in titles.by_season_episode if s == season} == set(range(1, len(entries)+1)):
                matches.append(season)
        if len(matches) != 1 or (seasons and matches[0] != seasons[-1]+1):
            return affected, {}
        if not words <= set(re.findall(r"[^\W_]+", names[matches[0]].casefold())):
            approximate += 1
        seasons.append(matches[0])
        for offset, (_, path) in enumerate(entries, 1):
            proposal[path] = matches[0], offset
    if approximate and len(seasons) - approximate < 2:
        return affected, {}
    return affected, proposal


def build_episode_batch_inference(
    *,
    files: Sequence[Path],
    selected_root: Path,
    profile: Mapping[str, object],
    titles: TitleDB,
    other_series_aliases: Optional[Mapping[str, str]] = None,
    season_names: Optional[Mapping[int, str]] = None,
    discovery_manifest: Optional[DiscoveryManifest] = None,
) -> EpisodeBatchInference:
    """Resolve explicit identifiers before weaker structural and absolute claims.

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
    explicit = {}
    conflicts = set()
    for path in sorted(files):
        folder = season_context_for_path(path, selected_root)
        pair = parse_explicit_season_episode(path.name, None)
        marker = ORDINAL.search(release_stem(path.stem))
        if pair:
            explicit[path] = pair
            if len(set(explicit_pairs(path.stem))) > 1 or (folder is not None and folder != pair[0]):
                conflicts.add(path)
            numeric_rows.append((path, pair[1], pair[0]))
            continue
        number = numeric_episode_number(path)
        if number is None and _NUMERIC_STEM_RE.fullmatch(path.stem):
            # Long-running series may genuinely reach a display-size number.
            value = int(path.stem)
            if ((folder, value) in titles.by_season_episode
                    or (folder is None and value in titles.by_absolute)):
                number = value
        if marker:
            number = int(marker[1])
        if number is None and folder is not None:
            prefix = re.match(r"^(\d{1,3})\s+[-–—]\s+", release_stem(path.stem))
            if prefix and int(prefix[1]) not in {480, 576, 720}:
                number = int(prefix[1])
        if number is None and discovery_manifest is not None:
            number = discovery_manifest.episode_ordinal_for(path)
        if number:
            numeric_rows.append((path, number, folder))
    identified = {path for path, _, _ in numeric_rows}
    result.unresolved_files = tuple(sorted(set(files) - identified))
    result.numeric_file_count = len(numeric_rows)
    if not numeric_rows:
        return result

    season_contexts = {season for _path, _num, season in numeric_rows if season is not None}
    unseasoned = [(path, num) for path, num, season in numeric_rows if season is None]
    all_numeric = len(numeric_rows) == len(files) and bool(files)

    if explicit:
        label = ("explicit season/episode pairs" if len(explicit) == len(numeric_rows)
                 else "explicit pairs first, then structural or absolute ordinals per file")
        mode = NumberingInterpretation.SEASON_EPISODE
    elif unseasoned and not season_contexts:
        label = "series-level ordinal interpreted against the selected episode order"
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
            f"{len(numeric_rows)} candidate file(s) expose an episode identity through filename or collection structure",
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
            "Every episode-candidate file in the selected batch has an episode candidate",
            54,
            scope="batch",
            source="batch-structure",
        ))
    if explicit:
        batch_evidence.append(Evidence("episode.explicit-pairs", f"{len(explicit)} explicit season/episode pairs", 97, source="filename"))
    elif season_contexts:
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
    if not absolute_map and not titles.conflicting_absolutes:
        absolute_map = _ordinal_absolute_map(titles)
        absolute_map_source = "provider-regular-episode-ordinal"

    if not absolute_map and not titles.conflicting_absolutes:
        cfg = profile.get("episode_detection", {})
        counts = cfg.get("season_counts", []) if isinstance(cfg, dict) else []
        if counts:
            for _, number in unseasoned:
                try:
                    pair = absolute_to_season_episode(number, counts)
                except (TypeError, ValueError):
                    continue
                absolute_map[number] = (*pair, "")
            absolute_map_source = "profile-season-counts"

    affected, proposal = _collection_proposal(unseasoned, selected_root, season_names or {}, titles)
    alternatives = {path: absolute_map.get(n, ())[:2] for path, n in unseasoned if path in affected}
    if proposal:
        numeric_rows = [(p, proposal[p][1], proposal[p][0]) if p in proposal else (p, n, s)
                        for p, n, s in numeric_rows]
        unseasoned = [(p, n) for p, n in unseasoned if p not in proposal]

    # Explicit coordinates belong to the release. Test a new scheme only
    # for a coherent explicit selection with a contradiction in literal order.
    translation = None
    if len(explicit) == len(files):
        translation = reconcile_order(explicit, conflicts, selected_root, profile, titles)
    elif not affected and all(s == 0 for s, _ in explicit.values()):
        translation = reconcile_scope(numeric_rows, selected_root, profile, titles)
    result.translation = translation
    if translation:
        coordinates = translation.coordinates
        numeric_rows = [(p, coordinates[p].canonical[1], coordinates[p].canonical[0])
                        if p in coordinates else (p, n, s) for p, n, s in numeric_rows]

    # Compare final provider pairs, including mixed absolute and explicit claims.
    duplicate_keys: set[Tuple[Optional[int], int]] = set()
    seen: set[Tuple[Optional[int], int]] = set()
    for _path, number, season in numeric_rows:
        key = absolute_map[number][:2] if season is None and number in absolute_map else (season, number)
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

    if translation:
        result.batch_resolution = Resolution(
            "episode-numbering-scheme",
            Hypothesis("release-order", "Release-specific coordinates require reconciliation",
                       evidence=[Evidence("episode.order", translation.reason, 75, source="provider-order")]),
            Confidence.MEDIUM, ResolutionAction.ASK, reason=translation.reason)
    if affected:
        result.preview = {p: (proposal[p], alt) for p, alt in alternatives.items()
                          if p in proposal and alt and proposal[p] != alt}
        reason = (f"{selected_root.name}: structural labels, contiguous groups and provider season titles/counts agree"
                  if proposal else f"{selected_root.name}: structural groups require provider label and boundary confirmation")
        result.batch_resolution = Resolution("episode-numbering-scheme",
            Hypothesis("collection", reason, evidence=[Evidence("episode.collection", reason, 80, source="folder/provider")]),
            Confidence.MEDIUM if result.preview or not proposal else Confidence.HIGH,
            ResolutionAction.ASK if result.preview or not proposal else ResolutionAction.AUTO, reason=reason)

    for path, number, season in numeric_rows:
        discovered_number = discovery_manifest.episode_ordinal_for(path) if discovery_manifest is not None else None
        if translation and path in translation.coordinates:
            ordinal_evidence = Evidence("episode.source-coordinate",
                                        "Release identifies S%02dE%02d" % translation.sources[path],
                                        90, source="source-structure")
        elif path in explicit:
            ordinal_evidence = Evidence("episode.explicit-pair",
                                        "Filename identifies source S%02dE%02d" % explicit[path], 97, source="filename")
        elif ORDINAL.search(release_stem(path.stem)):
            ordinal_evidence = Evidence("episode.explicit-ordinal",
                                        f"Filename marks episode {number}", 90, source="filename")
        elif discovered_number is not None and numeric_episode_number(path) is None:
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

        if path in conflicts:
            flags.append(RiskFlag("episode.conflicting-numbering",
                                  "Conflicting season or episode identifiers",
                                  RiskSeverity.BLOCKER, "Review the filename and Season folder."))
        key = absolute_map[number][:2] if season is None and number in absolute_map else (season, number)
        if key in duplicate_keys:
            flags.append(RiskFlag(
                "episode.duplicate-numeric-identity",
                "More than one file claims the same numeric episode identity in the same structural context",
                RiskSeverity.BLOCKER,
                "Remove the duplicate/release alternative or use explicit filenames so Kurina can distinguish them.",
            ))

        if season is not None:
            interpretation = NumberingInterpretation.SEASON_EPISODE
            pair = (int(season), int(number))
            if path in proposal:
                interpretation = NumberingInterpretation.COLLECTION
                evidence.append(Evidence("episode.collection", reason, 85, source="folder/provider"))
            elif path not in explicit and not (translation and path in translation.sources):
                evidence.append(Evidence("episode.season-folder", f"Season folder supplies Season {season:02d}",
                                         88, scope="path", source="folder-structure"))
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
                if pair in titles.by_season_episode:
                    evidence.append(Evidence("episode.provider-pair-confirmed",
                                             f"The selected provider order contains S{season:02d}E{number:02d}",
                                             90, scope="provider", source="metadata"))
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
            if number in titles.conflicting_absolutes:
                flags.append(RiskFlag("episode.conflicting-absolute",
                                      "Multiple provider episodes claim this absolute number",
                                      RiskSeverity.BLOCKER, "Review the absolute order."))
            elif row is None:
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
                if absolute_map_source == "provider-regular-episode-ordinal":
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
            resolution.reason = ("Explicit season and episode in filename" if path in explicit
                                 else "Ordinal resolved from structural or provider evidence")
        if path in affected and (not proposal or result.preview) and not any(f.blocks for f in flags):
            if path in result.preview:
                alternative = alternatives[path]
                resolution.alternatives.append(Hypothesis(
                    "series-global", f"Global ordinal maps to S{alternative[0]:02}E{alternative[1]:02}",
                    value=alternative, evidence=[ordinal_evidence]))
            resolution.action = ResolutionAction.ASK
            resolution.confidence = Confidence.MEDIUM
            resolution.reason = reason + ". Verify numbering before processing."
        if translation and path in translation.sources:
            interpretation = (NumberingInterpretation.SCOPED_ABSOLUTE
                              if translation.scope and translation.scope.mode == "scoped absolute"
                              else NumberingInterpretation.RELEASE)
            if not any(flag.blocks for flag in flags):
                resolution.action = ResolutionAction.ASK
                resolution.confidence = Confidence.MEDIUM
                resolution.reason = translation.reason
            if path in translation.coordinates:
                evidence.append(Evidence("episode.sequence", translation.coordinates[path].describe(),
                                         85, source="provider-order"))
        result.mappings[_path_key(path)] = EpisodeMapping(path, identity or EpisodeIdentity(absolute=number if season is None else None, season=season, episode=number if season is not None else None), interpretation, resolution)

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
