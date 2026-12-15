"""Private acceptance only. Trust the supplied extraction bundle as a unit.

Check its internal consistency without reading the MKV or trusting local fonts.
"""
import json
from pathlib import Path
import re

from kurina.source_fusion.ass_document import parse_document
from kurina.source_fusion.font_authority import Kind, Match, Provenance, State, match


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


def _checksums(path):
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            m = re.fullmatch(r"([a-fA-F0-9]{64})\s+[*]?(.+)", line)
            if not m:
                raise ValueError(f"Invalid checksum entry in {path.name}")
            yield Path(m[2]).name, m[1].lower()


def _track(tracks, stem):
    language, role = stem.split()
    codes = {"English": {"en", "eng"}, "French": {"fr", "fre", "fra"}}[language]
    candidates = []
    for t in tracks:
        if t["type"] != "subtitles":
            continue
        p = t["properties"]
        lang = (p.get("language_ietf") or p.get("language", "")).split("-")[0]
        forced = p.get("forced_track") or "forced" in p.get("track_name", "").casefold()
        if lang in codes and forced == (role == "Forced") and p.get("codec_id") == "S_TEXT/ASS":
            candidates.append(t["id"])
    if len(candidates) != 1:
        raise ValueError(f"Missing or ambiguous ASS track for {stem}")
    return str(candidates[0])


def evidence(root, assets, paths):
    """Bind each extraction to one metadata entry and one digest before matching."""
    info = json.loads((root / "mkvmerge-identification.json").read_bytes())
    (source, container), = _checksums(root / "source-mkv.sha256")
    if Path(info["file_name"]).name != source:
        raise ValueError("Source filename differs from identification")
    pins = dict(_unique(_checksums(root / "attachments.sha256")))
    entries = info["attachments"]
    if len(entries) != len(assets) or len(pins) != len(assets):
        raise ValueError("Incomplete attachment inventory")
    metadata = dict(_unique((f"{a['id']:03d}_{a['file_name']}", a) for a in entries))
    if len({a["id"] for a in entries}) != len(entries):
        raise ValueError("Duplicate attachment ID")
    print("Source SHA-256", container)
    bindings = []
    for asset in assets:
        entry = metadata[asset.filename]
        uid = entry["properties"]["uid"]
        if (not uid or not entry["content_type"] or asset.length != entry["size"]
                or pins[asset.filename] != asset.digest):
            raise ValueError("Attachment metadata or digest mismatch")
        bindings.append((asset, entry, uid))

    proofs = {}
    for path in paths:
        doc = parse_document(path.read_bytes())
        extracted = parse_document((root / "extracted-subtitles" / path.name).read_bytes())
        counts = association(doc, extracted)
        track = _track(info["tracks"], path.stem)
        print(path.name, "track", track, "styles/events", counts, "byte identical",
              doc.digest == extracted.digest, "extracted SHA-256", extracted.digest)
        proofs[path.name] = tuple(
            Provenance(asset.path, Kind.ORIGINAL, documents=(doc.digest,), verified=True,
                       container=container, track=track, attachment_id=str(entry["id"]),
                       uid=str(uid), filename=entry['file_name'], mime=entry["content_type"],
                       recovered_digest=asset.digest, extraction=extracted.digest,
                       notes=f"Supplied container only. Record order: {counts[2]}")
            for asset, entry, uid in bindings
        )
    return proofs


def _unique(items):
    seen = set()
    for name, value in items:
        if name in seen:
            raise ValueError("Ambiguous attachment filename")
        seen.add(name)
        yield name, value

def container_match(request, assets, evidence):
    """The underlying face may be unique while its attachment UID is ambiguous."""
    result = match(request, assets, evidence)
    if result.state == State.AUTHORITATIVE:
        digest = result.candidates[0].digest
        uids = {p.uid for p in evidence if p.recovered_digest == digest
                and request.document in p.documents}
        if len(uids) > 1:
            return Match(State.AMBIGUOUS, result.candidates)
    return result
