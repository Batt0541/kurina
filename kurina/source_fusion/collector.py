"""One private Source Fusion evidence snapshot. No orchestration or publication."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from hashlib import sha256
import os
from pathlib import Path
import secrets
import stat
from tempfile import TemporaryDirectory

from . import cli_evidence as transport, controlled_render, publication, render_validation, renderer_input
from .ass import parse_ass
from .ass_document import parse_document
from .canonical_plan import plan_document
from .canonical_transform import transform
from .collection_pack import Pack, verify
from . import container_extract, container_inspect
from .collection_stream import streaming
from .fallback import Repeat
from .publish import _parent
from .semantics import analyse


SCHEMA = "source-fusion-collection-v1"


@dataclass(frozen=True)
class Track:
    path: Path
    label: str
    language: str


@dataclass(frozen=True)
class Request:
    source: Track
    episode: str
    role: str = "Full"
    peers: tuple[Track, ...] = ()
    focus: tuple[int, ...] = ()
    pack: Pack | None = None
    container: Path | None = None
    output: Path | None = None


@dataclass(frozen=True)
class LiveRequest:
    container: Path
    track_id: int
    episode: str
    label: str = "source"
    language: str | None = None
    role: str | None = None
    external: Path | None = None
    related: bool = False
    expected_digest: str | None = None
    expected_uid: int | None = None
    peers: tuple[Track, ...] = ()
    focus: tuple[int, ...] = ()
    output: Path | None = None


@dataclass(frozen=True)
class Result:
    completeness: str
    pin: str
    verdict: str
    reasons: tuple[str, ...]
    roles: tuple[tuple[str, int], ...]
    provider: str
    binary_digest: str
    destination: Path | None
    payload: bytes = field(repr=False)
    bundle: transport.Bundle = field(repr=False)
    schema: str = SCHEMA


def _digest(path):
    with _parent(path) as directory:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Require regular file")
            digest = sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
            if os.fstat(fd).st_mtime_ns != info.st_mtime_ns:
                raise ValueError("Input changed during hashing")
            return digest.hexdigest()


def _write(path, payload, pin):
    """Exclusive private stage and no-replace installation. Never remove the destination."""
    if path.suffix.lower() != ".json":
        raise ValueError("Expected explicit JSON destination")
    name = ".collection-" + secrets.token_hex(16)
    with _parent(path) as directory:
        parent = os.fstat(directory)
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
            raise ValueError("Require owner-managed destination directory")
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        original = os.fstat(fd)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(fd)
            if not os.path.samestat(original, os.stat(name, dir_fd=directory, follow_symlinks=False)):
                raise OSError("Staging identity changed")
            if _digest(path.parent / name) != pin:
                raise OSError("Staging digest changed")
            os.link(name, path.name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        finally:
            if os.path.samestat(original, os.stat(name, dir_fd=directory, follow_symlinks=False)):
                os.unlink(name, dir_fd=directory)
        os.fsync(directory)
        if not os.path.samestat(original, path.lstat()) or _digest(path) != pin:
            raise OSError("Inspect installed bundle before retrying")


def _tool():
    binary = Path(renderer_input.renderer(os.environ)).resolve(strict=True)
    return _digest(binary)


def _track(item):
    if item.path.suffix.lower() != ".ass" or not item.label.strip() or not item.language.strip():
        raise ValueError("Require ASS, track identifier and language")
    raw = transport.SourcePath(item.path.absolute()).read_bytes()
    return raw, parse_ass(raw.decode("utf-8-sig"), source=item.label, language=item.language)


@streaming()
def collect(request: Request | LiveRequest) -> Result:
    """Inspect by default. An explicit output opts into private JSON installation."""
    if isinstance(request, LiveRequest):
        return _live(request)
    return _collect(request)


@contextmanager
def live_collection(request: LiveRequest):
    """Keep the original private extraction alive for a single trusted consumer."""
    if request.output is not None:
        raise ValueError("Export only after verifying the bundle")

    if request.related and request.external is None:
        raise container_inspect.ContainerError("related_requires_external_ass")
    info = container_inspect.inspect(request.container)
    if request.expected_digest is not None and request.expected_digest != info.identity.digest:
        raise transport.Stale("container_digest_mismatch")
    with container_extract.extract(info, request.track_id, uid=request.expected_uid) as live:
        if live.track.codec_id != "S_TEXT/ASS":
            raise container_inspect.ContainerError("ssa_canonicalization_unsupported")
        language = live.track.language_ietf or live.track.language
        if request.language and request.language not in (live.track.language, live.track.language_ietf):
            raise container_inspect.ContainerError("track_language_mismatch")
        role = "Forced" if live.track.forced else "Full"
        if request.role and request.role != role:
            raise container_inspect.ContainerError("track_flag_mismatch")
        source = Track(request.external or live.subtitle, request.label, request.language or language)
        inner = Request(source, request.episode, role, request.peers, request.focus)
        with streaming():
            result = _collect(inner, live, request.related)
        container_inspect.check(info.path, info.identity)
        yield live, source.path, result


def _live(request):
    with live_collection(replace(request, output=None)) as (live, _, result):
        info = live.inspection
    # Do not release a bundle until all source checks and private cleanup succeeded.
    container_inspect.check(info.path, info.identity)
    if request.output is not None:
        dest = request.output.absolute()
        if ".." in dest.parts:
            raise ValueError("Unsafe destination")
        _write(dest, result.payload, result.pin)
        result = replace(result, destination=dest)
    return result


def _collect(request, live=None, related=False):
    if request.output and (request.output.suffix.lower() != ".json" or ".." in request.output.parts):
        raise ValueError("Require direct JSON destination")
    if not request.episode.strip() or request.role not in ("Full", "Forced"):
        raise ValueError("Invalid episode or role")
    container = request.container.absolute() if request.container else None
    if container and container.suffix.lower() != ".mkv":
        raise ValueError("Expected MKV input")
    identity = _digest(container) if container else ""
    inputs = (request.source, *request.peers)
    snapshots = tuple(_track(item) for item in inputs)
    raw = snapshots[0][0]
    doc = parse_document(raw)
    tracks = tuple(track for _, track in snapshots)
    analysis = analyse(*tracks).tracks[0]
    plan = plan_document(doc, analysis)
    candidate = transform(doc, plan)
    binary = _tool()
    scope = publication.Scope(request.episode, identity, None, None, doc.digest, request.focus)
    assets = ()
    controlled = repeat = proof = None
    with TemporaryDirectory(prefix="kurina-collection-") as work:
        root = Path(work)
        if live is not None:
            scope, assets, pins, proof = container_extract.evidence(
                live, doc, request.episode, request.focus, root, related)
        elif request.pack:
            scope, assets, pins, proof = verify(request.pack, doc, request.source.language,
                                                request.role, request.episode, request.focus,
                                                root, identity)
        host = render_validation.validate(raw, candidate, plan, focus=request.focus)
        if host.state is render_validation.State.BLOCKED:
            raise ValueError("Missing required host render evidence")
        # Extend only the tool identifier, leaving the API, libass and provider fields intact.
        tool, api, library, provider = host.renderer.rsplit(" / ", 3)
        host = replace(host, renderer=" / ".join(
            (f"{tool} sha256={binary} collector={SCHEMA}", api, library, provider)))
        if assets and provider == "fontconfig":
            def render():
                return controlled_render.validate(raw, candidate, plan, root, pins, focus=request.focus)
            controlled = render()
            if controlled.isolated:
                second = render()
                if second != controlled:
                    raise ValueError("Controlled repeat differed")
                repeat = Repeat("first", "second", second)
            elif controlled.verdict is controlled_render.Verdict.BLOCKED:
                # A failed renderer may include private temporary paths in its diagnostic.
                if controlled.reason != "Unverified font provider":
                    controlled = replace(controlled, reason="Controlled validation blocked", comparison=None)
    evidence = publication.Evidence(scope, analysis, tracks[1:], plan, candidate, host, assets,
                                    controlled, repeat=repeat, inventory=proof)
    if live is not None:
        container_inspect.check(live.inspection.path, live.inspection.identity)
    receipt = publication.capture_receipt(evidence)
    bundle = transport.Bundle(scope, evidence, receipt)
    payload = transport.encode(bundle)
    if len(payload) > 256 << 20:
        raise ValueError("Bundle exceeds Phase 3H limit")
    pin = sha256(payload).hexdigest()
    decision = publication.evaluate_publication_readiness(raw, candidate.candidate, scope, evidence, receipt)
    if binary != _tool() or (container and identity != _digest(container)):
        raise ValueError("Tool or container changed")
    for item, (data, _) in zip(inputs, snapshots):
        if transport.SourcePath(item.path.absolute()).read_bytes() != data:
            raise ValueError("Subtitle changed")
    if decision.verdict is publication.Verdict.UNSUPPORTED and any(
            check.code in ("toolchain", "provider", "controlled") for check in decision.checks):
        state = "PROVIDER_UNSUPPORTED"
    elif not controlled:
        state = "MISSING_REQUIRED"
    elif not controlled.associated or not controlled.isolated or not controlled.equal_traces:
        state = "PARTIAL"
    elif not container and live is None:
        state = "MISSING_OPTIONAL"
    else:
        state = "COMPLETE"
    destination = request.output.absolute() if request.output else None
    if destination:
        _write(destination, payload, pin)
    return Result(state, pin, decision.verdict.value,
                  tuple(sorted({c.code for c in decision.checks if c.state is not publication.Verdict.READY})),
                  tuple(sorted(Counter(m.role.value for m in analysis.moments).items())),
                  provider, binary, destination, payload, bundle)
