from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from kurina.domain.discovery import DiscoveryManifest
from kurina.application.discovery import build_discovery_manifest, explicit_episode_marker_count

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


class MediaKind(str, Enum):
    SERIES = "series"
    MOVIE = "movie"


@dataclass
class MediaKindInference:
    """Evidence-backed local classification of a selected media root.

    Classification is intentionally *downstream* from observations.  It must not
    decide which observations Kurina is allowed to inspect.  Provider identity
    can later strengthen or contradict this local baseline.
    """

    selected_root: Path
    media_file_count: int
    resolution: Resolution
    observations: List[str] = field(default_factory=list)

    @property
    def kind(self) -> Optional[MediaKind]:
        if not self.resolution.hypothesis:
            return None
        try:
            return MediaKind(str(self.resolution.hypothesis.value))
        except (TypeError, ValueError):
            return None


_SEASON_RE = re.compile(
    r"(?i)^(?:season|saison|staffel|temporada|stagione|seizoen|sezon|säsong|sesong|сезон|シーズン|s)"
    r"[\s._-]*0*(\d{1,3})(?:\s*[-–—._:]\s*.*)?$"
)
_EXPLICIT_EPISODE_RE = re.compile(
    r"(?i)(?:\bs\d{1,3}[\s._-]*e\d{1,4}\b|\b\d{1,3}x\d{1,4}\b|"
    r"\b(?:episode|ep)[\s._-]*0*\d{1,4}\b)"
)
_NUMERIC_STEM_RE = re.compile(r"^0*(\d{1,4})$")
_BRACKET_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(\d{1,4})(?![A-Za-z0-9])")
_QUALITY_NUMBERS = {2160, 1080, 720, 576, 540, 480, 360, 264, 265}


def _path_has_season_context(path: Path, selected_root: Path) -> bool:
    root = selected_root.resolve() if selected_root.exists() else selected_root
    current = path.parent
    while True:
        if _SEASON_RE.fullmatch(current.name.strip()):
            return True
        try:
            resolved = current.resolve()
        except OSError:
            resolved = current
        if resolved == root or current.parent == current:
            break
        try:
            resolved.relative_to(root)
        except ValueError:
            break
        current = current.parent
    return bool(_SEASON_RE.fullmatch(selected_root.name.strip()))


def _numeric_stem(path: Path) -> Optional[int]:
    match = _NUMERIC_STEM_RE.fullmatch(path.stem.strip())
    if not match:
        return None
    value = int(match.group(1))
    return value if value > 0 else None


def _episodeish_number(path: Path) -> Optional[int]:
    """Extract one plausible episode ordinal from a release filename.

    This is deliberately a *batch-pattern* clue, not an episode identity parser.
    Years, resolutions and common codec numbers are ignored.  A number becomes
    meaningful only when the same grammar repeats across multiple files.
    """
    stem = _BRACKET_RE.sub(" ", path.stem)
    values: List[int] = []
    for raw in _NUMBER_RE.findall(stem):
        value = int(raw)
        if value <= 0 or value in _QUALITY_NUMBERS or 1900 <= value <= 2099:
            continue
        values.append(value)
    # One clean ordinal is strong pattern evidence. Multiple unrelated numbers
    # are intentionally treated as ambiguous rather than cherry-picking one.
    return values[0] if len(values) == 1 else None


def _repeated_numbering_pattern(files: Sequence[Path]) -> Tuple[int, int]:
    values: List[int] = []
    for path in files:
        number = _episodeish_number(path)
        if number is not None:
            values.append(number)
    return len(values), len(set(values))


