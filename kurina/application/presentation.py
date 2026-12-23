"""Naming projections. Provider evidence and episode identity stay unchanged."""
from dataclasses import dataclass
import re
import unicodedata

from kurina.domain.text import portable_filename_component


@dataclass(frozen=True)
class EpisodePresentation:
    season_title: str
    episode_title: str
    removed_prefix: str
    presentation_title: str
    filename_title: str


def _words(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def _scope_key(text):
    # Keep punctuation inside a scope significant, including apostrophes.
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


_NUMBERED_PART = re.compile(r"(.+?)(?:\s+-\s+|\s*[:–—]\s*)part\s+[1-9]\d*", re.I)


def episode_presentation(season: str, episode: str) -> EpisodePresentation:
    """Prefer the complete folder label, then an exact numbered-part scope."""
    title = episode.strip()
    prefix = ""
    words = _words(season)
    if len(words) >= 2:
        for separator in re.finditer(r"[:–—]|(?<!\S)-|-(?=\s)", title):
            before = title[:separator.start()].strip()
            after = title[separator.end():].strip()
            if _words(before) == words and _words(after) and portable_filename_component(after):
                prefix, title = before, after
                break
    # The caller supplies a trusted season label only when the destination
    # folder carries it. Require a second, delimited occurrence in the title.
    part = _NUMBERED_PART.fullmatch(season.strip()) if not prefix else None
    if part and any(c.isalpha() for c in part[1]):
        scope = _scope_key(part[1])
        for separator in re.finditer(r"[:–—]|\s+-\s+", title):
            before = title[:separator.start()].strip()
            after = title[separator.end():].strip()
            if _scope_key(before) != scope:
                continue
            # A bare or conflicting part designation is not an episode suffix.
            if (not re.match(r"part\s+\d+\b", after, re.I)
                    and _words(portable_filename_component(after))):
                prefix, title = before, after
            break
    return EpisodePresentation(season, episode, prefix, title, portable_filename_component(title))
