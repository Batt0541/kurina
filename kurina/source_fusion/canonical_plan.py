"""Plan semantic aliases for one ASS document. Never change the document."""
from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
from decimal import Decimal
import json
import re

from kurina.domain.inference import Confidence

from .ass import STYLE_FORMAT
from .ass_document import AssDocument, Diagnostic, Record
from .canonical_models import (CanonicalPlan, CanonicalStyleMapping, EventMapping,
                               Reset, SourceStyle, State, VisualVariant)
from .semantics import Analysis, Moment

VERSION = "plan-v1"
SCHEMA = "ass-v4plus-v1"
STYLE_KEYS = {key.strip().casefold() for key in STYLE_FORMAT.split(",")}


def _variant(record: Record) -> VisualVariant | None:
    # Hash ordered lexical fields, without interpreting numbers or colour values.
    fields = tuple((k, v) for k, v in zip(record.columns, record.values)
                   if k.casefold() != "name")
    if {k.casefold() for k, _ in fields} != STYLE_KEYS - {"name"}:
        return None
    for key, raw in fields:
        key, value = key.casefold(), raw.strip()
        if key == "fontname":
            valid = bool(value)
        elif key.endswith("colour"):
            valid = re.fullmatch(r"&H(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})&?|-?\d+", value)
        elif key == "alignment":
            valid = re.fullmatch(r"[1-9]", value)
        elif key == "borderstyle":
            valid = value in {"1", "3"}
        elif key in {"bold", "italic", "underline", "strikeout"}:
            valid = value in {"0", "-1", "1"}
        elif key in {"fontsize", "scalex", "scaley", "spacing", "angle", "outline", "shadow"}:
            valid = re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value)
            if valid and key in {"fontsize", "scalex", "scaley"}:
                valid = Decimal(value) > 0
            elif valid and key in {"outline", "shadow"}:
                valid = Decimal(value) >= 0
        else:
            valid = re.fullmatch(r"\d+", value)
        if not valid:
            return None
    payload = json.dumps((SCHEMA, fields), separators=(",", ":"), ensure_ascii=True)
    return VisualVariant(SCHEMA, fields, sha256(payload.encode("ascii")).hexdigest())


def _tokens(digests: set[str]) -> dict[str, str]:
    # Expand all participants in a prefix collision, independent of discovery order.
    prefixes = Counter(d[:16] for d in digests)
    return {d: d if prefixes[d[:16]] > 1 else d[:16] for d in sorted(digests)}


def _evidence(document: AssDocument, analysis: Analysis) -> dict[int, Moment]:
    identities = document.phase2_identities(analysis.track)
    expected = {e.line: e for e in analysis.track.events}
    result = {}
    for moment in analysis.moments:
        if (moment.source, moment.language) != (analysis.track.source, analysis.track.language):
            raise ValueError("Semantic evidence belongs to another track")
        for event in moment.events:
            if event.line in result or expected.get(event.line) != event:
                raise ValueError("Duplicate or mismatched semantic component")
            result[event.line] = moment
    if result.keys() != identities.keys():
        raise ValueError("Incomplete semantic evidence")
    return result


def _resets(text: str, assigned: SourceStyle | None, lookup: dict[str, SourceStyle],
            line: int, issues: list[Diagnostic]) -> tuple[Reset, ...]:
    resets = []
    blocks = re.findall(r"\{([^{}]*)\}", text)
    if re.search(r"[{}]", re.sub(r"\{[^{}]*\}", "", text)):
        issues.append(Diagnostic(line, "ambiguous_override", "Unbalanced or nested override braces"))
    for block in blocks:
        for match in re.finditer(r"\\r([^\\]*)", block):
            name = match[1] or None
            target = lookup.get(name) if name else assigned
            resets.append(Reset(name, target.identity if target else None))
            if not target or target.issues:
                issues.append(Diagnostic(line, "unsafe_reset", "Reset target missing, ambiguous or unsupported"))
    return tuple(resets)


def plan_document(document: AssDocument, analysis: Analysis | None) -> CanonicalPlan:
    """Keep proposals local to this document. Missing analysis never yields aliases."""
    diagnostics = list(document.diagnostics)
    by_line = defaultdict(list)
    for issue in document.diagnostics:
        by_line[issue.line].append(issue)
    declarations = [r for r in document.records if r.identity.kind == "style"]
    names = Counter((r.identity.style_name or "").casefold() for r in declarations)
    styles = []
    lookup = {}
    for record in declarations:
        identity = record.identity
        name = identity.style_name or ""
        variant = _variant(record)
        issues = list(by_line[identity.line])
        if not variant or not name:
            issue = Diagnostic(identity.line, "unsupported_style", "Require a complete supported V4+ declaration")
            issues.append(issue)
            diagnostics.append(issue)
        style = SourceStyle(identity, variant, tuple(issues))
        styles.append(style)
        if name and names[name.casefold()] == 1:
            lookup[name] = style

    tokens = _tokens({s.variant.digest for s in styles if s.variant})
    global_issues = tuple(i for i in diagnostics if i.code in {
        "ambiguous_format", "opaque_section", "opaque_record", "duplicate_style",
        "unsupported_style", "malformed"})
    evidence = {}
    if analysis is not None:
        try:
            evidence = _evidence(document, analysis)
        except ValueError as exc:
            issue = Diagnostic(0, "invalid_evidence", str(exc))
            diagnostics.append(issue)
            global_issues += (issue,)

    # Never make a previously dangling reference resolve by adding an alias.
    reserved = set(names)
    for record in document.records:
        if record.identity.kind in ("dialogue", "comment"):
            reserved.add((record.field("style") or "").strip().casefold())
            for block in re.findall(r"\{([^{}]*)\}", record.field("text") or ""):
                reserved.update(n.strip().casefold() for n in re.findall(r"\\r([^\\]+)", block))

    aliases: dict[str, CanonicalStyleMapping] = {}
    events = []
    for record in document.records:
        identity = record.identity
        if identity.kind not in ("dialogue", "comment"):
            continue
        line = identity.line
        name = (record.field("style") or "").strip() or None
        source = lookup.get(name)
        moment = evidence.get(line)
        local = []
        if not source:
            local.append(Diagnostic(line, "unresolved_assignment", "No unique original style"))
        resets = _resets(record.field("text") or "", source, lookup, line, local)
        issues = global_issues + tuple(i for i in by_line[line] if i not in global_issues)
        mapping = None
        if issues or local:
            state = State.BLOCKED
        elif identity.kind == "comment":
            state = State.UNCHANGED
        elif not moment or moment.review or moment.confidence not in (Confidence.HIGH, Confidence.MEDIUM):
            state = State.REVIEW_REQUIRED
            local.append(Diagnostic(line, "review", "Missing or uncertain semantic evidence"))
        else:
            # Declaration ordinal prevents sharing across identical authored definitions.
            token = tokens[source.variant.digest]
            alias = f"{moment.role.value}.V_{token}.S{source.identity.ordinal}"
            if alias.casefold() in reserved:
                state = State.BLOCKED
                local.append(Diagnostic(line, "namespace_collision", "Alias conflicts with an original style or reference"))
            else:
                state = State.ELIGIBLE
                if alias not in aliases:
                    aliases[alias] = CanonicalStyleMapping(source, moment.role, alias)
                mapping = aliases[alias]
        diagnostics.extend(local)
        events.append(EventMapping(identity, name, source, resets, moment, state,
                                   issues + tuple(local), mapping))
    return CanonicalPlan(VERSION, document.digest, tuple(styles),
                         tuple(aliases[k] for k in sorted(aliases)), tuple(events), tuple(diagnostics))
