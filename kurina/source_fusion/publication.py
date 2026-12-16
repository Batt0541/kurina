"""Read-only assessment of one exact candidate against trusted validation receipts."""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from hashlib import sha256
import json
import re

from . import controlled_render as controlled, font_authority as fonts, render_validation as rgb
from .ass import Track
from .ass_document import parse_document
from .canonical_models import CanonicalPlan
from .canonical_plan import plan_document
from .canonical_transform import CandidateTransform, transform
from . import fallback
from .font_assets import Asset
from .semantics import Analysis, analyse


# Bump on incompatible parser, semantics, sampling, trace or authority changes.
SCHEMA = "publication-v4"
RGB_VERSION = "rgb24-gray-ms-v1"


class Verdict(Enum):
    READY = "READY"
    REVIEW = "REVIEW"
    BLOCKED = "BLOCKED"
    STALE_EVIDENCE = "STALE_EVIDENCE"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class Scope:
    episode: str
    container: str
    track: str | None  # None means explicitly unassociated pack evidence
    extraction: str | None
    source: str
    focus: tuple[int, ...] = ()


@dataclass(frozen=True)
class InventoryProof:
    """Trusted collector's full container listing, independent of the renderer subset."""
    scope: Scope
    identification_digest: str
    checksums_digest: str
    # Attachment ID, UID, original name, byte length, checksum.
    entries: tuple[tuple[str, str, str, int, str], ...]


@dataclass(frozen=True)
class Evidence:
    scope: Scope
    analysis: Analysis
    peers: tuple[Track, ...]
    plan: CanonicalPlan
    transformation: CandidateTransform
    host: rgb.RenderValidation
    assets: tuple[Asset, ...]
    controlled: controlled.ControlledRender | None
    schema: str = SCHEMA
    repeat: fallback.Repeat | None = None
    inventory: InventoryProof | None = None


@dataclass(frozen=True)
class Receipt:
    schema: str
    source: str
    candidate: str
    semantics: str
    plan: str
    bundle: str


@dataclass(frozen=True)
class Check:
    code: str
    detail: str
    state: Verdict


@dataclass(frozen=True)
class RenderingInput:
    """One ambiguous request within the receipt's verified episode pack."""
    request: fonts.Request
    attachments: tuple[fonts.Provenance, ...]
    faces: tuple[tuple[str, int], ...]
    equivalent: bool
    detail: str


@dataclass(frozen=True)
class Assessment:
    verdict: Verdict
    checks: tuple[Check, ...]
    source_digest: str
    candidate_digest: str
    receipt: Receipt | None
    host_provider: str | None
    authority: fonts.State | None
    rendering_inputs: tuple[RenderingInput, ...] = ()
    fallbacks: tuple[fallback.Finding, ...] = ()


def _digest(data):
    return sha256(data).hexdigest()


def _fingerprint(value):
    def encode(item):
        if isinstance(item, bytes):
            return {"sha256": _digest(item)}
        fields = vars(item)
        if any(isinstance(v, (list, dict, set, bytearray)) for v in fields.values()):
            raise TypeError("Mutable evidence field")
        return fields
    return _digest(json.dumps(value, default=encode, sort_keys=True, allow_nan=False,
                              separators=(",", ":")).encode())


def capture_receipt(evidence: Evidence) -> Receipt:
    """Pin at the trusted validation boundary. Never re-pin during a freshness check."""
    t = evidence.transformation
    semantic = _fingerprint((evidence.analysis, evidence.peers))
    plan = _fingerprint(evidence.plan)
    bundle = _fingerprint((evidence.schema, evidence.scope, semantic, plan, t,
                           evidence.host, evidence.assets, evidence.controlled, evidence.repeat,
                           evidence.inventory))
    return Receipt(evidence.schema, t.source_digest, t.candidate_digest, semantic, plan, bundle)


class _Rejected(Exception):
    def __init__(self, check):
        self.check = check


def _require(condition, code, detail, state=Verdict.BLOCKED):
    if not condition:
        raise _Rejected(Check(code, detail, state))


