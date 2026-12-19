"""Read-only verification of a trusted archived MKVToolNix extraction."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from . import cli_evidence, font_assets, publication
from .ass_document import parse_document
from .font_authority import Kind, Provenance


@dataclass(frozen=True)
class Pack:
    root: Path
    track_id: int
    extracted: Path
    related: bool = False


def _records(doc):
    styles, events = [], []
    for row in doc.records:
        kind = row.identity.kind
        if kind in ("style", "dialogue", "comment"):
            if not row.values:
                raise ValueError("Malformed subtitle record")
            raw = row.raw.decode(doc.encoding).rstrip("\r\n")
            (styles if kind == "style" else events).append((row.columns, raw))
        elif kind == "opaque" and row.section in ("events", "v4+ styles"):
            raise ValueError("Unrecognised record in subtitle association")
    if not styles or not events:
        raise ValueError("Missing styles or events")
    return styles, events


def association(doc, extracted):
    styles, events = _records(doc)
    other_styles, other_events = _records(extracted)
    if styles != other_styles:
        raise ValueError("Style sequence differs")
    order = "exact"
    if events != other_events:
        # Only the two intact blocks may switch places. Never sort or deduplicate.
        dialogue = [r for r in events if r[1].startswith("Dialogue:")]
        comments = [r for r in events if r[1].startswith("Comment:")]
        if events != dialogue + comments or other_events != comments + dialogue:
            raise ValueError("Dialogue or Comment sequence differs")
        order = "intact trailing Comment block moved before Dialogue"
    return len(styles), len(events), order


def _checksums(raw):
    result = {}
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        hit = re.fullmatch(r"([a-fA-F0-9]{64})\s+[*]?(.+)", line)
        if not hit or Path(hit[2]).name in result:
            raise ValueError("Invalid or duplicate checksum")
        result[Path(hit[2]).name] = hit[1].lower()
    return result


def _track(info, track_id, language, role):
    track, = (t for t in info["tracks"] if t["id"] == track_id)
    props = track["properties"]
    codes = {"english": "en", "eng": "en", "french": "fr", "fre": "fr", "fra": "fr"}
    def code(name):
        base = name.casefold().split("-")[0]
        return codes.get(base, base)

    forced = props.get("forced_track") or "forced" in props.get("track_name", "").casefold()
    if (track["type"] != "subtitles" or props["codec_id"] != "S_TEXT/ASS"
            or code(props.get("language_ietf") or props["language"]) != code(language)
            or role not in ("Forced", "Full") or forced != (role == "Forced")):
        raise ValueError("Track metadata mismatch")


def verify(pack, source, language, role, episode, focus, workspace, container):
    """The supplier attests the extraction-to-ID mapping. Check records independently."""
    root = pack.root.absolute()
    def read(name):
        return cli_evidence._read(root / name, 16 << 20)

    raw = read("mkvmerge-identification.json")
    info = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=cli_evidence._unique)
    (filename, digest), = _checksums(read("source-mkv.sha256")).items()
    if filename != Path(info["file_name"]).name or container and digest != container:
        raise ValueError("Container mismatch")
    _track(info, pack.track_id, language, role)
    other = parse_document(cli_evidence.SourcePath(pack.extracted.absolute()).read_bytes())
    if not pack.related:
        association(source, other)
    scope = publication.Scope(episode, digest, None if pack.related else str(pack.track_id),
                              None if pack.related else other.digest, source.digest, focus)
    sums = read("attachments.sha256")
    hashes = _checksums(sums)
    entries, pins = [], []
    ids, uids = set(), set()
    total = 0
    for a in info["attachments"]:
        number, name, uid = a["id"], a["file_name"], a["properties"]["uid"]
        if (type(number) is not int or number < 0 or number in ids or type(uid) is not int
                or uid <= 0 or uid in uids or not a["content_type"] or not name
                or Path(name).name != name or "\\" in name
                or Path(name).suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc")):
            raise ValueError("Unsafe or duplicate attachment metadata")
        ids.add(number)
        uids.add(uid)
        key = f"{number:03d}_{name}"
        data = cli_evidence._read(root / "attachments" / key, 64 << 20)
        total += len(data)
        pin = sha256(data).hexdigest()
        if total > 512 << 20 or len(data) != a["size"] or pin != hashes.pop(key):
            raise ValueError("Attachment mismatch")
        with (workspace / key).open("xb") as out:
            out.write(data)
        entries.append((str(number), str(uid), name, len(data), pin))
        pins.append(Provenance(key, Kind.ORIGINAL, () if pack.related else (source.digest,),
                               verified=True, container=digest, track=scope.track or "",
                               attachment_id=str(number), uid=str(uid), filename=name,
                               mime=a["content_type"], recovered_digest=pin,
                               extraction=scope.extraction or "",
                               notes="Related revision " + other.digest if pack.related else
                               "Trusted extraction with verified subtitle records"))
    if hashes or not entries:
        raise ValueError("Incomplete inventory")
    proof = publication.InventoryProof(scope, sha256(raw).hexdigest(), sha256(sums).hexdigest(),
                                       tuple(entries))
    return scope, font_assets.inventory(workspace), tuple(pins), proof
