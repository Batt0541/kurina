"""Private live Matroska extraction. No remux, publication or implicit selection."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory, gettempdir

from . import container_inspect as mkv, font_assets, publication
from .ass_document import parse_document
from .cli_evidence import SourcePath, Stale, _read
from .container_inspect import ContainerError
from .font_authority import Kind, Provenance


@dataclass(frozen=True)
class Extracted:
    attachment: mkv.Attachment
    digest: str
    length: int
    asset: font_assets.Asset | None


@dataclass(frozen=True)
class Extraction:
    inspection: mkv.Inspection
    tool: mkv.Tool
    track: mkv.Track
    subtitle: Path
    digest: str
    attachments: tuple[Extracted, ...]

    def binding(self):
        return dict(container=self.inspection.identity.digest, track=asdict(self.track),
                    extraction=self.digest, mkvmerge=self.inspection.tool.portable(),
                    mkvextract=self.tool.portable())


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def _font(raw, item):
    signature = raw[:4]
    if signature in (b"\x00\x01\x00\x00", b"true"):
        return ".ttf"
    if signature == b"OTTO":
        return ".otf"
    if signature == b"ttcf":
        offset = int.from_bytes(raw[12:16], "big")
        return ".otc" if raw[offset:offset+4] == b"OTTO" else ".ttc"
    if ("font" in item.mime.lower() or item.mime.lower() in ("application/x-truetype", "application/vnd.ms-opentype")
            or item.filename.lower().endswith((".ttf", ".otf", ".ttc", ".otc"))):
        raise ContainerError("invalid_font_signature")
    return None


def _attachment(root, item):
    path = root / f"attachment-{item.id}.bin"
    raw = _read(path, item.size)
    if len(raw) != item.size:
        raise ContainerError("attachment_length_mismatch")
    suffix = _font(raw, item)
    asset = None
    if suffix:
        asset = font_assets._read(path.with_suffix(suffix).name, raw)
        if asset.issues or not asset.faces:
            raise ContainerError("invalid_font_inventory")
    return Extracted(item, sha256(raw).hexdigest(), len(raw), asset)


def _subtitle(path, track):
    raw = SourcePath(path).read_bytes()
    doc = parse_document(raw)
    sections = {r.section for r in doc.records if r.identity.kind == "section"}
    style = "v4+ styles" if track.codec_id == "S_TEXT/ASS" else "v4 styles"
    if not {"script info", style, "events"} <= sections or not any(
            row.identity.kind == "dialogue" for row in doc.records):
        raise ContainerError("subtitle_codec_mismatch")
    if doc.digest != sha256(raw).hexdigest():
        raise Stale("subtitle_digest_changed")
    return doc.digest


def _files(result):
    if _subtitle(result.subtitle, result.track) != result.digest:
        raise Stale("subtitle_changed")
    for item in result.attachments:
        path = result.subtitle.parent / f"attachment-{item.attachment.id}.bin"
        if sha256(_read(path, item.length)).hexdigest() != item.digest:
            raise Stale("attachment_changed")


def _temporary(source):
    for base in (Path(gettempdir()), Path("/var/tmp"), Path("/tmp")):
        base = base.resolve()
        if base.is_relative_to(source.parent) or not base.is_dir():
            continue
        try:
            return TemporaryDirectory(prefix="kurina-live-", dir=base)
        except OSError:
            continue
    raise ContainerError("no_private_workspace")


def _batches(items):
    # Bound even the sum of per-file limits in each invocation.
    batch = []
    ceiling = 0
    for item in sorted(items, key=lambda a: -a.size):
        if batch and ceiling * (len(batch) + 1) > 128 << 20:
            yield ceiling, batch
            batch = []
        if not batch:
            ceiling = item.size
        batch.append(item)
    if batch:
        yield ceiling, batch


@contextmanager
def extract(info, track_id, *, uid=None):
    if type(track_id) is not int:
        raise ContainerError("explicit_track_required")
    track = next((t for t in info.tracks if t.id == track_id), None)
    if track is None or track.type != "subtitles":
        raise ContainerError("unknown_or_non_subtitle_track")
    if uid is not None and (type(uid) is not int or track.uid != uid):
        raise ContainerError("track_uid_mismatch")
    if track.codec_id not in ("S_TEXT/ASS", "S_TEXT/SSA"):
        raise ContainerError("unsupported_subtitle_codec")
    tool = mkv.discover("mkvextract")
    mkv.check(info.path, info.identity)
    tmp = _temporary(info.path)
    try:
        root = Path(tmp.name)
        mode = root.lstat()
        if not stat.S_ISDIR(mode.st_mode) or mode.st_uid != os.geteuid() or mode.st_mode & 0o077:
            raise ContainerError("unsafe_workspace")
        path = root / ("track.ass" if track.codec_id == "S_TEXT/ASS" else "track.ssa")
        mkv.invoke(tool, info.path, info.identity, ["tracks", f"{track.id}:{path.name}"],
                   workspace=root, timeout=180, file_limit=64 << 20)
        mkv.check(info.path, info.identity)
        digest = _subtitle(path, track)
        for size, batch in _batches(info.attachments):
            outputs = [f"{a.id}:attachment-{a.id}.bin" for a in batch]
            mkv.invoke(tool, info.path, info.identity, ["attachments", *outputs],
                       workspace=root, timeout=180, file_limit=size)
        mkv.check(info.path, info.identity)
        items = tuple(_attachment(root, item) for item in info.attachments)
        result = Extraction(info, tool, track, path, digest, items)
        yield result
        _files(result)
        mkv.check(info.path, info.identity)
        for name, binary in (("mkvmerge", info.tool), ("mkvextract", tool)):
            if mkv.discover(name).portable() != binary.portable():
                raise Stale("tool_changed")
    finally:
        try:
            tmp.cleanup()
        except OSError as exc:
            raise ContainerError("live_workspace_cleanup_failed") from exc


def evidence(result, doc, episode, focus, workspace, related):
    """Use only the bytes observed in this extraction, preserving distinct attachment identities."""
    if not related and doc.digest != result.digest:
        raise Stale("external_ass_mismatch")
    scope = publication.Scope(episode, result.inspection.identity.digest,
                              None if related else str(result.track.id),
                              None if related else result.digest, doc.digest, focus)
    entries, pins, assets = [], [], []
    binding = _canonical(result.binding()).decode("ascii")
    for extracted in result.attachments:
        a, asset = extracted.attachment, extracted.asset
        if asset is None:
            continue
        if a.uid is None:
            raise ContainerError("font_attachment_uid_required")
        data = _read(result.subtitle.parent / f"attachment-{a.id}.bin", a.size)
        if sha256(data).hexdigest() != extracted.digest:
            raise Stale("attachment_changed")
        with (workspace / asset.path).open("xb") as out:
            out.write(data)
        assets.append(asset)
        entries.append((str(a.id), str(a.uid), a.filename, a.size, extracted.digest))
        pins.append(Provenance(asset.path, Kind.ORIGINAL, () if related else (doc.digest,),
                               verified=True, container=scope.container, track=scope.track or "",
                               attachment_id=str(a.id), uid=str(a.uid), filename=a.filename,
                               mime=a.mime, recovered_digest=extracted.digest,
                               extraction=scope.extraction or "",
                               notes=("Related revision " if related else "Exact live extraction ") + binding))
    manifest = [(x.attachment.id, x.digest, x.length) for x in result.attachments]
    identity = _canonical([result.inspection.portable(), result.binding()])
    proof = publication.InventoryProof(scope, sha256(identity).hexdigest(),
                                       sha256(_canonical(manifest)).hexdigest(), tuple(entries))
    return scope, tuple(assets), tuple(pins), proof
