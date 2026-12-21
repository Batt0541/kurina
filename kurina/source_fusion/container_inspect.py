"""Read-only, descriptor-pinned MKVToolNix inspection."""
import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

from . import collection_stream
from .cli_evidence import Stale, _unique
from .publish import _parent


class ContainerError(ValueError):
    """Fixed diagnostic codes only. Do not echo child output or media payloads."""


@dataclass(frozen=True)
class Identity:
    size: int
    device: int
    inode: int
    modified: int
    changed: int
    digest: str


@dataclass(frozen=True)
class Tool:
    path: Path
    digest: str
    version: str

    def portable(self):
        return dict(version=self.version, sha256=self.digest)


@dataclass(frozen=True)
class Track:
    id: int
    uid: int | None
    type: str
    codec: str
    codec_id: str
    language: str
    language_ietf: str
    title: str
    default: bool
    forced: bool
    enabled: bool
    encoding: str
    compression: str
    content_encoding: str


@dataclass(frozen=True)
class Attachment:
    id: int
    uid: int | None
    filename: str
    mime: str
    size: int
    description: str


@dataclass(frozen=True)
class Inspection:
    path: Path
    identity: Identity
    tool: Tool
    tracks: tuple[Track, ...]
    attachments: tuple[Attachment, ...]
    schema: str = "source-fusion-container-inspection-v1"

    def portable(self):
        return dict(schema=self.schema, sha256=self.identity.digest, size=self.identity.size,
                    mkvmerge=self.tool.portable(), tracks=list(map(asdict, self.tracks)),
                    attachments=list(map(asdict, self.attachments)))


def _environment():
    # Ignore option injection, logging and user configuration variables.
    env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH") if k in os.environ}
    return dict(env, LC_ALL="C", LANG="C")


def _tool_hash(path):
    with path.open("rb") as stream:
        return _hash(stream)


def _hash(stream):
    digest = sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _run(args, timeout, limit, **kwargs):
    try:
        return collection_stream.run(args, _environment(), timeout, limit=limit, **kwargs)[0]
    except subprocess.TimeoutExpired as exc:
        raise ContainerError("tool_timeout") from exc
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ContainerError("tool_failed_or_output_limit") from exc


def discover(name):
    if name not in ("mkvmerge", "mkvextract"):
        raise ContainerError("unknown_tool")
    candidates = [name]
    if sys.platform == "darwin":
        candidates.extend(f"{base}/bin/{name}" for base in ("/opt/homebrew", "/usr/local"))
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            path = Path(found).resolve(strict=True)
            digest = _tool_hash(path)
            line = _run([str(path), "--version"], 10, 4096).decode("utf-8").strip()
            if not line.startswith(name + " v") or not line.isprintable() or len(line) > 512:
                raise ContainerError("invalid_tool_version")
            if digest != _tool_hash(path):
                raise Stale("tool_changed")
            return Tool(path, digest, line)
    raise ContainerError("missing_" + name)


def _stat(info):
    return info.st_size, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _open(path):
    with _parent(path) as directory:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ContainerError("nonregular_container")
            yield stream


def snapshot(path):
    with _open(path) as stream:
        before = _stat(os.fstat(stream.fileno()))
        digest = _hash(stream)
        if before != _stat(os.fstat(stream.fileno())) or before != _stat(path.lstat()):
            raise Stale("container_changed")
        return Identity(*before, digest)


def check(path, expected):
    try:
        current = snapshot(path)
    except OSError as exc:
        raise Stale("container_replaced") from exc
    if current != expected:
        raise Stale("container_changed")


