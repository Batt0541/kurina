"""Experimental, memory-only ASS candidate construction and structural checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256

from .ass import parse_ass
from .ass_document import AssDocument, Diagnostic, Identity, Record, parse_document
from .canonical_models import CanonicalPlan, State
from .canonical_plan import VERSION as PLANNER_VERSION, plan_document
from .semantics import Analysis

VERSION = "candidate-v1"


class CandidateError(ValueError):
    """The source, plan or candidate failed structural validation. No result returned."""


@dataclass(frozen=True)
class Difference:
    source: Identity  # original event, or declaration cloned for this insertion
    candidate_line: int
    column: str
    alias: str


@dataclass(frozen=True)
class CandidateTransform:
    source_digest: str
    planner_version: str
    candidate: bytes = field(repr=False)
    candidate_digest: str
    differences: tuple[Difference, ...]
    unchanged_records: int
    diagnostics: tuple[Diagnostic, ...]
    replayed: bool
    transform_version: str = VERSION

    @property
    def aliases_inserted(self) -> int:
        return sum(d.column == "Name" for d in self.differences)

    @property
    def references_changed(self) -> int:
        return len(self.differences) - self.aliases_inserted


def _bind(doc: AssDocument, plan: CanonicalPlan) -> Record:
    if plan.version != PLANNER_VERSION or plan.digest != doc.digest:
        raise CandidateError("Unsupported planner version or stale source digest")
    raw = doc.reconstruct()
    if parse_document(raw) != doc:
        raise CandidateError("Physical records do not match source bytes")
    sections = [r for r in doc.records if r.identity.kind == "section" and r.section == "v4+ styles"]
    styles = [r for r in doc.records if r.identity.kind == "style"]
    if len(sections) != 1 or not styles:
        raise CandidateError("Require one identifiable V4+ Styles section with declarations")
    fatal = {"duplicate_style", "ambiguous_format", "malformed", "unsupported_style",
             "invalid_evidence", "namespace_collision"}
    for issue in plan.diagnostics:
        if issue.code in fatal:
            raise CandidateError(f"Line {issue.line}: {issue.reason}")
    anchor = styles[-1]
    if plan.aliases and not anchor.ending:
        raise CandidateError("No line terminator available after the final style")
    if any(r.columns != anchor.columns for r in styles):
        raise CandidateError("Multiple style layouts cannot share one insertion point")

    # Rebuild the plan from its original evidence, never from candidate semantics.
    # This checks all physical identities, variants, assignments and reset edges.
    moments = {}
    for event in plan.events:
        m = event.evidence
        if m is not None:
            if not m.events:
                raise CandidateError("Empty semantic evidence")
            moments[m.events[0].line] = m
    analysis = None
    if moments:
        first = next(iter(moments.values()))
        track = parse_ass(raw[len(doc.bom):].decode(doc.encoding),
                          source=first.source, language=first.language)
        analysis = Analysis(track, tuple(moments.values()))
    if plan_document(doc, analysis) != plan:
        raise CandidateError("Inconsistent source identities, alias inventory or event mappings")
    names = {r.identity.style_name.casefold() for r in styles}
    for mapping in plan.aliases:
        if mapping.alias.casefold() in names:
            raise CandidateError("Duplicate or occupied alias")
        names.add(mapping.alias.casefold())
    return anchor


def _substitute(record: Record, column: str, alias: str, encoding: str) -> bytes:
    """Splice only the encoded name token, leaving even surrounding spaces intact."""
    index = tuple(c.casefold() for c in record.columns).index(column.casefold())
    value = record.values[index]
    prefix = record.raw.decode(encoding).partition(":")[0] + ":"
    prefix += "".join(v + "," for v in record.values[:index])
    prefix += value[:len(value) - len(value.lstrip())]
    start = len(prefix.encode(encoding))
    stop = start + len(value.strip().encode(encoding))
    return record.raw[:start] + alias.encode(encoding) + record.raw[stop:]


def _assemble(doc: AssDocument, plan: CanonicalPlan, anchor: Record) -> bytes:
    edits = {e.identity.line: e.mapping.alias for e in plan.events if e.state == State.ELIGIBLE}
    parts = [doc.bom]
    for record in doc.records:
        alias = edits.get(record.identity.line)
        parts.append(_substitute(record, "Style", alias, doc.encoding) if alias else record.raw)
        if record is anchor:
            for mapping in plan.aliases:
                source = doc.records[mapping.source.identity.line - 1]
                clone = _substitute(source, "Name", mapping.alias, doc.encoding)
                parts.append(clone[:-len(source.ending.encode(doc.encoding))] + anchor.ending.encode(doc.encoding))
    return b"".join(parts)


def _check_field(before: Record, after: Record, column: str, alias: str,
                 ending: str, encoding: str) -> Difference:
    """Independently verify parsed fields, lexical padding, prefix and terminator."""
    if (before.identity.kind, before.columns, before.section) != (
            after.identity.kind, after.columns, after.section) or after.ending != ending:
        raise CandidateError(f"Unexpected record layout at source line {before.identity.line}")
    old = before.field(column)
    expected = old.replace(old.strip(), alias, 1)
    values = tuple(expected if key.casefold() == column.casefold() else value
                   for key, value in zip(before.columns, before.values))
    if after.values != values or before.raw.decode(encoding).partition(":")[0] != (
            after.raw.decode(encoding).partition(":")[0]):
        raise CandidateError(f"Unplanned field change at source line {before.identity.line}")
    return Difference(before.identity, after.identity.line, column, alias)


def _validate(doc: AssDocument, plan: CanonicalPlan, anchor: Record,
              candidate: bytes) -> tuple[Difference, ...]:
    parsed = parse_document(candidate)
    if (parsed.encoding, parsed.bom, parsed.final_newline) != (doc.encoding, doc.bom, doc.final_newline):
        raise CandidateError("Encoding, BOM or final newline changed")
    if len(parsed.records) != len(doc.records) + len(plan.aliases):
        raise CandidateError("Unexpected candidate record count")
    # Removing the insertion must restore exact physical order, including comments.
    cut = anchor.identity.line
    end = cut + len(plan.aliases)
    originals = parsed.records[:cut] + parsed.records[end:]
    changes = []
    for mapping, clone in zip(plan.aliases, parsed.records[cut:end]):
        source = doc.records[mapping.source.identity.line - 1]
        changes.append(_check_field(source, clone, "Name", mapping.alias, anchor.ending, doc.encoding))

    names = {r.identity.style_name: r for r in parsed.records if r.identity.kind == "style"}
    events = {e.identity.line: e for e in plan.events}
    for before, after in zip(doc.records, originals):
        event = events.get(before.identity.line)
        if event and event.state == State.ELIGIBLE:
            if before.identity.kind != "dialogue" or event.planned_name not in names:
                raise CandidateError("Invalid eligible reference")
            changes.append(_check_field(before, after, "Style", event.planned_name,
                                        before.ending, doc.encoding))
        elif before.raw != after.raw:
            raise CandidateError(f"Unexpected change at source line {before.identity.line}")
        if event:
            for reset in event.resets:
                if reset.name is None:
                    continue  # bare reset inherits the verified clone or unchanged style
                target = names.get(reset.name)
                # Insertions follow every original style, so original style lines
                # and their raw fingerprints must still identify the same target.
                if target and target.identity.line > cut:
                    raise CandidateError("Alias captured a named reset")
                identity = doc.records[target.identity.line - 1].identity if target else None
                if identity != reset.target:
                    raise CandidateError(f"Reset binding changed at line {before.identity.line}")
    return tuple(changes)


def transform(document: AssDocument, plan: CanonicalPlan, *,
              original: AssDocument | None = None) -> CandidateTransform:
    """For replay supply the exact original alongside the parsed first candidate."""
    source = original if original is not None else document
    anchor = _bind(source, plan)
    if original is None:
        candidate = _assemble(source, plan, anchor)
    else:
        candidate = document.reconstruct()
        if sha256(candidate).hexdigest() != document.digest:
            raise CandidateError("Stale replay document")
    changes = _validate(source, plan, anchor, candidate)
    return CandidateTransform(source.digest, plan.version, candidate, sha256(candidate).hexdigest(),
                              changes, len(source.records) - plan.counts[State.ELIGIBLE],
                              plan.diagnostics, original is not None)