def _sha(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _structure(doc, plan):
    sections = [r.section for r in doc.records if r.identity.kind == "section"]
    _require(all(sections.count(name) == 1 for name in ("script info", "v4+ styles", "events"))
             and "fonts" not in sections
             and not any(i.code in {"malformed", "ambiguous_format", "missing_style",
                                    "duplicate_style"} for i in doc.diagnostics),
             "structure", "Invalid ASS layout or unresolved event style")
    _require(not any(i.code in {"unsafe_reset", "ambiguous_override"} for i in plan.diagnostics),
             "reset", "Cannot prove override style resolution")
    aliases = {a.alias for a in plan.aliases}
    _require(aliases and len(aliases) == len(plan.aliases)
             and aliases == {e.mapping.alias for e in plan.events if e.mapping},
             "aliases", "Require unique, referenced aliases")


def _samples(report, evidence, points, controlled_run):
    t = evidence.transformation
    _require(isinstance(report, rgb.RenderValidation), "model", "Unknown render evidence")
    _require((report.source_digest, report.candidate_digest, report.version) ==
             (t.source_digest, t.candidate_digest, RGB_VERSION),
             "render_identity", "Render digests or sampling version changed", Verdict.STALE_EVIDENCE)
    _require(report.state is rgb.State.EQUIVALENT or report.state is rgb.State.UNVERIFIED,
             "render_state", "Renderer failed or reported a mismatch")
    _require(isinstance(report.fonts.status, rgb.FontStatus)
             and report.fonts.status is not rgb.FontStatus.BLOCKED
             and (report.state is rgb.State.EQUIVALENT) ==
             (report.fonts.status is rgb.FontStatus.COMPLETE and not report.reasons),
             "font_context", "Invalid or inconsistent renderer font state")
    tool, api, library, provider = report.renderer.rsplit(" / ", 3)
    _require(tool.startswith("ffmpeg version ") and api and library and
             provider in ("fontconfig", "coretext"), "toolchain", "Unsupported renderer identity",
             Verdict.UNSUPPORTED)
    _require(not controlled_run or provider == "fontconfig", "provider",
             "Controlled evidence requires active fontconfig isolation", Verdict.UNSUPPORTED)
    info = dict(evidence.analysis.track.script_info)
    canvas = tuple(int(info[k]) for k in ("playresx", "playresy"))
    _require(report.canvas == canvas and all(0 < n <= 4096 and n % 2 == 0 for n in canvas),
             "canvas", "Invalid or changed render dimensions")
    _require(points and report.points == points and tuple(s.point for s in report.samples) == points
             and any(s.visible for s in report.samples), "samples", "Incomplete sampling or timestamps")
    _require(all(s.delta == rgb.Metrics(0, 0, 0, 0, None) and _sha(s.source_digest)
                 and s.source_digest == s.candidate_digest for s in report.samples),
             "pixels", "Sampled frames differ or lack exact pixel evidence")
    _require(report.covered_aliases == tuple(sorted(a.alias for a in evidence.plan.aliases))
             and all(any(a.alias in p.reasons for p in points) for a in evidence.plan.aliases),
             "coverage", "Incomplete alias sampling")
    return provider


def _authority(doc, evidence):
    scope, result = evidence.scope, evidence.controlled
    pins = result.provenance
    assets = {a.path: a for a in evidence.assets}
    linked = scope.track is not None
    _require(scope.episode.strip() and _sha(scope.container) and
             ((linked and scope.track.strip() and _sha(scope.extraction)) or
              (not linked and scope.extraction is None)) and result.associated is linked,
             "association", "Container track association differs from reviewed scope")
    _require(pins and len(assets) == len(evidence.assets) == len(pins)
             and set(assets) == {p.path for p in pins}
             and len({p.attachment_id for p in pins}) == len({p.uid for p in pins}) == len(pins),
             "inventory", "Missing or duplicate attachment evidence")
    for p in pins:
        asset = assets[p.path]
        _require(p.verified is True and p.kind is fonts.Kind.ORIGINAL and p.uid and p.attachment_id
                 and p.container == scope.container and p.track == (scope.track or "")
                 and p.extraction == (scope.extraction or "")
                 and p.documents == ((doc.digest,) if linked else ())
                 and not asset.issues and _sha(asset.digest) and p.recovered_digest == asset.digest
                 and (not p.historical_checksum or p.historical_checksum.lower() == asset.digest),
                 "provenance", "Attachment or track does not belong to this source and container")
    requests = fonts.requests(doc)
    _require(result.requested == tuple(dict.fromkeys((r.authored, r.weight, r.italic)
                                                     for r in requests)),
             "requests", "Font request inventory differs")
    matches = []
    # Within one document F1 matching depends only on these request fields.
    variants = {(r.authored, r.weight, r.italic): r for r in requests}
    for request in variants.values():
        match = fonts.match(request, evidence.assets, pins)
        if match.state is fonts.State.AUTHORITATIVE:
            if sum(p.recovered_digest == match.candidates[0].digest for p in pins) > 1:
                match = fonts.Match(fonts.State.AMBIGUOUS, match.candidates)
        matches.append(match)
    return fonts.document_state(tuple(matches)), tuple(zip(variants.values(), matches))


def _rendering_input(request, match, evidence):
    """Called only after validating the pins, both render reports, traces and receipt."""
    result = evidence.controlled
    keys = tuple((c.digest, c.face.index) for c in match.candidates)
    digests = {key[0] for key in keys}
    pins = tuple(p for p in result.provenance if p.recovered_digest in digests)
    copies = tuple(a for a in evidence.assets if a.digest in digests)

    def finding(detail, equivalent=False):
        return RenderingInput(request, pins, keys, equivalent, detail)

    if not result.associated or len(keys) != 1 or len(copies) < 2:
        return finding("No single episode-linked binary and face across all candidates")
    first = copies[0]
    face = match.candidates[0].face
    # F1 deduplicates by digest/index. Revisit every asset, including any
    # duplicate excluded by F1 because its parsed metadata disagreed.
    if (first.length <= 0 or any((a.length, a.faces) != (first.length, first.faces)
                                 for a in copies)
            or tuple(f.index for f in first.faces) != tuple(range(len(first.faces)))
            or not face.unicode_ranges or not face.glyph_count or face.axes):
        return finding("Incomplete or conflicting face metadata or glyph coverage")
    selections = [c for batch in result.original for c in batch.choices
                  if c.selected.family.casefold() == request.effective.casefold()
                  and c.selected.weight == request.weight
                  and c.selected.slant == (100 if request.italic else 0)]
    if not selections or any(c.fallback or c.selected.digest != first.digest
                             or c.selected.index != face.index or c.selected.face != face
                             for c in selections):
        return finding("Controlled request lacks a unique matching binary and face")
    return finding("Distinct attachment UIDs resolve to the same verified rendering input", True)


def _confirmed_absence(evidence, matches, findings, candidate):
    """Only document-level UNKNOWN made entirely of explicit MISSING requests."""
    proof = evidence.inventory
    if not (isinstance(proof, InventoryProof) and proof.scope == evidence.scope
            and evidence.controlled.associated and _sha(proof.identification_digest)
            and _sha(proof.checksums_digest) and matches and findings
            and all(item.equivalent for item in findings)):
        return False
    if any(m.state is not fonts.State.MISSING or m.candidates or r.vertical
           for r, m in matches):
        return False
    requested = {(r.authored, r.weight, r.italic) for r, _ in matches}
    preserved = {(r.authored, r.weight, r.italic) for r in fonts.requests(candidate)}
    observed = {(s.family, s.weight, s.slant == 100) for s in (f.original for f in findings)}
    if requested != preserved or requested != observed:
        return False

    # _authority already verifies the one-to-one pin/asset/track association.
    assets = {a.path: a for a in evidence.assets}
    recovered = tuple((p.attachment_id, p.uid, p.filename, assets[p.path].length,
                       p.recovered_digest) for p in evidence.controlled.provenance)
    if (not proof.entries or sorted(proof.entries) != sorted(recovered)
            or any(not name.strip() or size <= 0 for _, _, name, size, _ in recovered)):
        return False
    # Reject incomplete naming metadata and plausible aliases even if the
    # exact F1 name/weight matcher returned no candidates.
    def key(name):
        return "".join(c for c in name.casefold() if c.isalnum())

    names = {key(r.authored) for r, _ in matches}
    if "" in names:
        return False
    for asset in assets.values():
        for face in asset.faces:
            if not (face.families and face.full_names and face.postscript):
                return False
            for alias in face.families + face.full_names + face.postscript:
                if not alias.strip() or key(alias) in names:
                    return False
    return True


def _policy_checks(result, authority, matches, groups, findings, confirmed):
    for group in groups:
        if group.equivalent:
            yield Check("render_input_equivalent", group.detail, Verdict.READY)
        else:
            yield Check("ambiguous_authority", group.detail, Verdict.REVIEW)
    if confirmed:
        yield Check("unknown_authority_confirmed_absence",
                    "All missing requests preserved under verified controlled fallback", Verdict.READY)
    elif authority is fonts.State.UNKNOWN or any(m.state is fonts.State.UNKNOWN for _, m in matches):
        yield Check("unknown_font_authority", "Static font authority remains unknown", Verdict.REVIEW)
    if not result.associated:
        yield Check("unverified_track_provenance", "No verified episode-local track", Verdict.REVIEW)
    for item in findings:
        code = "controlled_fallback_equivalent" if item.equivalent else "controlled_fallback"
        yield Check(code, item.reason, Verdict.READY if item.equivalent else Verdict.REVIEW)
    diagnostics = tuple(msg.lower() for batch in result.original for _, msg in batch.diagnostics)
    if any("glyph" in msg for msg in diagnostics):
        yield Check("missing_glyph", "Controlled renderer reported missing glyphs", Verdict.REVIEW)
    if any("fallback" in msg for msg in diagnostics):
        yield Check("glyph_fallback", "Controlled renderer reported fallback", Verdict.REVIEW)


def _traces(evidence):
    result = evidence.controlled
    _require(result.isolated is True and result.equal_traces,
             "isolation", "Unverified isolation or divergent font traces")
    w, h = result.comparison.canvas
    limit = max(1, min(32, 64*1024*1024//(w*h*3)))
    times = tuple(p.ms for p in result.comparison.points)
    _require(tuple(b.timestamps for b in result.original) ==
             tuple(times[i:i+limit] for i in range(0, len(times), limit)),
             "batches", "Incomplete or inconsistent selection batches")
    # Do not let inventory order pick one metadata record for a duplicate.
    faces = {(a.digest, face.index, face) for a in evidence.assets for face in a.faces}
    for batch in result.original:
        for choice in batch.choices:
            s = choice.selected
            _require(s.face and (s.digest, s.index, s.face) in faces
                     and s.file.startswith(s.digest + ".")
                     and (not s.face.postscript or s.reported_name in s.face.postscript),
                     "selection", "Selected face outside the verified pack")
            names = s.face.families + s.face.full_names + s.face.postscript
            _require(choice.fallback is True or (choice.fallback is False and
                     s.family.casefold() in {n.casefold() for n in names}),
                     "fallback", "Selection omits a family substitution")
    expected, reason = controlled._decide(result.comparison, result.original, result.candidate,
                                          evidence.plan.aliases, result.associated)
    _require(result.verdict is expected and expected not in (controlled.Verdict.BLOCKED,
                                                             controlled.Verdict.CONTROLLED_MISMATCH),
             "controlled", reason)
    clean = expected is controlled.Verdict.CONTROLLED_EQUIVALENT
    return Check(expected.value, reason, Verdict.READY if clean else Verdict.REVIEW)


def evaluate_publication_readiness(source: bytes, candidate: bytes, scope: Scope,
                                   evidence: Evidence, receipt: Receipt) -> Assessment:
    """Assess caller-supplied current bytes. Never render, persist or repair."""
    checks = []
    provider = authority = None
    groups = ()
    findings = ()
    src = _digest(source) if type(source) is bytes else ""
    dst = _digest(candidate) if type(candidate) is bytes else ""

    def passed(code, detail):
        checks.append(Check(code, detail, Verdict.READY))

    try:
        _require(src and dst and scope and evidence and receipt and evidence.analysis
                 and evidence.plan and evidence.transformation and evidence.host,
                 "missing", "Required immutable evidence is missing")
        t = evidence.transformation
        _require(src == scope.source == receipt.source == evidence.plan.digest == t.source_digest,
                 "source", "Source changed since analysis", Verdict.STALE_EVIDENCE)
        _require(scope == evidence.scope, "scope", "Episode or track context changed",
                 Verdict.STALE_EVIDENCE)
        _require(dst == receipt.candidate == t.candidate_digest and candidate == t.candidate,
                 "candidate", "Candidate changed since validation", Verdict.STALE_EVIDENCE)
        _require(isinstance(evidence, Evidence) and isinstance(scope, Scope)
                 and isinstance(receipt, Receipt) and isinstance(evidence.analysis, Analysis)
                 and isinstance(t, CandidateTransform) and isinstance(evidence.plan, CanonicalPlan),
                 "model", "Unknown input model")
        _require(type(t.candidate) is bytes and type(t.replayed) is bool,
                 "immutable", "Require immutable candidate bytes and a known replay state")
        _require(SCHEMA == receipt.schema == evidence.schema, "schema", "Obsolete evidence version",
                 Verdict.STALE_EVIDENCE)
        passed("identity", "Current source and candidate match the validated digests")
        doc = parse_document(source)
        analysis = evidence.analysis
        doc.phase2_identities(analysis.track)
        _require(analyse(analysis.track, *evidence.peers).tracks[0] == analysis,
                 "semantics", "Semantic evidence does not replay", Verdict.STALE_EVIDENCE)
        plan = plan_document(doc, analysis)
        _require(plan == evidence.plan, "plan", "Canonical plan changed", Verdict.STALE_EVIDENCE)
        passed("semantics", "Source-bound analysis replayed")
        passed("plan", "Canonical plan reproduced from that analysis")
        parsed = parse_document(candidate)
        _structure(parsed, plan)
        passed("structure", "Sections and style references resolve")
        replay = transform(parsed, plan, original=doc)
        _require(replace(replay, replayed=t.replayed) == t and transform(doc, plan).candidate == candidate,
                 "transform", "Candidate differs from deterministic Phase 3C output")
        passed("scope", "Only cloned aliases and eligible Style tokens changed")
        passed("preservation", "All unresolved records, comments and physical layout preserved")
        passed("aliases", "Unique referenced aliases reproduce authored definitions")
        _require(doc.encoding == "utf-8", "encoding", "Phase 3D requires UTF-8", Verdict.UNSUPPORTED)
        points = rgb.select_points(analysis.track, plan, focus=scope.focus)
        provider = _samples(evidence.host, evidence, points, False)
        passed("host", "Exact host samples and alias coverage")
        result = evidence.controlled
        _require(result, "controlled", "Prior controlled evidence required",
                 Verdict.UNSUPPORTED if provider == "coretext" else Verdict.BLOCKED)
        _require(isinstance(result, controlled.ControlledRender), "model", "Unknown controlled evidence")
        _require((result.source_digest, result.candidate_digest) == (src, dst),
                 "controlled_identity", "Stale controlled evidence", Verdict.STALE_EVIDENCE)
        if result.verdict is controlled.Verdict.BLOCKED and result.reason == "Unverified font provider":
            raise _Rejected(Check("provider", result.reason, Verdict.UNSUPPORTED))
        _require(result.comparison, "controlled", "Missing controlled samples")
        _samples(result.comparison, evidence, points, True)
        authority, matches = _authority(doc, evidence)
        _require(authority is not fonts.State.CONFLICT, "authority", "Conflicting F1 evidence")
        passed("pack", "Verified attachment inventory for the specified container")
        if result.associated:
            passed("provenance", "Track association verified")
        decision = _traces(evidence)
        _require(capture_receipt(evidence) == receipt, "receipt", "Validation evidence changed",
                 Verdict.STALE_EVIDENCE)
        passed("freshness", "Evidence matches the independently retained receipt")
        groups = tuple(_rendering_input(request, match, evidence) for request, match in matches
                       if match.state is fonts.State.AMBIGUOUS)
        _require(authority is not fonts.State.AMBIGUOUS or groups,
                 "ambiguity", "Missing ambiguity evidence")
        findings = fallback.assess(result, evidence.repeat, evidence.assets, matches)
        # Keep the original F3 verdict in the record. Only the gate's
        # interpretation of fully evidenced missing-family substitutions changes.
        if (result.verdict is controlled.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK
                and findings and all(item.equivalent for item in findings)):
            decision = replace(decision, state=Verdict.READY)
        checks.append(decision)
        confirmed = (authority is fonts.State.UNKNOWN and decision.state is Verdict.READY
                     and _confirmed_absence(evidence, matches, findings, parsed))
        checks.extend(_policy_checks(result, authority, matches, groups, findings, confirmed))
    except _Rejected as exc:
        checks.append(exc.check)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        checks.append(Check("invalid", f"Malformed or inconsistent evidence: {exc}", Verdict.BLOCKED))
    # A successful group never clears an earlier review or failed prerequisite.
    verdict = next((c.state for c in reversed(checks) if c.state is not Verdict.READY), Verdict.READY)
    return Assessment(verdict, tuple(checks), src, dst, receipt, provider, authority, groups, findings)
