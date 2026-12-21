"""Experimental, single-document coordination with independently pinned evidence."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from enum import Enum
from hashlib import sha256
from pathlib import Path

from . import publication, publish
from .ass import parse_ass
from .ass_document import parse_document
from .canonical_plan import plan_document
from .canonical_transform import transform
from .semantics import analyse


class Mode(Enum):
    DRY_RUN = "DRY_RUN"
    PUBLISH = "PUBLISH"


class Status(Enum):
    DRY_RUN_COMPLETE = "DRY_RUN_COMPLETE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCKED = "BLOCKED"
    STALE = "STALE"
    UNSUPPORTED = "UNSUPPORTED"
    PUBLISHED = "PUBLISHED"
    REFUSED = "REFUSED"
    FAILED = "FAILED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


@dataclass(frozen=True)
class Request:
    source: Path
    scope: publication.Scope
    evidence: publication.Evidence = field(repr=False)
    receipt: publication.Receipt
    mode: Mode = Mode.DRY_RUN
    destination: Path | None = None


@dataclass(frozen=True)
class Report:
    mode: Mode | None
    status: Status
    reason: str
    source_digest: str | None = None
    candidate_digest: str | None = None
    candidate_length: int | None = None
    roles: tuple[tuple[str, int], ...] = ()
    plan_counts: tuple[tuple[str, int], ...] = ()
    aliases: int = 0
    verdict: publication.Verdict | None = None
    checks: tuple[publication.Check, ...] = ()
    destination: Path | None = None
    attempted: bool = False
    execution: publish.Execution | None = None
    schema: str = "source-fusion-orchestrator-v1"

    @property
    def eligible(self) -> bool:
        return self.verdict is publication.Verdict.READY and self.status not in (
            Status.STALE, Status.FAILED, Status.RECOVERY_REQUIRED)

    @property
    def filesystem_mutated(self) -> bool | None:
        """Unknown if staging may have occurred without a confirmed installation."""
        if not self.attempted:
            return False
        if self.execution is None:
            return None
        if self.execution.installed or self.execution.bytes_written:
            return True
        return False if self.execution.status is publish.Status.REFUSED else None


_DOMAIN = {
    publication.Verdict.REVIEW: Status.REVIEW_REQUIRED,
    publication.Verdict.BLOCKED: Status.BLOCKED,
    publication.Verdict.STALE_EVIDENCE: Status.STALE,
    publication.Verdict.UNSUPPORTED: Status.UNSUPPORTED,
}


def run_source_fusion(request: Request) -> Report:
    return _run(request)


def _run(request: Request, *, checkpoint=None) -> Report:
    """A live caller may add freshness checks, never override a gate."""
    if not isinstance(request, Request) or not isinstance(request.mode, Mode):
        return Report(None, Status.FAILED, "invalid_request")
    report = Report(request.mode, Status.FAILED, "invalid_request")
    if not (isinstance(request.source, Path) and isinstance(request.scope, publication.Scope)
            and isinstance(request.evidence, publication.Evidence)
            and isinstance(request.receipt, publication.Receipt)):
        return report
    if request.mode is Mode.PUBLISH:
        if not isinstance(request.destination, Path):
            return replace(report, reason="destination_required")
        report = replace(report, destination=request.destination)

    evidence = request.evidence
    try:
        raw = request.source.read_bytes()
        digest = sha256(raw).hexdigest()
        report = replace(report, source_digest=digest)
        if digest != request.scope.source:
            return replace(report, status=Status.STALE, reason="source_changed")
        doc = parse_document(raw)
        identity = evidence.analysis.track
        track = parse_ass(raw.decode("utf-8-sig"), source=identity.source, language=identity.language)
        analysis = analyse(track, *evidence.peers).tracks[0]
        roles = Counter(moment.role.value for moment in analysis.moments)
        report = replace(report, roles=tuple(sorted(roles.items())))
        if analysis != evidence.analysis:
            return replace(report, status=Status.STALE, reason="analysis_mismatch")
        plan = plan_document(doc, analysis)
        report = replace(report, aliases=len(plan.aliases),
                         plan_counts=tuple((s.value, n) for s, n in plan.counts.items()))
        if plan != evidence.plan:
            return replace(report, status=Status.STALE, reason="plan_mismatch")
        built = transform(doc, plan)
        candidate = built.candidate
        if type(candidate) is not bytes:
            return replace(report, reason="mutable_candidate")
        pin = sha256(candidate).hexdigest()
        report = replace(report, candidate_digest=pin, candidate_length=len(candidate))
        if built != evidence.transformation or pin != built.candidate_digest:
            return replace(report, status=Status.STALE, reason="candidate_mismatch")

        # Never replace the trusted bundle or mint a receipt from current inputs.
        if request.source.read_bytes() != raw:
            return replace(report, status=Status.STALE, reason="source_changed")
        if checkpoint is not None:
            checkpoint()
        decision = publication.evaluate_publication_readiness(
            raw, candidate, request.scope, evidence, request.receipt)
        if (decision.source_digest != digest or decision.candidate_digest != pin
                or decision.receipt != request.receipt):
            return replace(report, status=Status.STALE, reason="assessment_mismatch")
        report = replace(report, verdict=decision.verdict, checks=decision.checks)
        if decision.verdict is not publication.Verdict.READY:
            return replace(report, status=_DOMAIN[decision.verdict], reason=decision.verdict.value)
        if request.source.read_bytes() != raw:
            return replace(report, status=Status.STALE, reason="source_changed")
        if request.mode is Mode.DRY_RUN:
            return replace(report, status=Status.DRY_RUN_COMPLETE, reason="eligible")
    except OSError:
        return replace(report, reason="source_unreadable")
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
        return replace(report, reason="invalid_input")

    if checkpoint is not None:
        checkpoint(ready=True)
    report = replace(report, attempted=True)
    try:
        execution = publish.publish_candidate(request.source, candidate, decision,
                                              request.destination, evidence=evidence,
                                              receipt=request.receipt)
    except OSError:
        return replace(report, reason="writer_error")
    status = {publish.Status.PUBLISHED: Status.PUBLISHED,
              publish.Status.REFUSED: Status.REFUSED,
              publish.Status.FAILED: Status.FAILED}[execution.status]
    if execution.recovery_required:
        status = Status.RECOVERY_REQUIRED
    return replace(report, status=status, reason=execution.reason, execution=execution)
