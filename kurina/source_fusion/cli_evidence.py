"""Private, externally pinned JSON transport for previously validated inputs."""
import base64
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from functools import lru_cache
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import stat
from types import UnionType
from typing import get_args, get_origin, get_type_hints

from . import publication, publish


@dataclass(frozen=True)
class Bundle:
    scope: publication.Scope
    evidence: publication.Evidence
    receipt: publication.Receipt
    schema: str = "source-fusion-input-v1"


class Stale(ValueError):
    """The supplied inputs no longer match their independently retained pins."""


def encode(bundle: Bundle) -> bytes:
    """Trusted collector helper only. Never creates evidence, receipts or files."""
    def value(item):
        if isinstance(item, bytes):
            return base64.b64encode(item).decode("ascii")
        if is_dataclass(item):
            return vars(item)
        raise TypeError("Unsupported evidence field")

    return json.dumps(bundle, default=value, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("ascii")


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key")
    return result


@lru_cache(maxsize=None)
def _layout(model):
    hints = get_type_hints(model)
    return {f.name: hints[f.name] for f in fields(model)}


def _decode(model, value):
    # The only types come from the fixed local Bundle graph, never the input.
    origin = get_origin(model)
    if origin is UnionType:
        inner, nullable = get_args(model)
        if nullable is not type(None):
            raise TypeError("Unsupported union")
        return None if value is None else _decode(inner, value)
    if origin is tuple and type(value) is list:
        args = get_args(model)
        if args[-1] is Ellipsis:
            return tuple(_decode(args[0], v) for v in value)
        return tuple(_decode(t, v) for t, v in zip(args, value, strict=True))
    if is_dataclass(model) and type(value) is dict:
        layout = _layout(model)
        if layout.keys() != value.keys():
            raise ValueError("Unexpected fields")
        return model(**{k: _decode(t, value[k]) for k, t in layout.items()})
    if model is bytes and type(value) is str:
        return base64.b64decode(value, validate=True)
    if isinstance(model, type) and issubclass(model, Enum) and type(value) is str:
        return model(value)
    if model is float and type(value) in (float, int) and math.isfinite(value):
        return value  # Preserve integer spelling in receipt fingerprints.
    if model in (bool, int, str) and type(value) is model:
        return value
    raise ValueError("Unexpected evidence type")


def _read(path: Path, limit: int) -> bytes:
    # Descriptor-relative no-follow traversal, including parent components.
    with publish._parent(path) as directory:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                raise ValueError("Expected bounded regular file")
            data = stream.read(limit + 1)
            if len(data) != info.st_size:
                raise Stale("Input changed")
            return data


def load(path: Path, pin: str) -> Bundle:
    return decode(_read(path, 256 * 1024 * 1024), pin)


def decode(raw: bytes, pin: str) -> Bundle:
    """Apply the same trust boundary to in-memory and file transports."""
    if type(raw) is not bytes or len(raw) > 256 << 20:
        raise ValueError("Invalid bundle payload")
    if sha256(raw).hexdigest() != pin:
        raise Stale("Untrusted bundle digest")
    bundle = _decode(Bundle, json.loads(raw.decode("utf-8"), object_pairs_hook=_unique))
    e, r = bundle.evidence, bundle.receipt
    if (bundle.schema != "source-fusion-input-v1" or bundle.scope != e.scope
            or e.schema != publication.SCHEMA or r.schema != publication.SCHEMA
            or r.source != bundle.scope.source
            or sha256(e.transformation.candidate).hexdigest() != r.candidate
            or publication.capture_receipt(e) != r):
        raise Stale("Stale scope, schema or receipt")
    return bundle


class SourcePath(type(Path())):
    """Keep every Phase 3G read bounded and no-follow, including freshness rechecks."""

    def read_bytes(self):
        return _read(self, 64 * 1024 * 1024)


def source_matches(path: SourcePath, bundle: Bundle) -> bool:
    return sha256(path.read_bytes()).hexdigest() == bundle.receipt.source
