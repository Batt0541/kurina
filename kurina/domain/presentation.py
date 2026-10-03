from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Optional

from .text import canonical_series_library_name, is_latin_presentation_text


class JapaneseNamePreference(str, Enum):
    ROMAJI_THEN_ENGLISH = "romaji_then_english"
    ENGLISH_THEN_ROMAJI = "english_then_romaji"

    @classmethod
    def parse(cls, value: object) -> "JapaneseNamePreference":
        raw = str(value or "").strip().lower().replace("-", "_")
        if raw in {cls.ROMAJI_THEN_ENGLISH.value, "romaji", "romanji", "ja_latn", "japanese_romaji"}:
            return cls.ROMAJI_THEN_ENGLISH
        if raw in {cls.ENGLISH_THEN_ROMAJI.value, "english", "eng"}:
            return cls.ENGLISH_THEN_ROMAJI
        # Backwards-compatible default: established libraries remain English-first
        # unless the user explicitly opts into Romaji-first presentation.
        return cls.ENGLISH_THEN_ROMAJI

    @property
    def label(self) -> str:
        if self is self.ENGLISH_THEN_ROMAJI:
            return "English → Romaji"
        return "Romaji → English"


class PresentationSource(str, Enum):
    TVDB_ENGLISH = "tvdb:eng"
    TRUSTED_IDENTITY_HINT = "identity-hint"
    TVDB_JAPANESE_ROMAJI = "tvdb:jpn-romaji"
    PROVIDER = "provider"


@dataclass(frozen=True)
class PresentationCandidate:
    value: str
    source: PresentationSource
    language: str = ""
    trusted: bool = True

    @property
    def clean_value(self) -> str:
        return canonical_series_library_name(self.value)

    @property
    def safe(self) -> bool:
        return bool(self.trusted and is_latin_presentation_text(self.clean_value))


@dataclass(frozen=True)
class PresentationSelection:
    value: str
    source: PresentationSource
    language: str
    preference: str


def _first_safe(candidates: Iterable[PresentationCandidate]) -> Optional[PresentationCandidate]:
    for candidate in candidates:
        if candidate.safe:
            return candidate
    return None


def choose_series_presentation(
    *,
    original_language: str,
    english_candidates: Iterable[str] = (),
    trusted_identity_hints: Iterable[str] = (),
    japanese_romaji_candidates: Iterable[str] = (),
    provider_candidates: Iterable[str] = (),
    japanese_preference: JapaneseNamePreference = JapaneseNamePreference.ENGLISH_THEN_ROMAJI,
) -> Optional[PresentationSelection]:
    """Select a library-facing title from candidates with explicit provenance.

    For Japanese series, arbitrary Latin localisations are intentionally absent
    from this API.  A title can qualify as romaji only if it came from a trusted
    local identity hint or an explicitly Japanese-tagged provider field.
    """
    english = [
        PresentationCandidate(v, PresentationSource.TVDB_ENGLISH, "en")
        for v in english_candidates if str(v or "").strip()
    ]
    romaji = [
        PresentationCandidate(v, PresentationSource.TRUSTED_IDENTITY_HINT, "ja-Latn")
        for v in trusted_identity_hints if str(v or "").strip()
    ]
    romaji.extend(
        PresentationCandidate(v, PresentationSource.TVDB_JAPANESE_ROMAJI, "ja-Latn")
        for v in japanese_romaji_candidates if str(v or "").strip()
    )

    original = str(original_language or "").strip().lower()
    if original in {"ja", "jpn", "japanese"}:
        groups = (romaji, english) if japanese_preference is JapaneseNamePreference.ROMAJI_THEN_ENGLISH else (english, romaji)
        for group in groups:
            selected = _first_safe(group)
            if selected:
                return PresentationSelection(
                    value=selected.clean_value,
                    source=selected.source,
                    language=selected.language,
                    preference=japanese_preference.value,
                )
        return None

    # Non-Japanese titles may use a trusted local identity before a generic
    # provider name. English remains the strongest language-labelled source.
    non_japanese = english + romaji + [
        PresentationCandidate(v, PresentationSource.PROVIDER, original)
        for v in provider_candidates if str(v or "").strip()
    ]
    selected = _first_safe(non_japanese)
    if not selected:
        return None
    return PresentationSelection(
        value=selected.clean_value,
        source=selected.source,
        language=selected.language,
        preference="provider",
    )
