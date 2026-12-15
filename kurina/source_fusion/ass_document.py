"""Physical ASS evidence. Reassembly joins original records only."""
from __future__ import annotations

import codecs
import re
from dataclasses import dataclass
from hashlib import sha256

from .ass import Track, parse_ass


class UnsupportedEncoding(ValueError):
    """No reliable physical line boundaries can be established."""


@dataclass(frozen=True)
class Diagnostic:
    line: int
    code: str
    reason: str


@dataclass(frozen=True)
class Identity:
    document: str
    line: int
    kind: str
    ordinal: int
    fingerprint: str
    style_name: str | None = None


@dataclass(frozen=True)
class Record:
    identity: Identity
    start: int
    stop: int
    raw: bytes  # includes the original terminator
    ending: str
    section: str
    columns: tuple[str, ...] = ()
    values: tuple[str, ...] = ()

    @property
    def zero_duration(self) -> bool | None:
        if self.identity.kind not in ("dialogue", "comment") or not self.values:
            return None
        try:
            return _timestamp(self.field("start")) == _timestamp(self.field("end"))
        except ValueError:
            return None

    def field(self, name: str) -> str | None:
        """Return the lexical field including whitespace, never a guessed value."""
        for column, value in zip(self.columns, self.values):
            if column.casefold() == name.casefold():
                return value
        return None


@dataclass(frozen=True)
class AssDocument:
    digest: str
    encoding: str
    bom: bytes
    records: tuple[Record, ...]
    diagnostics: tuple[Diagnostic, ...]

    @property
    def final_newline(self) -> bool:
        return bool(self.records and self.records[-1].ending)

    def reconstruct(self) -> bytes:
        return self.bom + b"".join(r.raw for r in self.records)

    def phase2_identities(self, track: Track) -> dict[int, Identity]:
        """Bind an equivalent Phase 2 analysis view by physical line, never by time."""
        content = self.reconstruct()[len(self.bom):].decode(self.encoding)
        if parse_ass(content, source=track.source, language=track.language) != track:
            raise ValueError("Phase 2 evidence differs from this document")
        records = {r.identity.line: r for r in self.records if r.identity.kind == "dialogue"}
        if len(records) != len(track.events):
            raise ValueError("Dialogue inventory differs")
        for e in track.events:
            r = records.get(e.line)
            if not r or not r.values or r.raw != (e.raw + r.ending).encode(self.encoding):
                raise ValueError(f"Unmatched Dialogue at line {e.line}")
        return {line: r.identity for line, r in records.items()}


def _decode(data: bytes) -> tuple[str, bytes, str]:
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        raise UnsupportedEncoding("UTF-32 is unsupported")
    for bom, encoding in ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                          (codecs.BOM_UTF16_BE, "utf-16-be"), (b"", "utf-8")):
        if data.startswith(bom):
            try:
                content = data[len(bom):].decode(encoding)
            except UnicodeDecodeError as exc:
                raise UnsupportedEncoding(f"Invalid {encoding} at byte {len(bom)+exc.start}") from exc
            if "\0" in content:
                raise UnsupportedEncoding("Embedded NUL or Unicode without a required BOM")
            return encoding, bom, content
    raise AssertionError("Missing default encoding")


SECTIONS = {"script info", "v4+ styles", "events", "aegisub project garbage"}
DECLARATIONS = {"style": "v4+ styles", "dialogue": "events", "comment": "events"}


def _layout(section: str, payload: str) -> tuple[str, ...]:
    columns = tuple(c.strip() for c in payload.split(","))
    keys = [c.casefold() for c in columns]
    if "" in keys or len(set(keys)) != len(keys):
        return ()
    if section == "events":
        if keys[-1] != "text" or not {"style", "start", "end"} <= set(keys):
            return ()
        if "actor" in keys and "name" in keys:
            return ()
    elif "name" not in keys:
        return ()
    return columns


