"""One explicit live container operation. No automatic selection or archive fallback."""
from dataclasses import dataclass, field, replace
from enum import Enum
from hashlib import sha256
from pathlib import Path
import subprocess

from . import cli_evidence as transport, collector, container_extract, container_inspect as mkv
from . import orchestrator as flow

Mode = flow.Mode


class Status(str, Enum):
    READY_DRY_RUN = "READY_DRY_RUN"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCKED = "BLOCKED"
    STALE_EVIDENCE = "STALE_EVIDENCE"
    UNSUPPORTED = "UNSUPPORTED"
    REFUSED = "REFUSED"
    FAILED = "FAILED"
    PUBLISHED = "PUBLISHED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


@dataclass(frozen=True)
class Request:
    live: collector.LiveRequest
    mode: Mode = Mode.DRY_RUN
    destination: Path | None = None
    evidence_output: Path | None = None


@dataclass(frozen=True)
class Result:
    mode: Mode
    status: Status
    reason: str
    track: mkv.Track | None = None
    container_digest: str | None = None
    extraction_digest: str | None = None
    attachment_count: int = 0
    collection: collector.Result | None = field(default=None, repr=False)
    report: flow.Report | None = None
    exported: bool = False
    schema: str = "source-fusion-live-run-v1"


class _Changed(Exception):
    """Propagate a failed live checkpoint through the orchestrator."""


def _validate(request):
    live = request.live
    if not isinstance(live, collector.LiveRequest) or live.output is not None:
        return "use_live_request_and_explicit_evidence_output"
    if type(live.track_id) is not int or live.track_id < 0:
        return "explicit_track_required"
    if not isinstance(request.mode, Mode) or (request.mode is Mode.PUBLISH) != (request.destination is not None):
        return "publish_requires_destination"
    for path, suffix in ((request.destination, ".ass"), (request.evidence_output, ".json")):
        if path is not None and (not isinstance(path, Path) or path.suffix.lower() != suffix
                                 or ".." in path.parts):
            return "invalid_output_path"
    if type(live.peers) is not tuple or type(live.focus) is not tuple:
        return "immutable_inputs_required"
    if not isinstance(live.container, Path) or (live.external is not None and
            (not isinstance(live.external, Path) or ".." in live.external.parts)):
        return "invalid_input_path"
    if any(not isinstance(t, collector.Track) or not isinstance(t.path, Path)
           or ".." in t.path.parts for t in live.peers):
        return "invalid_peer"
    if not live.episode.strip() or not live.label.strip():
        return "episode_and_label_required"
    return None


def _verify(live, collected, bundle, pin, peers, source):
    """Check original bytes and both evidence representations at each handoff."""
    info = live.inspection
    try:
        if (collected.pin != pin or sha256(collected.payload).hexdigest() != pin
                or transport.encode(collected.bundle) != collected.payload
                or transport.encode(bundle) != collected.payload):
            raise _Changed("evidence_changed")
        if collector._tool() != collected.binary_digest:
            raise _Changed("renderer_changed")
        for name, tool in (("mkvmerge", info.tool), ("mkvextract", live.tool)):
            if mkv.discover(name).portable() != tool.portable():
                raise _Changed("tool_changed")
        for path, digest in peers:
            if collector._digest(path) != digest:
                raise _Changed("peer_changed")
        if not transport.source_matches(source, bundle):
            raise _Changed("subtitle_changed")
        container_extract._files(live)
        mkv.check(info.path, info.identity)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        raise _Changed("live_inputs_changed") from exc


def _status(report):
    if report.status is flow.Status.DRY_RUN_COMPLETE:
        return Status.READY_DRY_RUN
    if report.status is flow.Status.STALE:
        return Status.STALE_EVIDENCE
    return Status(report.status.value)


def run(request: Request) -> Result:
    if not isinstance(request, Request) or not isinstance(request.mode, Mode):
        return Result(Mode.DRY_RUN, Status.REFUSED, "invalid_request")
    result = Result(request.mode, Status.REFUSED, "invalid_request")
    stage = "request"
    try:
        problem = _validate(request)
        if problem:
            return replace(result, reason=problem)
        stage = "collection"
        inputs = request.live
        peers = tuple((t.path.absolute(), collector._digest(t.path.absolute())) for t in inputs.peers)
        with collector.live_collection(inputs) as (live, path, collected):
            info = live.inspection
            pin = collected.pin
            result = replace(result, track=live.track, container_digest=info.identity.digest,
                             extraction_digest=live.digest, collection=collected,
                             attachment_count=len(live.attachments))
            stage = "evidence"
            bundle = transport.decode(collected.payload, pin)
            scope = bundle.scope
            association = (None, None) if inputs.related else (str(inputs.track_id), live.digest)
            source = transport.SourcePath(path.absolute())
            if (live.track.id != inputs.track_id
                    or (inputs.expected_uid is not None and live.track.uid != inputs.expected_uid)
                    or (inputs.expected_digest is not None and info.identity.digest != inputs.expected_digest)
                    or scope.focus != inputs.focus
                    or scope.container != info.identity.digest or scope.episode != inputs.episode
                    or (scope.track, scope.extraction) != association
                    or not transport.source_matches(source, bundle)):
                raise _Changed("scope_mismatch")

            def checkpoint(*, ready=False):
                if ready and collected.verdict != "READY":
                    raise _Changed("collector_verdict_mismatch")
                _verify(live, collected, bundle, pin, peers, source)

            if request.evidence_output is not None:
                checkpoint()
                stage = "export"
                collector._write(request.evidence_output.absolute(), collected.payload, pin)
                result = replace(result, exported=True)

            stage = "orchestration"
            destination = request.destination.absolute() if request.destination else None
            action = flow.Request(source, scope, bundle.evidence, bundle.receipt,
                                  request.mode, destination)
            report = flow._run(action, checkpoint=checkpoint)
            result = replace(result, report=report, status=_status(report), reason=report.reason)
            checkpoint(ready=report.status is flow.Status.DRY_RUN_COMPLETE)
        return result
    except (_Changed, transport.Stale) as exc:
        status = Status.STALE_EVIDENCE
        reason = str(exc) if isinstance(exc, _Changed) else "stale_evidence"
    except mkv.ContainerError as exc:
        reason = str(exc)
        if reason == "live_workspace_cleanup_failed":
            status = Status.RECOVERY_REQUIRED
        elif reason.startswith(("missing_", "tool_")):
            status = Status.FAILED
        else:
            status = Status.REFUSED
    except FileExistsError:
        status, reason = Status.REFUSED, "destination_exists"
    except (ValueError, TypeError, OSError, subprocess.SubprocessError, OverflowError, RuntimeError,
            AttributeError, IndexError, KeyError) as exc:
        status, reason = Status.FAILED, stage + "_failed"
        if stage == "export" and isinstance(exc, OSError):
            status, reason = Status.RECOVERY_REQUIRED, "inspect_evidence_destination"
    # Never imply a clean refusal after an installation or uncertain writer outcome.
    if result.report is not None and result.report.filesystem_mutated is not False:
        status = Status.RECOVERY_REQUIRED
        reason = "inspect_destination_" + reason
    return replace(result, status=status, reason=reason)
