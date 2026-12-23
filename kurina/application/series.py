from __future__ import annotations

import re
import unicodedata
from dataclasses import replace
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from kurina.domain.identity import EvidenceKind, SeriesIdentityHint
from kurina.domain.text import normalise_text

_GENERIC_SERIES_CONTEXT = {
    "downloads", "download", "movies", "movie", "tv", "television", "shows",
    "series", "media", "video", "videos", "mega", "temp", "tmp", "complete",
    "completed", "incoming", "unsorted", "new", "manga", "anime", "animation",
    "library", "libraries", "collection", "collections",
}

_SEASON_FOLDER_RE = re.compile(
    r"(?i)^(?:season|saison|staffel|temporada|stagione|seizoen|sezon|säsong|sesong|сезон|シーズン|s)\s*0*\d+"
    r"(?:\s*[-–—._:]\s*.*)?$"
)


def clean_series_identity_text(value: str) -> Tuple[str, str]:
    text = unicodedata.normalize("NFC", value or "")
    text = re.sub(r"^[\s._-]*(?:\[[^\]]+\][\s._-]*)+", "", text)
    text = re.sub(r"(?:\s+\[(?!(?:19|20)\d{2}\])[^\]]+\])+$", "", text)
    text = re.sub(r"[._]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -_[]()")
    year = ""
    years = re.findall(r"(?:^|[ (\[])((?:19|20)\d{2})(?=$|[ )\]])", text)
    if years:
        year = years[-1]
        text = re.sub(r"\s*[([]?" + re.escape(year) + r"[)\]]?\s*$", "", text).strip(" -_")
    return text.strip(), year


def series_identity_key(value: str) -> str:
    text = re.sub(r"\((?:19|20)\d{2}\)", " ", value or "")
    text = re.sub(r"\b(?:19|20)\d{2}\b", " ", text)
    return normalise_text(re.sub(r"[^\w]+", " ", text))


def folder_identity_hint(folder: Path, *, ancestor_distance: int = 0) -> Optional[SeriesIdentityHint]:
    name = folder.name.strip()
    norm = normalise_text(name)
    if not name or norm in _GENERIC_SERIES_CONTEXT or _SEASON_FOLDER_RE.fullmatch(name):
        return None
    title, year = clean_series_identity_text(name)
    if not series_identity_key(title):
        return None
    confidence = max(0.55, 0.78 - min(ancestor_distance, 4) * 0.04)
    return SeriesIdentityHint(
        title=title,
        year=year,
        source="folder-path",
        matches=1,
        total=1,
        confidence=confidence,
        kind=EvidenceKind.PATH_COMPONENT,
        path=folder,
        ancestor_distance=ancestor_distance,
    )


def is_generic_series_context(value: str) -> bool:
    return normalise_text(value) in _GENERIC_SERIES_CONTEXT


def is_season_folder(value: str) -> bool:
    return bool(_SEASON_FOLDER_RE.fullmatch(str(value or "").strip()))


def collect_path_identity_hints(folder: Path, max_levels: int = 6) -> List[SeriesIdentityHint]:
    """Walk only the selected path upward, never sibling descendants."""
    result: List[SeriesIdentityHint] = []
    current = folder
    for distance in range(max_levels):
        norm = normalise_text(current.name.strip())
        hint = folder_identity_hint(current, ancestor_distance=distance)
        if hint:
            result.append(hint)
        if norm in _GENERIC_SERIES_CONTEXT or current.parent == current:
            break
        current = current.parent
    return result


def trusted_identity_titles(hints: Iterable[SeriesIdentityHint]) -> List[str]:
    """Ordered, deduplicated local identity titles safe to use as presentation evidence."""
    result: List[str] = []
    seen = set()
    for hint in hints:
        key = series_identity_key(hint.title)
        if key and key not in seen:
            seen.add(key)
            result.append(hint.title)
    return result


