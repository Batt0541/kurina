from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from kurina.domain.discovery import DiscoveryManifest
from kurina.application.episode_identity import numeric_episode_number, season_context_for_path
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


_BRACKET_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(\d{1,4})(?![A-Za-z0-9])")
_QUALITY_NUMBERS = {2160, 1080, 720, 576, 540, 480, 360, 264, 265}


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

    explicit_count = explicit_episode_marker_count(manifest)
    season_count = 0
    numeric_count = 0
    for path in files:
        if season_context_for_path(path, selected_root) is not None:
            season_count += 1
        if numeric_episode_number(path) is not None:
            numeric_count += 1

    patterned_count = manifest.grammar_coverage
    has_discovery_grammar = bool(manifest.grammars)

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
    if has_discovery_grammar:
        description = f"{patterned_count}/{count} files across {len(manifest.grammars)} release grammars"
        series_evidence.append(Evidence(
            "media-kind.discovery-episode-grammar", description,
            max(g.confidence_score for g in manifest.grammars),
            scope="batch", source="discovery-manifest"))
        observations.append(description)
        legacy_count, distinct = _repeated_numbering_pattern(files)
        if legacy_count >= 2 and distinct >= 2:
            series_evidence.append(Evidence(
                "media-kind.repeated-numbered-release", description, 84,
                scope="batch", source="batch-pattern"))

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

    no_episode_signals = not (explicit_count or season_count or numeric_count >= 2 or has_discovery_grammar)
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
    if explicit_count or season_count or numeric_count >= 2 or has_discovery_grammar:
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
