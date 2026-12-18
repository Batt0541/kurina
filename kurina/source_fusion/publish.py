"""Experimental single-candidate ASS publication into a caller-managed directory."""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import os
from pathlib import Path
import secrets
import stat

from .publication import Assessment, Evidence, Receipt, SCHEMA, Verdict, capture_receipt


class Status(str, Enum):
    PUBLISHED = "PUBLISHED"
    REFUSED = "REFUSED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class Execution:
    status: Status
    reason: str
    destination: str
    source_digest: str | None
    candidate_digest: str | None
    output_digest: str | None
    bytes_written: int  # staging bytes, even if installation did not succeed
    verdict: Verdict | None
    receipt: Receipt | None
    installed: bool  # link call completed; later path ownership may change
    verified: bool
    recovery_required: bool
    schema: str = "ass-publication-v1"
    method: str = "same-directory-link-no-replace"


class _Refuse(Exception):
    pass


def _path(value, reason):
    try:
        raw = os.fspath(value)
        if (not isinstance(raw, str) or not raw.startswith("/") or "\0" in raw
                or any(part in ("", ".", "..") for part in raw.split("/")[1:])):
            raise _Refuse(reason)
        return Path(raw)
    except TypeError:
        raise _Refuse(reason) from None


@contextmanager
def _parent(path):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, flags, dir_fd=fd)
            prior, fd = fd, child
            os.close(prior)
        yield fd
    finally:
        os.close(fd)


def _identity(info):
    return info.st_dev, info.st_ino


