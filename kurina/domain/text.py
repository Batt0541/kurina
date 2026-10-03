from __future__ import annotations

import re
import unicodedata

SPACE_RE = re.compile(r"\s+")
SMB_DASH_FILENAME_CHARS = re.compile(r'[:/\\|]+')
SMB_REMOVE_FILENAME_CHARS = re.compile(r'[<>"*]+')
SMB_CONTROL_CHARS = re.compile(r'[\x00-\x1f]')
WINDOWS_RESERVED_COMPONENTS = {
    "CON", "PRN", "AUX", "NUL", "LOCK$",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def normalise_text(value: object) -> str:
    """Case/diacritic-insensitive text used for matching, never presentation."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return SPACE_RE.sub(" ", text).strip().lower()


def is_latin_presentation_text(value: object) -> bool:
    """True when human-facing text contains no alphabetic script except Latin.

    Digits and punctuation are allowed.  This is a *script* predicate only; it
    deliberately says nothing about language provenance.  Calling code must not
    infer that a Latin string is Japanese romaji merely because this returns
    True.
    """
    text = unicodedata.normalize("NFC", str(value or "")).strip()
    if not text:
        return False
    has_content = any(ch.isalnum() for ch in text)
    for ch in text:
        if not ch.isalpha():
            continue
        try:
            name = unicodedata.name(ch)
        except ValueError:
            return False
        if "LATIN" not in name:
            return False
    return has_content


def canonical_series_library_name(value: object) -> str:
    """Presentation title for episodic libraries, excluding a trailing year tag.

    Provider identity may retain disambiguation such as ``Sugar (2024)`` while
    the user's library presentation remains ``Sugar``.  Bare numeric titles such
    as ``1923`` remain untouched.
    """
    text = SPACE_RE.sub(" ", unicodedata.normalize("NFC", str(value or ""))).strip()
    if not text:
        return text
    stripped = re.sub(r"\s*[\(\[]((?:19|20)\d{2})[\)\]]\s*$", "", text).strip(" -_")
    return stripped or text


def portable_filename_component(value: object, *, fallback: str = "") -> str:
    """Readable filename component safe across macOS, SMB/Samba and Windows."""
    text = unicodedata.normalize("NFC", str(value or "")).strip()
    text = text.replace("?!", "!").replace("!?", "!")
    text = re.sub(r"\?(?=\s+\S)", " - ", text)
    text = text.replace("?", "")
    text = text.replace('"', "'")
    text = SMB_DASH_FILENAME_CHARS.sub(" - ", text)
    text = SMB_REMOVE_FILENAME_CHARS.sub("", text)
    text = SMB_CONTROL_CHARS.sub(" ", text)
    text = SPACE_RE.sub(" ", text).strip()
    text = re.sub(r"(?:\s*-\s*){2,}", " - ", text)
    text = SPACE_RE.sub(" ", text).strip().rstrip(". -")
    if not text:
        text = fallback
    if text.upper() in WINDOWS_RESERVED_COMPONENTS:
        text = f"{text} - Media"
    return text
