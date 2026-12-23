from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from .series import ORDINAL, PAIR, release_stem
from .episode_identity import season_context_for_path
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


def _is_contiguous(values: Sequence[int]) -> bool:
    unique = sorted(set(int(v) for v in values))
    if len(unique) < 2:
        return False
    return unique == list(range(unique[0], unique[-1] + 1))


def _ordinal_slot(item: MediaObservation) -> Optional[NumericSpan]:
    """Admit one defensible slot per file. Never infer a slot from technical fields."""
    stem = item.stem
    clean = release_stem(stem)
    offset = len(stem) - len(clean)
    pair = PAIR.search(clean)
    ordinal = ORDINAL.search(clean)
    if pair or ordinal:
        start = pair.start(2 if pair[2] else 4) if pair else ordinal.start(1)
        return next((s for s in item.numeric_spans if s.start == start + offset), None)
    if re.search(r"(?i)\b(?:extras?|bonus|trailer|featurette|sample|preview|specials?)\b", clean):
        return None
    slots = []
    for span in item.numeric_spans:
        if span.start < offset or not 1 <= span.value <= 9999:
            continue
        before, after = stem[:span.start], stem[span.end:]
        if before.rfind("[") > before.rfind("]") or before.rfind("(") > before.rfind(")"):
            continue
        if span.value in _QUALITY_NUMBERS or 1900 <= span.value <= 2099:
            continue
        if re.search(r"(?i)[a-z]$", before) or re.match(r"(?i)(?!v\d)[a-z]", after):
            continue
        slots.append(span)
    return slots[0] if len(slots) == 1 else None


def _cohort_grammars(root: Path, observations: Sequence[MediaObservation]) -> Tuple[BatchFilenameGrammar, ...]:
    groups = defaultdict(list)
    for item in observations:
        span = _ordinal_slot(item)
        if span is not None:
            prefix = _candidate_template(item.stem, item.numeric_spans, span.index, prefix_only=True)
            groups[item.path.parent, span.index, prefix].append((item, span))

    grammars = []
    for (_, slot, prefix), rows in groups.items():
        # Demand a structural anchor for the cohort. Padded 01..09 can
        # corroborate 10..22 without licensing arbitrary franchise numbers.
        first = rows[0][0]
        structural = season_context_for_path(first.path, root) is not None
        if not structural and not any(
            span.raw.startswith("0") or not item.stem[:span.start].strip()
            or PAIR.search(release_stem(item.stem)) or ORDINAL.search(release_stem(item.stem))
            or re.search(r"[-–—]\s*$", item.stem[:span.start]) and item.stem[span.end:].strip().startswith("[")
            for item, span in rows
        ):
            continue
        numbers = {_path_key(item.path): span.value for item, span in rows}
        values = sorted(set(numbers.values()))
        # A partial season may contain only one clearly delimited ordinal.
        if len(values) < 2 and not (
            structural and re.search(r"[-–—]\s*$", first.stem[:rows[0][1].start])
        ):
            continue
        templates = {_candidate_template(item.stem, item.numeric_spans, slot) for item, _ in rows}
        contiguous = _is_contiguous(values)
        reasons = [f"{len(rows)} files share numeric slot {slot + 1} with {len(values)} distinct ordinals"]
        if contiguous:
            reasons.append(f"the varying values form a contiguous {values[0]}–{values[-1]} sequence")
        grammars.append(BatchFilenameGrammar(
            label="cohort episode ordinal", number_slot=slot, episode_numbers=numbers,
            covered_files=len(numbers), total_files=len(observations), unique_numbers=len(values),
            contiguous=contiguous, starts_at_one=values[0] == 1,
            common_template=next(iter(templates)) if len(templates) == 1 else prefix,
            coverage_ratio=len(numbers) / len(observations),
            confidence_score=94 if contiguous else 82, reasons=reasons))
    return tuple(sorted(grammars, key=lambda g: (-g.covered_files, g.common_template)))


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

    grammars = _cohort_grammars(root, observations)
    summary = [f"Filesystem discovery found {len(observations)} supported media file(s)"]
    summary.extend(f"{g.covered_files} files: {g.common_template}" for g in grammars)
    return DiscoveryManifest(selected_root=root, media=observations, observations=summary,
                             episode_grammar=grammars[0] if grammars else None,
                             episode_grammars=grammars)


def explicit_episode_marker_count(manifest: DiscoveryManifest) -> int:
    """Count explicit episodic markers without over-trusting a lone ``E01``.

    SxxEyy / 1x01 / Episode / Ep are intrinsically strong. The compact scene
    convention E01 becomes strong only when it repeats with multiple distinct
    ordinals across the collection, which avoids classifying one oddly named
    feature file as a Series from a single token.
    """
    strong = 0
    bare_rows = []
    for item in manifest.media:
        stem = release_stem(item.stem)
        marker = ORDINAL.search(stem)
        if PAIR.search(stem) or (marker and marker[0].lower().startswith("ep")):
            strong += 1
        elif marker:
            bare_rows.append(int(marker[1]))
    return strong + (len(bare_rows) if len(set(bare_rows)) >= 2 else 0)


__all__ = [
    "build_discovery_manifest",
    "explicit_episode_marker_count",
]
