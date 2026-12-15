"""Private font evidence only. No renderer or installed-font lookup."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from enum import Enum

from .ass_document import AssDocument
from .font_assets import Asset, Face


class State(str, Enum):
    AUTHORITATIVE = "authoritative"
    PARTIAL = "partial"
    LOCAL_UNVERIFIED = "local_unverified"
    UNKNOWN = "unknown"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    CONFLICT = "conflict"


class Kind(str, Enum):
    ORIGINAL = "original_attachment"
    CHECKSUM = "historical_checksum"
    EXTRACTION = "archived_extraction"
    METADATA = "metadata"
    LOCAL = "local"


@dataclass(frozen=True)
class Provenance:
    """Caller-supplied evidence. Verified means independently checked by the caller."""
    path: str
    kind: Kind
    documents: tuple[str, ...] = ()  # ASS SHA-256 values
    verified: bool = False
    historical_checksum: str = ""
    container: str = ""
    track: str = ""
    attachment_id: str = ""
    uid: str = ""
    filename: str = ""
    mime: str = ""
    extraction: str = ""
    confidence: str = ""
    notes: str = ""
    recovered_digest: str = ""  # pin reviewed original/extraction bytes


@dataclass(frozen=True)
class Request:
    document: str
    line: int
    style: str
    origin: str
    authored: str
    weight: int | None
    italic: bool | None

    @property
    def vertical(self):
        return self.authored.strip().startswith("@")

    @property
    def effective(self):
        return self.authored.strip().removeprefix("@").strip()


def _weight(value):
    if value in ("-1", "1"):
        return 700
    if value == "0":
        return 400
    if re.fullmatch(r"[1-9]\d{2}|1000", value):
        return int(value)
    return None


def _italic(value):
    return {"-1": True, "1": True, "0": False}.get(value)


_TAG = re.compile(r"\\(fn|r|[bi](?![a-zA-Z]))([^\\)]*)")


def requests(doc: AssDocument) -> tuple[Request, ...]:
    """Record declarations and event context changes, including repeated inline tags."""
    styles = {}
    out = []
    for row in doc.records:
        if row.identity.kind == "style":
            name = row.identity.style_name or ""
            req = Request(doc.digest, row.identity.line, name, "style", row.field("fontname") or "",
                          _weight((row.field("bold") or "").strip()),
                          _italic((row.field("italic") or "").strip()))
            out.append(req)
            key = name.casefold()
            styles[key] = req if key not in styles else None

    for row in doc.records:
        if row.identity.kind != "dialogue":
            continue
        assigned = (row.field("style") or "").strip()

        def context(name, origin):
            base = styles.get(name.casefold())
            if base:
                return replace(base, line=row.identity.line, origin=origin)
            return Request(doc.digest, row.identity.line, name, origin, "", None, None)

        current = base = context(assigned, "dialogue")
        out.append(current)
        for block in re.findall(r"\{([^{}]*)\}", row.field("text") or ""):
            for tag, raw in _TAG.findall(block):
                arg = raw.strip()
                if tag == "r":
                    current = base = context(arg or assigned, "reset")
                elif tag == "fn":
                    current = replace(current, origin="inline" if arg else "font_reset",
                                      authored=raw if arg else base.authored)
                elif tag == "b":
                    current = replace(current, origin="bold", weight=_weight(arg) if arg else base.weight)
                else:
                    current = replace(current, origin="italic", italic=_italic(arg) if arg else base.italic)
                out.append(current)
    return tuple(out)


def _authority(asset, document, evidence):
    states = set()
    for p in evidence:
        if p.path != asset.path or (p.documents and document not in p.documents):
            continue
        if any(h and h.lower() != asset.digest for h in (p.historical_checksum, p.recovered_digest)):
            return State.CONFLICT
        if p.kind == Kind.LOCAL:
            continue
        linked = p.verified and document in p.documents
        attachment = p.container and p.track and (p.attachment_id or p.uid)
        sufficient = (
            (p.kind == Kind.ORIGINAL and p.recovered_digest and attachment)
            or (p.kind == Kind.CHECKSUM and p.historical_checksum)
            or (p.kind == Kind.EXTRACTION and p.recovered_digest and p.extraction and p.container)
        )
        states.add(State.AUTHORITATIVE if linked and sufficient else State.PARTIAL)
    if State.AUTHORITATIVE in states:
        return State.AUTHORITATIVE
    return State.PARTIAL if states else State.LOCAL_UNVERIFIED


@dataclass(frozen=True)
class Candidate:
    digest: str
    face: Face
    state: State


@dataclass(frozen=True)
class Match:
    state: State
    candidates: tuple[Candidate, ...]


def match(request: Request, assets: tuple[Asset, ...], evidence: tuple[Provenance, ...] = ()) -> Match:
    """Conservative static face matching. Never simulate fallback or styling."""
    if not request.effective or request.weight is None or request.italic is None:
        return Match(State.UNKNOWN, ())
    names = {request.effective.casefold(), request.authored.strip().casefold()}
    found = {}
    incomplete = False
    for asset in assets:
        incomplete |= bool(asset.issues)
        for face in asset.faces:
            aliases = face.families + face.full_names + face.postscript
            if not aliases:
                incomplete = True
                continue
            if names.isdisjoint(n.casefold() for n in aliases):
                continue
            if not face.weight or face.italic is None or face.axes:
                incomplete = True
                continue
            if (request.weight, request.italic) != (face.weight, face.italic):
                continue
            key = asset.digest, face.index
            state = _authority(asset, request.document, evidence)
            rank = (State.LOCAL_UNVERIFIED, State.PARTIAL, State.AUTHORITATIVE, State.CONFLICT)
            if key not in found or rank.index(state) > rank.index(found[key].state):
                found[key] = Candidate(asset.digest, face, state)
    choices = tuple(found[k] for k in sorted(found))
    if any(c.state == State.CONFLICT for c in choices):
        state = State.CONFLICT
    elif len(choices) > 1:
        state = State.AMBIGUOUS
    elif incomplete:
        state = State.UNKNOWN
    else:
        state = choices[0].state if choices else State.MISSING
    return Match(state, choices)


def document_state(matches: tuple[Match, ...]) -> State:
    states = {m.state for m in matches}
    for blocker in (State.CONFLICT, State.AMBIGUOUS):
        if blocker in states:
            return blocker
    if not states or states <= {State.MISSING, State.UNKNOWN}:
        return State.UNKNOWN
    return next(iter(states)) if len(states) == 1 else State.PARTIAL
