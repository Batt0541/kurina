"""Read selected OpenType metadata directly from private SFNT bytes."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import error, unpack_from


@dataclass(frozen=True)
class Face:
    index: int
    families: tuple[str, ...]
    full_names: tuple[str, ...]
    postscript: tuple[str, ...]
    versions: tuple[str, ...]
    subfamilies: tuple[str, ...]
    weight: int | None
    width: int | None
    italic: bool | None
    collection: bool
    axes: tuple[tuple[str, float, float, float], ...]
    glyph_count: int | None
    unicode_ranges: tuple[tuple[int, int], ...] | None


@dataclass(frozen=True)
class Asset:
    path: str
    digest: str
    length: int
    faces: tuple[Face, ...]
    issues: tuple[str, ...]

    @property
    def filename(self):
        return self.path.split("/")[-1]


def _slice(data, offset, length):
    if offset + length > len(data):
        raise ValueError("truncated table")
    return data[offset:offset + length]


def _names(table):
    fmt, count, base = unpack_from(">HHH", table)
    if fmt > 1 or base < 6 + 12 * count:
        raise ValueError("invalid name directory")
    result = {}
    for i in range(count):
        platform, encoding, _, key, size, offset = unpack_from(">6H", table, 6 + 12*i)
        if platform == 0 or (platform == 3 and encoding in (0, 1, 10)):
            codec = "utf-16-be"
        elif platform == 1 and encoding == 0:
            codec = "mac_roman"
        else:
            continue
        name = bytes(_slice(table, base + offset, size)).decode(codec).strip()
        if name:
            result.setdefault(key, set()).add(name)

    def values(*keys):
        return tuple(sorted(set().union(*(result.get(k, ()) for k in keys))))
    return values


def _axes(table):
    offset, _, count, size = unpack_from(">4H", table, 4)
    if size < 20:
        raise ValueError("invalid axis size")
    for i in range(count):
        tag, low, default, high = unpack_from(">4siii", table, offset + i*size)
        yield tag.decode("ascii"), low/65536, default/65536, high/65536


def _coverage(cmap):
    """Inclusive Unicode ranges from a preferred format 12 or 4 subtable."""
    count, = unpack_from(">H", cmap, 2)
    choices = []
    for i in range(count):
        platform, encoding, start = unpack_from(">HHI", cmap, 4 + 8*i)
        if platform == 0 or (platform == 3 and encoding in (1, 10)):
            fmt, = unpack_from(">H", cmap, start)
            if fmt in (4, 12):
                choices.append((fmt, start))
    if not choices:
        return None
    fmt, start = max(choices)
    ranges = []
    if fmt == 12:
        size, _, groups = unpack_from(">III", cmap, start + 4)
        table = _slice(cmap, start, size)
        for i in range(groups):
            low, high, glyph = unpack_from(">III", table, 16 + 12*i)
            if high > 0x10ffff or low > high or (ranges and low <= ranges[-1][1]):
                raise ValueError("invalid Unicode group")
            if glyph == 0:
                low += 1
            if low <= high:
                ranges.append((low, high))
    else:
        size, _, stride = unpack_from(">HHH", cmap, start + 2)
        table = _slice(cmap, start, size)
        previous = -1
        for i in range(0, stride, 2):
            end, = unpack_from(">H", table, 14+i)
            low, = unpack_from(">H", table, 16+stride+i)
            delta, = unpack_from(">h", table, 16+2*stride+i)
            pos = 16+3*stride+i
            offset, = unpack_from(">H", table, pos)
            if low <= previous or low > end:
                raise ValueError("invalid Unicode segment")
            if low == end == 0xffff:
                break  # Terminal segment, sometimes encoded with an invalid range offset.
            previous = end
            for code in range(low, end+1):
                glyph = code
                if offset:
                    glyph, = unpack_from(">H", table, pos+offset+2*(code-low))
                    if not glyph:
                        continue
                if (glyph + delta) % 65536:
                    if ranges and ranges[-1][1] == code-1:
                        ranges[-1] = ranges[-1][0], code
                    else:
                        ranges.append((code, code))
    return tuple(ranges)


def _face(data, offset, index, collection):
    magic, count = unpack_from(">4sH", data, offset)
    if magic not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        raise ValueError("unsupported SFNT")
    tables = {}
    for i in range(count):
        tag, _, start, size = unpack_from(">4sIII", data, offset + 12 + i*16)
        if tag in tables:
            raise ValueError("duplicate table")
        tables[tag] = _slice(data, start, size)
    names = _names(tables[b"name"])
    weight = width = italic = glyphs = None
    if b"OS/2" in tables:
        weight, width = unpack_from(">HH", tables[b"OS/2"], 4)
        flags, = unpack_from(">H", tables[b"OS/2"], 62)
        italic = bool(flags & 0x201)  # italic or oblique
    if b"maxp" in tables:
        glyphs, = unpack_from(">H", tables[b"maxp"], 4)
    axes = tuple(_axes(tables[b"fvar"])) if b"fvar" in tables else ()
    try:
        ranges = _coverage(tables[b"cmap"]) if b"cmap" in tables else None
    except (ValueError, error):
        # A damaged optional character map cannot establish glyph coverage.
        ranges = None
    return Face(index, names(1, 16, 21), names(4, 18), names(6), names(5),
                names(2, 17, 22), weight, width, italic, collection, axes, glyphs,
                ranges)


def _read(path, raw):
    data = memoryview(raw)
    collection = raw.startswith(b"ttcf")
    faces, issues = [], []
    try:
        offsets = (0,)
        if collection:
            count, = unpack_from(">I", data, 8)
            if not 0 < count <= 4096:
                raise ValueError("unsupported collection size")
            offsets = unpack_from(f">{count}I", data, 12)
        for i, offset in enumerate(offsets):
            try:
                faces.append(_face(data, offset, i, collection))
            except (ValueError, KeyError, error):
                issues.append(f"Unsupported or malformed face {i}")
    except (ValueError, error):
        issues.append("Invalid collection directory")
    return Asset(path, sha256(raw).hexdigest(), len(raw), tuple(faces), tuple(issues))


def inventory(root: Path) -> tuple[Asset, ...]:
    """Never follow symlinks into a host font inventory."""
    if root.is_symlink() or not root.exists():
        return ()
    if not root.is_dir():
        raise NotADirectoryError(root.name)

    def walk(folder):
        for path in sorted(folder.iterdir()):
            if path.is_symlink():
                continue
            if path.is_dir():
                yield from walk(path)
            elif path.suffix.lower() in {".ttf", ".otf", ".ttc", ".otc"} and path.is_file():
                yield _read(path.relative_to(root).as_posix(), path.read_bytes())
    return tuple(walk(root))
