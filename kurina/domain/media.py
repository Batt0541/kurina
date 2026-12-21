from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .text import normalise_text
from .inference import Resolution, RiskFlag


@dataclass
class Track:
    id: int
    type: str
    language: str
    language_ietf: str
    name: str
    default: bool
    forced: bool
    commentary: bool
    hearing_impaired: bool
    visual_impaired: bool
    codec: str
    channels: Optional[int]
    num_index_entries: Optional[int]
    raw: dict = field(repr=False)

    @property
    def text(self) -> str:
        return normalise_text(self.name)


@dataclass
class EpisodeIdentity:
    """Library representation of one episode.

    Stable provider episode identity lives in persisted provider/order state;
    season/episode/absolute are representations selected for the current order.
    """
    absolute: Optional[int] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    title: str = ""


@dataclass
class EpisodePlan:
    source: Path
    identity: EpisodeIdentity = field(default_factory=EpisodeIdentity)
    source_season: Optional[int] = None
    hs: bool = False
    output: Optional[Path] = None
    roles: Dict[str, Track] = field(default_factory=dict)
    drop_tracks: List[Track] = field(default_factory=list)
    info: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    incomplete: List[str] = field(default_factory=list)
    metadata_issues: List[str] = field(default_factory=list)
    reviews: List[str] = field(default_factory=list)
    ambiguities: List[dict] = field(default_factory=list, repr=False)
    done_reason: str = ""
    processed_reason: str = ""
    processed_output: Optional[Path] = None
    source_json: Optional[dict] = field(default=None, repr=False)
    copy_only: bool = False
    # v0.8: structured reasoning is claim-scoped and additive.  Existing
    # reviews/warnings remain the compatibility view while new workflows can
    # explain *why* an identity was inferred or blocked.
    identity_resolution: Optional[Resolution] = field(default=None, repr=False)
    risk_flags: List[RiskFlag] = field(default_factory=list, repr=False)

    @property
    def quality_status(self) -> str:
        return "INCOMPLETE" if self.incomplete else "COMPLETE"

    @property
    def status(self) -> str:
        if self.reviews or self.metadata_issues:
            return "REVIEW"
        if self.processed_reason:
            return "PROCESSED"
        if self.incomplete:
            return "INCOMPLETE"
        if self.done_reason:
            return "DONE"
        return "READY"

    @property
    def processable(self) -> bool:
        return self.status in {"READY", "INCOMPLETE"}

    @property
    def reprocessable(self) -> bool:
        return self.status == "PROCESSED"


@dataclass
class TitleDB:
    by_absolute: Dict[int, Tuple[int, int, str]] = field(default_factory=dict)
    by_season_episode: Dict[Tuple[int, int], str] = field(default_factory=dict)
    source: str = "none"
    provider_issues: Dict[Tuple[int, int], str] = field(default_factory=dict)
    conflicting_absolutes: set[int] = field(default_factory=set)

@dataclass(frozen=True)
class ExpectedEpisode:
    """One provider-listed episode used by library completeness assessment."""
    season: int
    episode: int
    title: str
    aired: str = ""
    tvdb_id: Optional[int] = None

    @property
    def key(self) -> str:
        return f"S{self.season:02d}E{self.episode:02d}"

