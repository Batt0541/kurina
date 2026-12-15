"""Immutable planning evidence, without ASS output records."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum

from .ass_document import Diagnostic, Identity
from .semantics import Moment, Role


class State(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCKED = "BLOCKED"
    UNCHANGED = "UNCHANGED"


@dataclass(frozen=True)
class VisualVariant:
    version: str
    fields: tuple[tuple[str, str], ...]
    digest: str


@dataclass(frozen=True)
class SourceStyle:
    identity: Identity
    variant: VisualVariant | None
    issues: tuple[Diagnostic, ...]


@dataclass(frozen=True)
class Reset:
    name: str | None  # None denotes a bare reset to the assigned presentation
    target: Identity | None


@dataclass(frozen=True)
class CanonicalStyleMapping:
    source: SourceStyle
    role: Role
    alias: str


@dataclass(frozen=True)
class EventMapping:
    identity: Identity
    original_name: str | None
    source: SourceStyle | None
    resets: tuple[Reset, ...]
    evidence: Moment | None
    state: State
    issues: tuple[Diagnostic, ...]
    mapping: CanonicalStyleMapping | None = None

    @property
    def planned_name(self) -> str | None:
        return self.mapping.alias if self.mapping else self.original_name


@dataclass(frozen=True)
class CanonicalPlan:
    version: str
    digest: str
    styles: tuple[SourceStyle, ...]
    aliases: tuple[CanonicalStyleMapping, ...]
    events: tuple[EventMapping, ...]
    diagnostics: tuple[Diagnostic, ...]

    @property
    def counts(self) -> dict[State, int]:
        counts = Counter(e.state for e in self.events)
        return {state: counts[state] for state in State}