def build_media_kind_inference(
    *,
    files: Sequence[Path],
    selected_root: Path,
    known_kind: Optional[str] = None,
    known_confidence: float = 0.0,
    discovery_manifest: Optional[DiscoveryManifest] = None,
) -> MediaKindInference:
    """Infer Series vs Movie from local evidence before choosing a workflow.

    Baselines:
      * explicit episodic grammar / Season structure -> Series
      * repeated numeric episode grammar -> Series
      * one ordinary media file with no episodic signals -> Movie
      * multiple heterogeneous files with no episode grammar -> Ask

    A known high-confidence profile may strengthen either interpretation, but it
    never prevents Kurina from observing contradictory local structure.
    """
    files = list(files)
    manifest = discovery_manifest or build_discovery_manifest(selected_root=selected_root, files=files)
    count = len(files)
    series_evidence: List[Evidence] = []
    movie_evidence: List[Evidence] = []
    observations: List[str] = []

    if known_kind in {MediaKind.SERIES.value, MediaKind.MOVIE.value} and known_confidence >= 0.90:
        target = series_evidence if known_kind == MediaKind.SERIES.value else movie_evidence
        target.append(Evidence(
            f"media-kind.known-{known_kind}",
            f"A known Kurina {known_kind} profile matches the selected path with high confidence",
            100,
            scope="selection",
            source="known-profile",
        ))
        observations.append(f"Known profile evidence: {known_kind}")

    shared_explicit_count = explicit_episode_marker_count(manifest)
    legacy_explicit_count = 0
    season_count = 0
    numeric_count = 0
    for path in files:
        sample = f"{path.parent.name} {path.stem}"
        if _EXPLICIT_EPISODE_RE.search(sample):
            legacy_explicit_count += 1
        if _path_has_season_context(path, selected_root):
            season_count += 1
        if _numeric_stem(path) is not None:
            numeric_count += 1

    explicit_count = max(shared_explicit_count, legacy_explicit_count)
    patterned_count, unique_pattern_numbers = _repeated_numbering_pattern(files)
    discovered_grammar = manifest.episode_grammar
    if discovered_grammar is not None:
        patterned_count = max(patterned_count, discovered_grammar.covered_files)
        unique_pattern_numbers = max(unique_pattern_numbers, discovered_grammar.unique_numbers)

    if explicit_count:
        series_evidence.append(Evidence(
            "media-kind.explicit-episodic-grammar",
            f"{explicit_count}/{count or explicit_count} media file(s) contain explicit episodic numbering",
            97,
            scope="batch",
            source="filename-grammar",
        ))
        observations.append(f"Explicit episodic grammar: {explicit_count} file(s)")

    if season_count:
        series_evidence.append(Evidence(
            "media-kind.season-structure",
            f"{season_count}/{count or season_count} media file(s) sit within a structural Season folder",
            94,
            scope="path",
            source="folder-structure",
        ))
        observations.append("Structural Season context detected")

    if numeric_count >= 2:
        coverage = numeric_count / max(1, count)
        weight = 92 if coverage >= 0.60 else 78
        series_evidence.append(Evidence(
            "media-kind.numeric-episode-batch",
            f"{numeric_count}/{count} media file(s) use numeric-only filenames, a common absolute-episode convention",
            weight,
            scope="batch",
            source="filename-pattern",
        ))
        observations.append(f"Numeric-only filenames: {numeric_count}/{count}")

    # Collection-first discovery learns which numeric dimension actually changes
    # across the release. This prevents invariant title/release numbers (e.g.
    # "Albator 84" and "V2") from competing with E01..E22.
    if discovered_grammar is not None and discovered_grammar.covered_files >= 2:
        coverage = discovered_grammar.coverage_ratio
        weight = 96 if discovered_grammar.confidence_score >= 90 else max(84, discovered_grammar.confidence_score)
        series_evidence.append(Evidence(
            "media-kind.discovery-episode-grammar",
            f"{discovered_grammar.covered_files}/{count} media file(s) share one batch grammar with "
            f"{discovered_grammar.unique_numbers} changing episode ordinal(s)",
            weight,
            scope="batch",
            source="discovery-manifest",
        ))
        observations.append(
            f"Batch grammar: {discovered_grammar.common_template} "
            f"({discovered_grammar.covered_files}/{count} files)"
        )
        # Preserve the v0.8.1 evidence vocabulary when its simpler parser also
        # recognises the release. Existing reports/tests may refer to this code;
        # the new Discovery evidence remains the stronger source of truth.
        legacy_patterned_count, legacy_unique_numbers = _repeated_numbering_pattern(files)
        if legacy_patterned_count >= 2 and legacy_unique_numbers >= 2:
            series_evidence.append(Evidence(
                "media-kind.repeated-numbered-release",
                f"{legacy_patterned_count}/{count} media file(s) repeat a numbered release grammar with distinct episode ordinals",
                84,
                scope="batch",
                source="batch-pattern",
            ))
    elif patterned_count >= 2 and unique_pattern_numbers >= 2:
        coverage = patterned_count / max(1, count)
        if coverage >= 0.60:
            series_evidence.append(Evidence(
                "media-kind.repeated-numbered-release",
                f"{patterned_count}/{count} media file(s) repeat a numbered release grammar with distinct episode ordinals",
                84,
                scope="batch",
                source="batch-pattern",
            ))
            observations.append(f"Repeated numbered release pattern: {patterned_count}/{count}")

    if count >= 3:
        # File count alone is deliberately weak: a movie collection can contain
        # many files. It merely nudges an already episodic interpretation.
        series_evidence.append(Evidence(
            "media-kind.multi-file",
            f"The selected root contains {count} media files",
            24,
            scope="selection",
            source="file-count",
        ))

    has_discovery_grammar = discovered_grammar is not None and discovered_grammar.covered_files >= 2
    no_episode_signals = not (explicit_count or season_count or numeric_count >= 2 or has_discovery_grammar or (patterned_count >= 2 and unique_pattern_numbers >= 2))
    if count == 1 and no_episode_signals:
        movie_evidence.append(Evidence(
            "media-kind.single-feature",
            "The selection contains one media file and no episodic structure",
            84,
            scope="selection",
            source="file-count",
        ))
        observations.append("Single media file with no episodic structure")
    elif count >= 2 and no_episode_signals:
        movie_evidence.append(Evidence(
            "media-kind.heterogeneous-collection",
            "Multiple media files were found but no episodic numbering/Season structure was detected",
            58,
            scope="selection",
            source="absence-of-episodic-pattern",
        ))
        observations.append("Multiple files, but no episodic pattern")

    # Strong local episodic structure contradicts treating the selection as a
    # movie merely because no series profile exists yet.
    if explicit_count or season_count or numeric_count >= 2 or has_discovery_grammar or (patterned_count >= 2 and unique_pattern_numbers >= 2):
        movie_evidence.append(Evidence(
            "media-kind.movie-contradicted-by-episodes",
            "Repeated episodic structure contradicts the movie baseline",
            90,
            direction=EvidenceDirection.CONTRADICT,
            scope="batch",
            source="episodic-structure",
        ))

    if count == 0:
        resolution = Resolution(
            concern="media-kind",
            confidence=Confidence.UNKNOWN,
            action=ResolutionAction.BLOCK,
            reason="No supported media files were found",
            flags=[RiskFlag(
                "media-kind.no-media",
                "No supported media files were found beneath the selected folder",
                RiskSeverity.BLOCKER,
                "Choose a folder containing supported video media and retry.",
                scope="selection",
            )],
        )
        return MediaKindInference(selected_root, 0, resolution, observations)

    hypotheses = [
        Hypothesis("series", "TV / episodic series", value=MediaKind.SERIES.value, evidence=series_evidence),
        Hypothesis("movie", "Movie / feature media", value=MediaKind.MOVIE.value, evidence=movie_evidence),
    ]
    resolution = resolve_hypotheses("media-kind", hypotheses)

    # Heterogeneous multi-file collections should be reviewable, not blocked.
    # The user can explicitly tell Kurina that the folder is a movie collection.
    if resolution.action is ResolutionAction.BLOCK and count > 0:
        resolution.action = ResolutionAction.ASK
        if resolution.confidence is Confidence.UNKNOWN:
            resolution.confidence = Confidence.LOW
        resolution.reason = "Local evidence is insufficient to choose Series vs Movie automatically"

    return MediaKindInference(selected_root, count, resolution, observations)


__all__ = ["MediaKind", "MediaKindInference", "build_media_kind_inference"]
