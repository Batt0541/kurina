from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from kurina.domain.discovery import (
    BatchFilenameGrammar,
    DiscoveryManifest,
    MediaObservation,
    NumericSpan,
)


_NUMBER_RE = re.compile(r"\d+")
_QUALITY_NUMBERS = {2160, 1080, 720, 576, 540, 480, 360, 264, 265}
_SPACE_RE = re.compile(r"\s+")
_SEP_RE = re.compile(r"[._\-–—]+")
_STRONG_EXPLICIT_EPISODE_MARKER_RE = re.compile(
    r"(?i)(?:\bs[\s._-]*0*\d{1,3}[\s._-]*e[\s._-]*0*\d{1,4}\b|"
    r"\b\d{1,3}[\s._-]*x[\s._-]*0*\d{1,4}\b|"
    r"\b(?:episode|ep)[\s._-]*0*\d{1,4}\b)"
)
_BARE_E_EPISODE_MARKER_RE = re.compile(r"(?i)\be[\s._-]*0*(\d{1,4})\b")



def _path_key(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


def _normalise_shape_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = _SEP_RE.sub(" ", value)
    value = _SPACE_RE.sub(" ", value).strip()
    return value


def _numeric_spans(stem: str) -> Tuple[NumericSpan, ...]:
    rows: List[NumericSpan] = []
    for index, match in enumerate(_NUMBER_RE.finditer(stem)):
        raw = match.group(0)
        try:
            value = int(raw)
        except ValueError:
            continue
        rows.append(NumericSpan(index=index, raw=raw, value=value, start=match.start(), end=match.end()))
    return tuple(rows)


def _candidate_template(stem: str, spans: Sequence[NumericSpan], slot: int, *, prefix_only: bool = False) -> str:
    """Render one candidate numeric slot as ``{episode}`` while preserving
    every other number literally.

    Preserving invariant numbers is what lets Kurina distinguish the real
    episode dimension in names such as ``Albator 84 E01 ... V2``.  If slot 0
    were treated as the episode, the still-varying E01/E02 token would prevent a
    stable template; slot 1 produces one common template across the batch.
    """
    if slot < 0 or slot >= len(spans):
        return ""
    span = spans[slot]
    end = span.end if prefix_only else len(stem)
    fragment = stem[:end]
    # Re-find numeric spans within the fragment so offsets remain straightforward.
    local_spans = _numeric_spans(fragment)
    parts: List[str] = []
    cursor = 0
    for local in local_spans:
        parts.append(fragment[cursor:local.start])
        if local.index == slot:
            parts.append("{episode}")
        else:
            parts.append(local.raw)
        cursor = local.end
    parts.append(fragment[cursor:])
    return _normalise_shape_text("".join(parts))


def _attached_marker(stem: str, span: NumericSpan) -> str:
    before = stem[:span.start]
    match = re.search(r"(?i)([a-z]{1,12})\s*$", before)
    return (match.group(1).casefold() if match else "")


def _is_contiguous(values: Sequence[int]) -> bool:
    unique = sorted(set(int(v) for v in values))
    if len(unique) < 2:
        return False
    return unique == list(range(unique[0], unique[-1] + 1))


def _infer_batch_filename_grammar(observations: Sequence[MediaObservation]) -> Optional[BatchFilenameGrammar]:
    """Infer the changing ordinal dimension of a release *across the batch*.

    This intentionally reasons about a population of filenames rather than
    parsing each filename independently.  Invariant years, series numbers,
    resolution numbers and release revisions therefore become background facts
    instead of competing with the episode ordinal.
    """
    total = len(observations)
    if total < 2:
        return None

    by_numeric_count: Dict[int, List[MediaObservation]] = defaultdict(list)
    for item in observations:
        if item.numeric_spans:
            by_numeric_count[len(item.numeric_spans)].append(item)
    if not by_numeric_count:
        return None

    # Work from the dominant numeric shape. A few extras with unrelated naming
    # should not prevent discovery of the main episodic release grammar.
    numeric_count, cohort = max(by_numeric_count.items(), key=lambda row: len(row[1]))
    cohort_ratio = len(cohort) / max(1, total)
    if len(cohort) < 2 or cohort_ratio < 0.60:
        return None

    candidates: List[Tuple[int, int, str, Dict[Path, int], List[str], bool, bool, float]] = []
    for slot in range(numeric_count):
        values = [item.numeric_spans[slot].value for item in cohort]
        unique = len(set(values))
        if unique < 2:
            continue
        # A changing year or resolution dimension is release metadata, not an
        # episode ordinal. Provider validation would catch it later, but media-
        # kind inference should not become overconfident in the first place.
        if sum(1 for value in values if 1900 <= value <= 2099) / len(values) >= 0.60:
            continue
        if sum(1 for value in values if value in _QUALITY_NUMBERS) / len(values) >= 0.60:
            continue

        full_templates = [
            _candidate_template(item.stem, item.numeric_spans, slot, prefix_only=False)
            for item in cohort
        ]
        prefix_templates = [
            _candidate_template(item.stem, item.numeric_spans, slot, prefix_only=True)
            for item in cohort
        ]
        common_full, full_count = Counter(full_templates).most_common(1)[0]
        common_prefix, prefix_count = Counter(prefix_templates).most_common(1)[0]
        full_ratio = full_count / len(cohort)
        prefix_ratio = prefix_count / len(cohort)

        markers = [_attached_marker(item.stem, item.numeric_spans[slot]) for item in cohort]
        marker, marker_count = Counter(markers).most_common(1)[0]
        marker_ratio = marker_count / len(cohort) if marker else 0.0
        explicit_marker = marker in {"e", "ep", "episode", "part", "pt", "chapter", "chap"}

        contiguous = _is_contiguous(values)
        starts_at_one = min(values) == 1
        unique_ratio = unique / len(cohort)

        # Strongest signal is one stable release grammar around a changing
        # numeric slot.  A stable prefix is enough when episode titles vary after
        # the ordinal.  Explicit E/Ep markers and a clean 1..N sequence add
        # corroboration without being required.
        template_ratio = max(full_ratio, prefix_ratio)
        score = 0
        score += int(round(48 * template_ratio))
        score += int(round(22 * min(1.0, unique_ratio)))
        if contiguous:
            score += 16
        if starts_at_one:
            score += 5
        if explicit_marker and marker_ratio >= 0.60:
            score += 12
        if cohort_ratio >= 0.90:
            score += 8
        elif cohort_ratio >= 0.75:
            score += 4
        score = min(100, score)

        # Guard against years/revision fields in heterogeneous movie folders:
        # the changing slot must either live inside a stable repeated grammar,
        # carry an episode-like marker, or form a clean sequence starting at 1.
        plausible = (
            template_ratio >= 0.60
            or (explicit_marker and marker_ratio >= 0.60)
            or (contiguous and starts_at_one and cohort_ratio >= 0.75)
        )
        if not plausible or score < 60:
            continue

        # Keep only files conforming to the best candidate template. This allows
        # unrelated extras to stay outside the inferred episode grammar.
        use_full = full_ratio >= prefix_ratio
        common_template = common_full if use_full else common_prefix
        mappings: Dict[Path, int] = {}
        for item, rendered_full, rendered_prefix in zip(cohort, full_templates, prefix_templates):
            rendered = rendered_full if use_full else rendered_prefix
            if rendered == common_template:
                mappings[_path_key(item.path)] = item.numeric_spans[slot].value

        reasons = [
            f"{len(mappings)}/{total} media file(s) share one repeated filename grammar",
            f"numeric slot {slot + 1} varies across {len(set(mappings.values()))} distinct value(s)",
        ]
        if contiguous:
            lo, hi = min(mappings.values()), max(mappings.values())
            reasons.append(f"the varying values form a contiguous {lo}–{hi} sequence")
        if explicit_marker and marker:
            reasons.append(f"the varying number is consistently marked by {marker.upper()}")

        candidates.append((
            score,
            slot,
            common_template,
            mappings,
            reasons,
            contiguous,
            starts_at_one,
            len(mappings) / max(1, total),
        ))

    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], len(row[3]), len(set(row[3].values()))), reverse=True)
    best = candidates[0]
    if len(candidates) > 1 and best[0] - candidates[1][0] < 8:
        # Two equally convincing changing numeric dimensions are not a safe
        # episode grammar. The episode layer can still use explicit SxxEyy etc.
        return None

    score, slot, template, mappings, reasons, contiguous, starts_at_one, coverage = best
    return BatchFilenameGrammar(
        label="batch-inferred episode ordinal",
        number_slot=slot,
        episode_numbers=mappings,
        covered_files=len(mappings),
        total_files=total,
        unique_numbers=len(set(mappings.values())),
        contiguous=contiguous,
        starts_at_one=starts_at_one,
        common_template=template,
        coverage_ratio=coverage,
        confidence_score=score,
        reasons=reasons,
    )


