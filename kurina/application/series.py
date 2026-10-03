from __future__ import annotations

import re
import unicodedata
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
