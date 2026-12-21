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


def episode_presentation(season: str, episode: str) -> EpisodePresentation:
    """Compare entire season labels at a delimiter. Preserve the original suffix."""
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
    return EpisodePresentation(season, episode, prefix, title, portable_filename_component(title))
