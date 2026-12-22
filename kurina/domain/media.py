from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .text import normalise_text
from .inference import Confidence, Resolution, RiskFlag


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


@dataclass(frozen=True)
class TrackIdentity:
    """Semantic claims about one observed stream. Track IDs are local only."""
    track: Track
    language: str
    region: str
    role: str
    family: str
    language_confidence: Confidence
    region_confidence: Confidence
    evidence: Tuple[str, ...]
    conflict: bool = False
    release_hint: str = ""

    @property
    def scope_signature(self) -> tuple:
        """Audio masters may differ in year or contributor within one lineage."""
        t = self.track
        variant = self.family if t.type == "audio" and self.family else t.text
        return (t.type, self.language, self.region, self.role, self.family, variant,
                t.codec, t.channels or 0, t.forced, t.hearing_impaired, t.visual_impaired,
                t.commentary, self.conflict, t.default,
                t.language_ietf.lower(), t.language.lower(), self.release_hint)

    @property
    def signature(self) -> tuple:
        """Require the exact variant for persistent preferences."""
        return self.scope_signature + (self.track.text,)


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


@dataclass(frozen=True)
class EpisodeCoordinate:
    source: Tuple[int, int]
    position: int
    canonical: Tuple[int, int]
    provider_id: int
    order: str
    season_title: str
    title: str

    def describe(self):
        return ("Source S%02dE%02d → sequence %d → S%02dE%02d" %
                (*self.source, self.position, *self.canonical) +
                f" · {self.order} · provider ID {self.provider_id} · {self.season_title} · {self.title}")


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

    track_identities: Dict[int, TrackIdentity] = field(default_factory=dict, repr=False)
    excluded_ids: set[int] = field(default_factory=set, repr=False)

    decisions: list = field(default_factory=list, repr=False)
    policy_issues: List[str] = field(default_factory=list)
    coordinate: Optional[EpisodeCoordinate] = None
    numbering_issue: str = ""
    observation_id: str = ""
    exclusion_reasons: Dict[int, str] = field(default_factory=dict)
    superseded_by: Dict[int, int] = field(default_factory=dict)

    @property
    def track_dispositions(self) -> Dict[int, str]:
        """Derived from live plan decisions so subsequent choices cannot go stale."""
        selected = {t.id for t in self.roles.values()}
        pending = {i for a in self.ambiguities if not a.get("unresolved") for i in a["candidate_ids"]}
        dropped = {t.id for t in self.drop_tracks}
        return {i: ("retain" if i in selected else
                    "eligible" if i in pending else
                    "explicitly excluded" if i in self.excluded_ids else
                    "superseded" if i in dropped and i in self.superseded_by else
                    "policy excluded" if i in dropped and i in self.exclusion_reasons else "unresolved")
                for i in self.track_identities}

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
    cache_path: Optional[Path] = None
    order: str = "official"
    episode_ids: Dict[Tuple[int, int], int] = field(default_factory=dict)
    identity_conflicts: set = field(default_factory=set)
    season_names: Dict[int, str] = field(default_factory=dict)
    other_orders: Dict[str, tuple] = field(default_factory=dict)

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

