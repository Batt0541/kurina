"""Experimental single-request libass probes. No historical subtitle input."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape

from .font_assets import Asset, Face, inventory
from .render_validation import _inventory


@dataclass(frozen=True)
class Probe:
    family: str
    bold: bool = False
    italic: bool = False

    @property
    def weight(self):
        return 700 if self.bold else 400


@dataclass(frozen=True)
class Selection:
    family: str
    weight: int
    slant: int
    file: str
    digest: str | None
    index: int
    reported_name: str
    face: Face | None

    @property
    def source(self):
        return "PRIVATE" if self.face else "EXTERNAL_OR_UNVERIFIED"


@dataclass(frozen=True)
class Observation:
    request: Probe
    renderer: tuple[str, ...]
    selections: tuple[Selection, ...]
    diagnostics: tuple[str, ...]
    isolation: str
    fallback: bool | None
    frame_hash: str
    ink: int
    row_slope: float
    verdict: str


@dataclass(frozen=True)
class Result:
    runs: tuple[Observation, ...]

    @property
    def deterministic(self):
        return len(self.runs) >= 2 and len(set(self.runs)) == 1

    @property
    def verdict(self):
        return self.runs[0].verdict if self.deterministic else "UNVERIFIED"


def _fixture(p: Probe) -> bytes:
    if not p.family.strip() or re.search(r"[,\x00-\x1f]", p.family):
        raise ValueError("Require one ASS family")
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: 640
PlayResY: 160
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Probe,{p.family},64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,{-int(p.bold)},{-int(p.italic)},0,0,100,100,0,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:01.00,Probe,,0,0,0,,HamburgAVxyz
""".encode()


@contextmanager
def _private_fonts(root: Path, assets: tuple[Asset, ...], source_order=False):
    """Give child processes a standalone fontconfig database without system includes."""
    with TemporaryDirectory(prefix="kurina-probe-") as tmp:
        base = Path(tmp).resolve()
        fonts = base / "fonts"
        fonts.mkdir()
        files = {}
        for i, asset in enumerate(sorted(assets, key=lambda a: a.path)):
            source = (root / asset.path).resolve()
            if not source.is_relative_to(root.resolve()):
                raise ValueError("Outside supplied font root")
            raw = source.read_bytes()
            digest = sha256(raw).hexdigest()
            if digest != asset.digest:
                raise ValueError("Font changed after inventory")
            prefix = f"{i:05d}-" if source_order else ""
            path = fonts / (prefix + digest + source.suffix.lower())
            path.write_bytes(raw)
            files[str(path)] = asset
        config = base / "fonts.conf"
        config.write_text(f"<fontconfig><dir>{escape(str(fonts))}</dir>"
                          f"<cachedir>{escape(str(base / 'cache'))}</cachedir></fontconfig>",
                          encoding="utf-8")
        env = dict(PATH=os.environ.get("PATH", os.defpath),
                   HOME=str(base), LC_ALL="C", FONTCONFIG_FILE=str(config),
                   FONTCONFIG_PATH=str(base), XDG_CACHE_HOME=str(base / "cache"))
        listed = _inventory(env)
        expected = {(path, str(f.index)) for path, a in files.items() for f in a.faces}
        yield env, files, bool(expected) and set(listed) == expected


def _selection(line, files):
    line = re.sub(r"^Using default font(?: family)?: ", "", line)
    m = re.fullmatch(r"\((.*), (-?\d+), (-?\d+)\) -> (.*), (\d+), (.*)", line)
    if not m:
        return None
    family, weight, slant, path, index, name = m.groups()
    asset = files.get(path)
    face = None
    if asset and sha256(Path(path).read_bytes()).hexdigest() == asset.digest:
        face = next((f for f in asset.faces if f.index == int(index)), None)
    return Selection(family, int(weight), int(slant), Path(path).name,
                     asset.digest if face else None, int(index), name, face)


def _classify(p, selections, isolated, diagnostics, ink):
    if not isolated or not selections or not ink:
        return None, "UNVERIFIED"
    first = selections[0]
    face = first.face
    if face is None:
        return None, "UNVERIFIED"
    if (first.family.casefold() != p.family.casefold() or first.weight != p.weight
            or bool(first.slant) != p.italic):
        return None, "UNVERIFIED"
    names = {n.casefold() for n in face.families + face.full_names + face.postscript}
    if p.family.casefold() not in names or len(selections) > 1 or diagnostics:
        return True, "OBSERVED_FALLBACK"
    if face.axes or face.weight is None or face.italic is None:
        return False, "UNVERIFIED"
    if (face.weight, face.italic) == (p.weight, p.italic):
        return False, "OBSERVED_EXACT"
    if not p.bold and not p.italic and face.weight and face.weight > 400 and not face.italic:
        if p.family.casefold().endswith(" bold") and "Regular" in face.subfamilies:
            return False, "OBSERVED_NAMED_WEIGHT"
        return False, "OBSERVED_NONDEFAULT_WEIGHT"
    return False, "OBSERVED_BASE_FACE"


