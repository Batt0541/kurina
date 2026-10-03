from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional


class EvidenceKind(str, Enum):
    FILENAME = "filename"
    FILENAME_CONSENSUS = "filename-consensus"
    PATH_COMPONENT = "path-component"
    PROVIDER_ALIAS = "provider-alias"
    USER_DECISION = "user-decision"


@dataclass(frozen=True)
class SeriesIdentityHint:
    """One scoped piece of evidence about a series identity.

    A hint carries provenance.  This is intentionally different from a plain
    string so an unrelated sibling path can never become indistinguishable from
    a filename or direct ancestor signal.
    """

    title: str
    year: str = ""
    source: str = ""
    matches: int = 0
    total: int = 0
    confidence: float = 0.0
    kind: EvidenceKind = EvidenceKind.PATH_COMPONENT
    path: Optional[Path] = None
    ancestor_distance: Optional[int] = None


@dataclass(frozen=True)
class ProviderSeriesIdentity:
    provider: str
    provider_series_id: int
    provider_name: str
    original_language: str = ""

    def __post_init__(self) -> None:
        if not self.provider.strip():
            raise ValueError("provider is required")
        if int(self.provider_series_id) <= 0:
            raise ValueError("provider_series_id must be positive")