def _timestamp(value: str) -> int:
    match = re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d)\.(\d{1,3})", value.strip())
    if not match:
        raise ValueError
    seconds = (int(match[1]) * 60 + int(match[2])) * 60 + int(match[3])
    return seconds * 1000 + int(match[4].ljust(3, "0"))


def parse_document(data: bytes) -> AssDocument:
    encoding, bom, content = _decode(data)
    digest = sha256(data).hexdigest()
    records = []
    issues = []
    styles = {}
    section = ""
    layout = ()
    offset = len(bom)
    style_count = event_count = 0

    # Only CR and LF delimit ASS records. Unicode separators can be subtitle text.
    for number, match in enumerate(re.finditer(r"([^\r\n]*)(\r\n|\r|\n|\Z)", content), 1):
        if not match[0]:
            break
        body, ending = match.groups()
        stop = offset + len(match[0].encode(encoding))
        raw = data[offset:stop]
        stripped = body.strip()
        key, colon, payload = body.partition(":")
        key = key.strip().casefold()
        columns = values = ()
        ordinal = number
        name = None
        if not stripped:
            kind = "blank"
        elif stripped.startswith(";"):
            kind = "annotation"
        elif stripped.startswith("[") and stripped.endswith("]"):
            kind = "section"
            section = stripped[1:-1].strip().casefold()
            layout = ()
            if section not in SECTIONS:
                issues.append(Diagnostic(number, "opaque_section", "Unrecognised section retained verbatim"))
        elif section in ("script info", "aegisub project garbage") and colon:
            kind = "metadata"
        elif section in ("events", "v4+ styles") and key == "format" and colon:
            kind = "format"
            layout = columns = _layout(section, payload)
            if not layout:
                issues.append(Diagnostic(number, "ambiguous_format", "Missing, duplicate or ambiguous columns"))
        elif colon and DECLARATIONS.get(key) == section:
            kind = key
            if kind == "style":
                style_count += 1
                ordinal = style_count
            else:
                event_count += 1
                ordinal = event_count
            columns = layout
            parts = payload.split(",", -1 if kind == "style" else len(columns)-1)
            if not columns or len(parts) != len(columns):
                issues.append(Diagnostic(number, "malformed", "No usable Format or incorrect field count"))
            else:
                values = tuple(parts)
                fields = dict(zip((c.casefold() for c in columns), values))
                if kind == "style":
                    name = fields["name"].strip()
                    if not name:
                        issues.append(Diagnostic(number, "malformed", "Empty style name"))
                    elif name.casefold() in styles:
                        issues.append(Diagnostic(number, "duplicate_style", "Ambiguous style name"))
                    styles.setdefault(name.casefold(), name)
                else:
                    try:
                        if _timestamp(fields["end"]) < _timestamp(fields["start"]):
                            raise ValueError
                        for field in ("layer", "marginl", "marginr", "marginv"):
                            if field in fields:
                                int(fields[field])
                    except ValueError:
                        issues.append(Diagnostic(number, "malformed", "Invalid timing, layer or margin"))
                    if re.search(r"\\i?clip\(\s*\)", fields["text"], re.I):
                        issues.append(Diagnostic(number, "empty_clip", "Empty clip preserved without interpretation"))
        else:
            kind = "opaque"
            if section in SECTIONS or not section:
                issues.append(Diagnostic(number, "opaque_record", "Unrecognised record retained verbatim"))
        identity = Identity(digest, number, kind, ordinal, sha256(raw).hexdigest(), name)
        records.append(Record(identity, offset, stop, raw, ending, section, columns, values))
        offset = stop

    for r in records:
        if r.identity.kind in ("dialogue", "comment") and r.values:
            ref = r.field("style").strip()
            if not ref or styles.get(ref.casefold()) != ref:
                issues.append(Diagnostic(r.identity.line, "missing_style", "Unresolved event style"))
    return AssDocument(digest, encoding, bom, tuple(records), tuple(issues))