def _entry(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _read(directory, name, expected):
    info = _entry(directory, name)
    if not info or not stat.S_ISREG(info.st_mode) or _identity(info) != expected:
        raise _Refuse("file_identity_changed")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or _identity(before) != expected:
            raise _Refuse("file_identity_changed")
        digest = sha256()
        length = 0
        while chunk := os.read(fd, 1024*1024):
            digest.update(chunk)
            length += len(chunk)
        after = os.fstat(fd)
        if (before.st_mtime_ns != after.st_mtime_ns or before.st_size != length
                or after.st_size != length or not os.path.samestat(after, os.stat(
                    name, dir_fd=directory, follow_symlinks=False))):
            raise _Refuse("file_changed_during_read")
        return digest.hexdigest(), length
    finally:
        os.close(fd)


def _source(path, expected, digest):
    with _parent(path) as directory:
        info = _entry(directory, path.name)
        if not info or not stat.S_ISREG(info.st_mode):
            raise _Refuse("unsafe_source")
        identity = _identity(info)
        if expected is not None and expected != identity:
            raise _Refuse("source_identity_changed")
        if _read(directory, path.name, identity)[0] != digest:
            raise _Refuse("source_digest_mismatch")
        return identity


def _fresh(assessment, evidence, receipt):
    # The caller retains the original gate result and independent receipt.
    # Fingerprinting checks freshness without replaying the transformation.
    if (not isinstance(receipt, Receipt) or not isinstance(evidence, Evidence)
            or receipt.schema != SCHEMA or evidence.schema != SCHEMA
            or assessment.receipt != receipt or assessment.source_digest != receipt.source
            or assessment.candidate_digest != receipt.candidate
            or capture_receipt(evidence) != receipt):
        raise _Refuse("stale_evidence")
    required = {"identity", "semantics", "plan", "structure", "scope", "preservation",
                "aliases", "host", "pack", "provenance", "freshness"}
    if (not required.issubset(c.code for c in assessment.checks)
            or any(c.state is not Verdict.READY for c in assessment.checks)):
        raise _Refuse("invalid_assessment")


def _same_parent(path, directory):
    with _parent(path) as current:
        if not os.path.samestat(os.fstat(current), os.fstat(directory)):
            raise _Refuse("directory_changed")


def _cleanup(directory, name, identity):
    # Only the private staging name is ever removed. Never unlink the public path.
    info = _entry(directory, name)
    if info is not None:
        if _identity(info) != identity:
            raise _Refuse("staging_identity_changed")
        os.unlink(name, dir_fd=directory)


def publish_candidate(source: Path, candidate: bytes, assessment: Assessment,
                      destination: Path, *, evidence: Evidence, receipt: Receipt) -> Execution:
    """Require trusted in-process Phase 3E inputs and explicit absolute paths.

    The install is the commit point. A subsequent verification or durability
    failure requires review of the installed name, never a blind rollback.
    """
    verdict = assessment.verdict if isinstance(assessment, Assessment) else None
    src = output = None
    digest = sha256(candidate).hexdigest() if type(candidate) is bytes else None
    name = str(destination) if isinstance(destination, (str, Path)) else ""
    written = 0
    installed = install_possible = pending = verified = False
    status, reason = Status.REFUSED, "not_ready"
    try:
        if verdict is not Verdict.READY:
            raise _Refuse("stale_evidence" if verdict is Verdict.STALE_EVIDENCE else "not_ready")
        if not candidate or digest is None or digest != assessment.candidate_digest:
            raise _Refuse("candidate_digest_mismatch")
        reason = "invalid_evidence"
        _fresh(assessment, evidence, receipt)
        if candidate != evidence.transformation.candidate:
            raise _Refuse("candidate_digest_mismatch")
        if (os.name != "posix" or not hasattr(os, "O_NOFOLLOW")
                or not hasattr(os, "O_DIRECTORY")):
            raise _Refuse("unsupported_platform")
        source = _path(source, "unsafe_source")
        target = _path(destination, "unsafe_destination")
        name = str(target)
        if target.suffix.lower() != ".ass":
            raise _Refuse("unsafe_destination")
        src = receipt.source
        reason = "unsafe_source"
        source_id = _source(source, None, src)
        reason = "unsafe_destination"
        with ExitStack() as stack:
            directory = stack.enter_context(_parent(target))
            parent = os.fstat(directory)
            if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
                raise _Refuse("unmanaged_directory")
            if not parent.st_mode & stat.S_IWUSR:
                raise _Refuse("destination_not_writable")
            prior = _entry(directory, target.name)
            if prior is not None:
                if _identity(prior) == source_id:
                    raise _Refuse("source_destination_collision")
                raise _Refuse("destination_exists" if stat.S_ISREG(prior.st_mode)
                              else "unsafe_destination")

            status, reason = Status.FAILED, "temp_create_failed"
            temp = ".kurina-" + secrets.token_hex(16) + ".tmp"
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
            stack.callback(os.close, fd)
            pending = True
            identity = _identity(os.fstat(fd))
            try:
                # Unbuffered descriptor writes have no userspace flush step.
                reason = "write_failed"
                written = os.write(fd, candidate)
                if written != len(candidate):
                    raise _Refuse("short_write")
                reason = "fsync_failed"
                os.fsync(fd)
                reason = "recheck_failed"
                _fresh(assessment, evidence, receipt)
                _source(source, source_id, src)
                _same_parent(target, directory)
                reason = "temp_verification_failed"
                before = os.fstat(fd)
                if _read(directory, temp, identity) != (digest, len(candidate)):
                    raise _Refuse("temp_digest_mismatch")
                info = _entry(directory, temp)
                if (not info or _identity(info) != identity or info.st_nlink != 1
                        or info.st_size != written or info.st_ctime_ns != before.st_ctime_ns):
                    raise _Refuse("staging_identity_changed")
                reason = "install_failed"
                try:
                    install_possible = True
                    os.link(temp, target.name, src_dir_fd=directory, dst_dir_fd=directory,
                            follow_symlinks=False)
                    installed = True
                except FileExistsError:
                    install_possible = False
                    raise _Refuse("install_race") from None
                except (OSError, NotImplementedError):
                    current = _entry(directory, target.name)
                    install_possible = current is not None and _identity(current) == identity
                    raise
            finally:
                try:
                    _cleanup(directory, temp, identity)
                except OSError:
                    reason = "cleanup_failed"
                    raise
                pending = False
            reason = "directory_fsync_failed"
            os.fsync(directory)
            reason = "output_verification_failed"
            output, length = _read(directory, target.name, identity)
            if length != len(candidate):
                raise _Refuse("output_length_mismatch")
            if output != digest:
                raise _Refuse("output_digest_mismatch")
            _same_parent(target, directory)
            _source(source, source_id, src)
            reason = "close_failed"
        verified = True
        status, reason = Status.PUBLISHED, "verified"
    except _Refuse as error:
        reason = str(error)
    except (Exception, KeyboardInterrupt) as error:
        if isinstance(error, KeyboardInterrupt):
            reason = "interrupted"
        elif isinstance(error, NotImplementedError):
            reason = "unsupported_platform"
    return Execution(status, reason, name, src, digest, output, written, verdict,
                     receipt if isinstance(receipt, Receipt) else None, installed, verified,
                     pending or (install_possible and status is not Status.PUBLISHED))
