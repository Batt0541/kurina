"""Read-only ASS evidence. Keep authored records separate from derived text."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

Fields = tuple[tuple[str, str], ...]
EVENT_FORMAT = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
STYLE_FORMAT = ("Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
                "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
                "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")


@dataclass(frozen=True)
class Event:
    line: int
    start_ms: int
    end_ms: int
    layer: int
    style: str
    actor: str
    margins: tuple[int, int, int]
    effect: str
    text: str
    raw: str

    @property
    def visible(self) -> str:
        # This view is for matching only. Keep the complete original text above.
        return re.sub(r"\\[Nnh]", " ", re.sub(r"\{[^}]*\}", "", self.text)).strip()

    @property
    def overrides(self) -> tuple[str, ...]:
        return tuple(re.findall(r"\{[^}]*\}", self.text))

    @property
    def position(self) -> tuple[float, float] | None:
        match = re.search(r"\\(?:pos|move)\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)",
                          "".join(self.overrides))
        return (float(match[1]), float(match[2])) if match else None


@dataclass(frozen=True)
class Track:
    source: str
    language: str
    script_info: Fields
    styles: tuple[Fields, ...]
    events: tuple[Event, ...]

    def alignment(self, event: Event) -> int | None:
        tags = re.findall(r"\\an([1-9])", "".join(event.overrides))
        if tags:
            return int(tags[-1])
        for fields in self.styles:
            style = dict(fields)
            if style.get("name") == event.style:
                value = style.get("alignment", "")
                return int(value) if re.fullmatch("[1-9]", value) else None
        return None


def _time(value: str) -> int:
    match = re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d)\.(\d{1,3})", value)
    if not match:
        raise ValueError("invalid ASS timestamp")
    return ((int(match[1]) * 60 + int(match[2])) * 60 + int(match[3])) * 1000 + int(match[4].ljust(3, "0"))


def parse_ass(content: str, *, source: str, language: str) -> Track:
    """Parse ASS v4+ dialogue records, respecting declared columns and text commas."""
    info, styles, events = [], [], []
    section = ""
    formats = {"events": EVENT_FORMAT, "v4+ styles": STYLE_FORMAT}
    for line, raw in enumerate(content.lstrip("\ufeff").splitlines(), 1):
        header = raw.strip()
        if header.startswith("[") and header.endswith("]"):
            section = header[1:-1].casefold()
            continue
        key, sep, payload = raw.partition(":")
        if not sep or header.startswith(";"):
            continue
        key = key.strip().casefold()
        if section == "script info":
            info.append((key, payload.strip()))
        elif section in formats and key == "format":
            formats[section] = payload
        elif (section, key) in {("events", "dialogue"), ("v4+ styles", "style")}:
            columns = [c.strip().casefold() for c in formats[section].split(",")]
            values = payload.split(",", len(columns) - 1)
            if len(values) != len(columns) or len(set(columns)) != len(columns):
                raise ValueError(f"Line {line}: malformed ASS record")
            row = {c: v if c == "text" else v.strip() for c, v in zip(columns, values)}
            if key == "style":
                styles.append(tuple(row.items()))
                continue
            try:
                start, end = _time(row["start"]), _time(row["end"])
                if end < start or columns[-1] != "text":
                    raise ValueError("expected non-negative duration and final Text column")
                margins = tuple(int(row.get("margin" + side) or 0) for side in "lrv")
                events.append(Event(line, start, end, int(row.get("layer") or 0), row["style"],
                                    row.get("name") or row.get("actor", ""), margins,
                                    row.get("effect", ""), row["text"], raw))
            except (KeyError, ValueError) as exc:
                raise ValueError(f"Line {line}: invalid ASS dialogue ({exc})") from exc
    return Track(source, language, tuple(info), tuple(styles), tuple(events))


def read_ass(path: Path, *, language: str) -> Track:
    """Read one subtitle track without invoking external tools."""
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return parse_ass(data.decode(encoding), source=str(path), language=language)