def build_discovery_manifest(*, selected_root: Path, files: Sequence[Path]) -> DiscoveryManifest:
    root = selected_root
    observations: List[MediaObservation] = []
    for path in sorted(files):
        try:
            relative = str(path.relative_to(root))
        except ValueError:
            relative = path.name
        observations.append(MediaObservation(
            path=path,
            relative_path=relative,
            stem=path.stem,
            numeric_spans=_numeric_spans(path.stem),
        ))

    grammar = _infer_batch_filename_grammar(observations)
    summary: List[str] = [f"Filesystem discovery found {len(observations)} supported media file(s)"]
    if grammar is not None:
        summary.append(
            f"Inferred repeated filename grammar for {grammar.covered_files}/{grammar.total_files} file(s): "
            f"{grammar.common_template}"
        )
        if grammar.episode_numbers:
            values = sorted(set(grammar.episode_numbers.values()))
            summary.append(
                f"Varying ordinal range: {values[0]}–{values[-1]} ({len(values)} distinct value(s))"
            )
    return DiscoveryManifest(selected_root=root, media=observations, episode_grammar=grammar, observations=summary)


def explicit_episode_marker_count(manifest: DiscoveryManifest) -> int:
    """Count explicit episodic markers without over-trusting a lone ``E01``.

    SxxEyy / 1x01 / Episode / Ep are intrinsically strong. The compact scene
    convention E01 becomes strong only when it repeats with multiple distinct
    ordinals across the collection, which avoids classifying one oddly named
    feature file as a Series from a single token.
    """
    strong = sum(1 for item in manifest.media if _STRONG_EXPLICIT_EPISODE_MARKER_RE.search(item.stem))
    bare_rows = []
    for item in manifest.media:
        match = _BARE_E_EPISODE_MARKER_RE.search(item.stem)
        if match:
            bare_rows.append(int(match.group(1)))
    if len(bare_rows) >= 2 and len(set(bare_rows)) >= 2:
        return strong + len(bare_rows)
    return strong


__all__ = [
    "build_discovery_manifest",
    "explicit_episode_marker_count",
]