def invoke(tool, path, expected, options, *, workspace=None, timeout=60, file_limit=None):
    """Never pass a user pathname or an attachment name to MKVToolNix."""
    if _tool_hash(tool.path) != tool.digest:
        raise Stale("tool_changed")
    with _open(path) as stream:
        fd = stream.fileno()
        if _stat(os.fstat(fd)) != _stat_from_identity(expected):
            raise Stale("container_replaced")
        source = f"/dev/fd/{fd}"
        # Darwin opens /dev/fd/N by duplicating N. The synthetic node's
        # pathname stat is not a portable identity check. Probe the actual open.
        try:
            probe = os.open(source, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            raise ContainerError("descriptor_unavailable") from exc
        try:
            if not os.path.samestat(os.fstat(probe), os.fstat(fd)):
                raise ContainerError("descriptor_unavailable")
        finally:
            os.close(probe)
        # Apply resource limits in a fresh process, never in the caller.
        launcher = Path(__file__).with_name("_extract_limit.py")
        command = ["-J", source] if file_limit is None else [source, *options]
        args = [sys.executable, "-I", "-S", str(launcher), str(file_limit or 0),
                str(tool.path), *command]
        data = _run(args, timeout, 8 << 20, pass_fds=(fd,), cwd=workspace)
        if _stat(os.fstat(fd)) != _stat_from_identity(expected):
            raise Stale("container_changed")
    if _tool_hash(tool.path) != tool.digest:
        raise Stale("tool_changed")
    return data


def _stat_from_identity(identity):
    return identity.size, identity.device, identity.inode, identity.modified, identity.changed


def _number(value, minimum=0, maximum=2**31-1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ContainerError("invalid_number")
    return value


def _text(value):
    if type(value) is not str or len(value) > 4096 or "\x00" in value:
        raise ContainerError("invalid_text")
    value.encode("utf-8")
    return value


def _flag(props, name, default=False):
    value = props.get(name, default)
    if type(value) is not bool:
        raise ContainerError("invalid_flag")
    return value


def _uid(props):
    return _number(props["uid"], 1, 2**64-1) if "uid" in props else None


def _track(item):
    p = item["properties"]
    return Track(_number(item["id"]), _uid(p), _text(item["type"]), _text(item["codec"]),
                 _text(p["codec_id"]), _text(p.get("language", "und")),
                 _text(p.get("language_ietf", "")), _text(p.get("track_name", "")),
                 _flag(p, "default_track"), _flag(p, "forced_track"), _flag(p, "enabled_track", True),
                 _text(p.get("encoding", "")), _text(p.get("compression", "")),
                 _text(p.get("content_encoding", "")))


def _attachment(item):
    return Attachment(_number(item["id"]), _uid(item.get("properties", {})),
                      _text(item["file_name"]), _text(item["content_type"]),
                      _number(item["size"], 1, 64 << 20), _text(item.get("description", "")))


def _rows(items, factory, maximum):
    if type(items) is not list or len(items) > maximum:
        raise ContainerError("invalid_inventory_count")
    rows = tuple(sorted(map(factory, items), key=lambda row: row.id))
    uids = [r.uid for r in rows if r.uid is not None]
    if len({r.id for r in rows}) != len(rows) or len(set(uids)) != len(uids):
        raise ContainerError("duplicate_identity")
    return rows


def parse(raw):
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=lambda _: _number(None))
        container = data["container"]
        if (container["recognized"] is not True or container["supported"] is not True
                or container["type"] != "Matroska" or data.get("errors") or data.get("warnings")):
            raise ContainerError("unsupported_container")
        tracks = _rows(data["tracks"], _track, 256)
        attachments = _rows(data["attachments"], _attachment, 512)
        if not tracks or sum(a.size for a in attachments) > 512 << 20:
            raise ContainerError("invalid_inventory_size")
        return tracks, attachments
    except ContainerError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise ContainerError("invalid_identification") from exc


def inspect(path):
    path = Path(path).absolute()
    if path.suffix.lower() != ".mkv" or ".." in path.parts:
        raise ContainerError("expected_mkv")
    tool = discover("mkvmerge")
    identity = snapshot(path)
    raw = invoke(tool, path, identity, ())
    check(path, identity)
    return Inspection(path, identity, tool, *parse(raw))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inspect one MKV without extraction", allow_abbrev=False)
    parser.add_argument("container", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.container)
    except (ContainerError, Stale) as exc:
        print(str(exc), file=sys.stderr)
        return 4 if isinstance(exc, Stale) else 7
    except (ValueError, OSError):
        print("Cannot inspect container or tool", file=sys.stderr)
        return 7
    if args.json:
        print(json.dumps(result.portable(), sort_keys=True))
    else:
        print("Container SHA-256", result.identity.digest)
        for t in result.tracks:
            print(t.id, ascii(t.type), ascii(t.codec_id), ascii(t.language_ietf or t.language),
                  ascii(t.title), "forced", t.forced, "default", t.default, "UID", t.uid)
        print("Attachments", len(result.attachments), "total bytes", sum(a.size for a in result.attachments))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