# Stop before episode metadata. Keep numbers belonging to the series itself.
PAIR = re.compile(
    r"(?ix)(?<![^\W_])(?:s(?:eason)?[ ._-]*(\d{1,3})[ ._-]*e(?:pisode)?[ ._-]*(\d{1,4})"
    r"|(\d{1,2})[ ._-]*x[ ._-]*(\d{1,4}))(?:v\d+)?(?![^\W_])"
)
ORDINAL = re.compile(r"(?i)(?<![^\W_])(?:episode|ep|e)[ ._-]*(\d{1,4})(?:v\d+)?(?![^\W_])")
_TAG = re.compile(
    r"(?i)(?:^|[ ._-])(?:\d{3,4}[pi]|web(?:[ ._-]?dl)?|blu[ ._-]?ray|bdrip|"
    r"[hx][ ._-]?26[45]|av1|hevc|v\d+|repack|proper)(?=$|[ ._-])"
)


def release_stem(stem: str) -> str:
    """Remove whole release labels before inspecting their contents for numbers."""
    return re.sub(r"^(?:\s*\[[^\]]+\][ ._-]*)+", "", stem)


def explicit_pairs(stem: str) -> Tuple[Tuple[int, int], ...]:
    return tuple((int(m[1] or m[3]), int(m[2] or m[4]))
                 for m in PAIR.finditer(release_stem(stem)))


def filename_hint(path: Path) -> Optional[SeriesIdentityHint]:
    stem = release_stem(path.stem)
    marker = PAIR.search(stem) or ORDINAL.search(stem)
    if not marker:
        return None
    prefix = stem[:marker.start()].rstrip(" ._-")
    prefix = re.sub(r"\[((?:19|20)\d{2})\]", r" (\1)", prefix)
    prefix = re.sub(r"\[[^\]]+\]|\([^)]*\b(?:\d{3,4}p|web|hevc|av1)\b[^)]*\)", " ", prefix, flags=re.I)
    # An unqualified word such as "Web" may be part of a title.
    for tag in _TAG.finditer(prefix):
        if tag.group().strip(" ._-").lower() == "web" and prefix[tag.end():].strip(" ._-"):
            continue
        prefix = prefix[:tag.start()]
        break
    title, year = clean_series_identity_text(prefix)
    key = series_identity_key(title)
    if not key or is_generic_series_context(key) or re.fullmatch(
            r"(?:episode|ep|season|series|show)(?:\s+\d+)?", key):
        return None
    return SeriesIdentityHint(title, year, "filename", 1, 1, 0.98, EvidenceKind.FILENAME, path)


def filename_candidates(folder: Path, files: Iterable[Path]) -> List[SeriesIdentityHint]:
    """Retain competing hypotheses and conflicting years without breaking ties by traversal."""
    buckets = {}
    paths = sorted(files)
    for path in paths:
        hint = filename_hint(path)
        if hint:
            buckets.setdefault(series_identity_key(hint.title), []).append(hint)
    result = []
    for hints in buckets.values():
        years = {h.year for h in hints if h.year}
        if len(years) > 1:
            continue
        count = len(hints)
        result.append(SeriesIdentityHint(
            hints[0].title, next(iter(years), ""), "filename-consensus", count, len(paths),
            min(0.995, 0.90 + 0.095 * count / len(paths)), EvidenceKind.FILENAME_CONSENSUS, folder, 0))
    return sorted(result, key=lambda h: (-h.matches, h.title.casefold()))


def filename_consensus(folder: Path, files: Iterable[Path]) -> Optional[SeriesIdentityHint]:
    candidates = filename_candidates(folder, files)
    if not candidates:
        return None
    top = candidates[0]
    if top.matches / top.total < 0.60 or (len(candidates) > 1 and top.matches == candidates[1].matches):
        return None
    # Only a matching path identity can supply a missing release year.
    for hint in collect_path_identity_hints(folder):
        if hint.year and series_identity_key(hint.title) == series_identity_key(top.title):
            if top.year and top.year != hint.year:
                return None
            return replace(top, year=hint.year)
    return top