def _row_slope(frame):
    """Least-squares horizontal centroid change per pixel down the image."""
    rows = []
    for y in range(160):
        row = frame[y*1920:(y+1)*1920:3]
        mass = sum(row)
        if mass:
            rows.append((y, sum(x*v for x, v in enumerate(row)) / mass, mass))
    total = sum(w for _, _, w in rows)
    if not total:
        return 0.0
    centre = sum(y*w for y, _, w in rows) / total
    variance = sum(w*(y-centre)**2 for y, _, w in rows)
    return sum(w*(y-centre)*x for y, x, w in rows) / variance if variance else 0.0


def _observe(p, env, files, checked):
    graph = r"color=black:s=640x160:r=1:d=1,format=rgb24,subtitles=filename='pipe\:0'"
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-f", "lavfi",
                           "-i", graph, "-frames:v", "1", "-threads", "1", "-pix_fmt", "rgb24",
                           "-f", "rawvideo", "pipe:1"], env=env, input=_fixture(p),
                          capture_output=True, timeout=30, check=True)
    if len(proc.stdout) != 640*160*3:
        raise ValueError("Expected one RGB frame")
    log = proc.stderr.decode(errors="replace")
    renderer = tuple(re.findall(r"(?:libass (?:API version|source)|Using font provider)[: ]+([^\n]+)", log))
    lines = re.findall(r"fontselect: ([^\n]+)", log)
    parsed = tuple(_selection(line, files) for line in lines)
    selected = tuple(s for s in parsed if s is not None)
    diagnostics = tuple(re.findall(
        r"(?:Glyph .*?not found|failed to find|fallback|Using default font)[^\n]*", log, re.I))
    isolated = (checked and "fontconfig" in renderer and bool(parsed)
                and all(s and s.face for s in parsed))
    ink = sum(proc.stdout[::3])  # White on black; one channel measures total glyph intensity.
    fallback, verdict = _classify(p, selected, isolated, diagnostics, ink)
    return Observation(p, renderer, selected, diagnostics,
                       "ISOLATED" if isolated else "HOST_CONTAMINATION_POSSIBLE",
                       fallback, sha256(proc.stdout).hexdigest(), ink, _row_slope(proc.stdout), verdict)


def diagnose(root: Path, probes: tuple[Probe, ...], repeats=3, *, exclude=(), source_order=False) -> tuple[Result, ...]:
    """Run independent FFmpeg processes. Exclusions allow duplicate-copy controls."""
    if repeats < 2:
        raise ValueError("At least two independent observations required")
    assets = tuple(a for a in inventory(root) if a.path not in exclude)
    if not assets:
        raise ValueError("No private fonts supplied")
    with _private_fonts(root, assets, source_order) as (env, files, checked):
        return tuple(Result(tuple(_observe(p, env, files, checked) for _ in range(repeats)))
                     for p in probes)


def styling_evidence(results: tuple[Result, ...], request: Probe) -> str:
    """Compare single-axis controls on the identical static face. No direct libass flags."""
    controls = {r.runs[0].request: r.runs[0] for r in results if r.deterministic}
    target = controls.get(request)
    if not target or target.verdict != "OBSERVED_BASE_FACE":
        return "UNRESOLVED"
    selected = target.selections[0]
    face = selected.face
    if not face or face.axes or face.weight != 400 or face.italic is not False:
        return "UNRESOLVED"
    evidence = []
    for axis, active in (("bold", request.bold), ("italic", request.italic)):
        if not active:
            continue
        control = controls.get(Probe(request.family, request.bold and axis != "bold",
                                     request.italic and axis != "italic"))
        if (not control or control.renderer != target.renderer or control.fallback is not False
                or control.frame_hash == target.frame_hash):
            return "UNRESOLVED"
        other = control.selections[0]
        if (selected.digest, selected.index) != (other.digest, other.index):
            return "UNRESOLVED"
        if axis == "bold" and target.ink > control.ink:
            evidence.append("BOLD")
        elif axis == "italic" and target.row_slope < control.row_slope:
            evidence.append("OBLIQUE")
        else:
            return "UNRESOLVED"
    return "INFERRED_" + "_".join(evidence) if evidence else "UNRESOLVED"
