from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class Intent(str, Enum):
    REMUX = "remux"
    ASSESS = "assess"
    RECOVER = "recover"


class ScopeType(str, Enum):
    BATCH = "batch"
    SEASON = "season"
    SERIES = "series"


class QualityVerdict(str, Enum):
    PASS = "PASS"
    NEEDS_WORK = "NEEDS_WORK"
    CRITICAL = "CRITICAL"


class ActionKind(str, Enum):
    RENAME = "rename"
    COPY = "copy"
    REMUX = "remux"
    RESOLVE_TRACKS = "resolve_tracks"
    FIND_SOURCE = "find_source"
    VERIFY = "verify"
    NONE = "none"


@dataclass(frozen=True)
class EpisodeRef:
    series_tvdb_id: int
    tvdb_episode_id: Optional[int] = None
    absolute: Optional[int] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    title: str = ""
    order_key: str = "official"


@dataclass
class Issue:
    code: str
    severity: QualityVerdict
    category: str
    message: str
    fixability: str = "review"
    episode: Optional[EpisodeRef] = None
    evidence: List[str] = field(default_factory=list)
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PlannedAction:
    kind: ActionKind
    summary: str
    status: str = "planned"
    episode: Optional[EpisodeRef] = None
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class KurinaSession:
    id: str
    intent: Intent
    target: Path
    series_tvdb_id: Optional[int] = None
    series_name: str = ""
    scope_type: ScopeType = ScopeType.BATCH
    scope_season: Optional[int] = None
    episode_order: str = "auto"
    output_root: Optional[Path] = None
    status: str = "active"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    issues: List[Issue] = field(default_factory=list)
    actions: List[PlannedAction] = field(default_factory=list)
