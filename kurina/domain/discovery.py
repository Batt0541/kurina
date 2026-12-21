from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class NumericSpan:
    """One numeric token observed in a media filename stem."""

    index: int
    raw: str
    value: int
    start: int
    end: int


@dataclass(frozen=True)
class MediaObservation:
    """Cheap, filesystem-only facts about one media file.

    Discovery deliberately does not open the media container.  It records only
    path/name structure so every later reasoning stage starts from the same
    immutable observation set.
    """

    path: Path
    relative_path: str
    stem: str
    numeric_spans: Tuple[NumericSpan, ...] = ()


@dataclass
class BatchFilenameGrammar:
    """A repeated filename grammar with one inferred ordinal slot.

    Example::

        albator 84 E01 Multi VF VOSTFR V2
        albator 84 E02 Multi VF VOSTFR V2
        ...

    Here ``84`` and ``V2`` are invariant release/title metadata while the second
    numeric slot varies monotonically from 01..22.  ``episode_numbers`` stores
    the inferred ordinal per file without deciding yet whether it is absolute
    numbering or season-relative numbering; that interpretation belongs to the
    episode-identity layer where provider and Season-folder context are known.
    """

    label: str
    number_slot: int
    episode_numbers: Dict[Path, int] = field(default_factory=dict)
    covered_files: int = 0
    total_files: int = 0
    unique_numbers: int = 0
    contiguous: bool = False
    starts_at_one: bool = False
    common_template: str = ""
    coverage_ratio: float = 0.0
    confidence_score: int = 0
    reasons: List[str] = field(default_factory=list)

    def number_for(self, path: Path) -> Optional[int]:
        try:
            key = path.resolve()
        except OSError:
            key = path
        return self.episode_numbers.get(key)


@dataclass
class DiscoveryManifest:
    """One collection-first snapshot shared by Kurina reasoning stages."""

    selected_root: Path
    media: List[MediaObservation] = field(default_factory=list)
    episode_grammar: Optional[BatchFilenameGrammar] = None
    observations: List[str] = field(default_factory=list)
    episode_grammars: Tuple[BatchFilenameGrammar, ...] = ()

    @property
    def grammars(self) -> Tuple[BatchFilenameGrammar, ...]:
        """Include legacy single-grammar manifests without restricting modern coverage."""
        return self.episode_grammars or ((self.episode_grammar,) if self.episode_grammar else ())

    @property
    def files(self) -> List[Path]:
        return [item.path for item in self.media]

    @property
    def media_file_count(self) -> int:
        return len(self.media)

    def episode_ordinal_for(self, path: Path) -> Optional[int]:
        try:
            key = path.resolve()
        except OSError:
            key = path
        for grammar in self.grammars:
            value = grammar.episode_numbers.get(key)
            if value is not None:
                return value
        return None

    @property
    def grammar_coverage(self) -> int:
        return sum(g.covered_files for g in self.grammars)


__all__ = [
    "BatchFilenameGrammar",
    "DiscoveryManifest",
    "MediaObservation",
    "NumericSpan",
]
