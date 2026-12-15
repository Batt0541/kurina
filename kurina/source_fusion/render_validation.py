"""Experimental, bounded RGB comparisons of standalone ASS documents in memory."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import os
import re
import subprocess

from .ass import Track, parse_ass
from .canonical_models import CanonicalPlan
from .canonical_transform import CandidateTransform


class State(str, Enum):
    EQUIVALENT = "EQUIVALENT"
    MISMATCH = "MISMATCH"
    UNVERIFIED = "UNVERIFIED"
    BLOCKED = "BLOCKED"


class FontStatus(str, Enum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class FontContext:
    status: FontStatus
    required: tuple[str, ...] = ()
    unavailable: tuple[str, ...] = ()
    selections: tuple[str, ...] = ()
    same_selection: bool | None = None
    fallback: bool = False


@dataclass(frozen=True)
class Point:
    ms: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Metrics:
    pixels: int
    percent: float
    maximum: int
    mean: float
    bounds: tuple[int, int, int, int] | None

    @property
    def exact(self) -> bool:
        return self.pixels == 0


@dataclass(frozen=True)
class RenderSample:
    point: Point
    source_digest: str
    candidate_digest: str
    delta: Metrics
    visible: bool


@dataclass(frozen=True)
class RenderValidation:
    source_digest: str
    candidate_digest: str
    state: State
    renderer: str
    canvas: tuple[int, int]
    fonts: FontContext
    points: tuple[Point, ...]
    samples: tuple[RenderSample, ...]
    reasons: tuple[str, ...]
    covered_aliases: tuple[str, ...]
    version: str = "rgb24-gray-ms-v1"

    @property
    def mismatches(self) -> tuple[RenderSample, ...]:
        return tuple(s for s in self.samples if not s.delta.exact)


def metrics(left: bytes, right: bytes, width: int, height: int) -> Metrics:
    """Compare RGB24. Bounds are half-open and the mean includes all channels."""
    if min(width, height) <= 0 or len(left) != width*height*3 or len(right) != len(left):
        raise ValueError("Invalid RGB frame size")
    if left == right:
        return Metrics(0, 0, 0, 0, None)
    count = total = maximum = xmax = ymax = 0
    xmin, ymin = width, height
    for y in range(height):
        offset = y * width * 3
        a, b = left[offset:offset+width*3], right[offset:offset+width*3]
        if a == b:
            continue
        for i in range(0, len(a), 3):
            if a[i:i+3] != b[i:i+3]:
                count += 1
                x = i // 3
                xmin, xmax = min(xmin, x), max(xmax, x+1)
                ymin, ymax = min(ymin, y), max(ymax, y+1)
                for j in range(i, i+3):
                    delta = abs(a[j]-b[j])
                    total += delta
                    maximum = max(maximum, delta)
    return Metrics(count, 100*count/(width*height), maximum, total/len(left), (xmin, ymin, xmax, ymax))


TAGS = re.compile(r"\\(move|fad(?:e)?|t\(|[1-4]?a(?:lpha)?&|i?clip|p[1-9]|k[oft]?\d|pos|r|[1-4]?c&)", re.I)


def select_points(track: Track, plan: CanonicalPlan | None = None, *,
                  focus: tuple[int, ...] = (), budget: int = 96) -> tuple[Point, ...]:
    """Prioritise alias coverage, explicit stress cases and distinct constructs."""
    if not 1 <= budget <= 256:
        raise ValueError("Sample budget must be 1..256")
    by_line = {e.line: e for e in track.events}
    picks = {}
    groups = {}
    overlap = []

    def add(ms, reason):
        if ms >= 0 and (ms in picks or len(picks) < budget):
            picks.setdefault(ms, set()).add(reason)

    def group(key, event):
        groups.setdefault(key, []).append(event)

    if plan:
        for entry in plan.events:
            if entry.mapping:
                group(entry.mapping.alias, by_line[entry.identity.line])
        for alias, events in groups.items():
            event = events[len(events)//2]
            add((event.start_ms + event.end_ms)//2, alias)
    for line in focus:
        event = by_line[line]
        add((event.start_ms + event.end_ms)//2, f"line {line}")
    end = -1
    for event in sorted(track.events, key=lambda e: (e.start_ms, e.line)):
        if event.start_ms == event.end_ms:
            group("zero", event)
            continue
        if event.start_ms < end:
            overlap.append((event.start_ms + min(end, event.end_ms))//2)
        end = max(end, event.end_ms)
        for tag in sorted(set(TAGS.findall("".join(event.overrides)))):
            group(tag.rstrip("0123456789"), event)
    if overlap:
        add(overlap[len(overlap)//2], "overlap")
    if not plan and track.events:
        groups["dialogue"] = track.events
    selected = [(k, v[len(v)//2]) for k, v in groups.items()]
    selected.extend((f"line {n}", by_line[n]) for n in focus)
    for key, event in selected:
        add((event.start_ms+event.end_ms)//2, key)
    for part in ("start", "end", "quarter", "three-quarter"):
        for key, event in selected:
            a, b = event.start_ms, event.end_ms
            if a == b:
                add(a-1 if part == "start" else a+1, "zero boundary")
                continue
            ms = {"start": min(a+1, b-1), "end": b-1, "quarter": a+(b-a)//4,
                  "three-quarter": a+3*(b-a)//4}[part]
            add(ms, f"{key} {part}")
    # Distribute remaining capacity across the programme, including ordinary speech.
    ordered = sorted(track.events, key=lambda e: e.start_ms)
    for i in range(budget):
        if ordered:
            e = ordered[i*len(ordered)//budget]
            add((e.start_ms+e.end_ms)//2, "timeline")
    return tuple(Point(ms, tuple(sorted(why))) for ms, why in sorted(picks.items()))


def _families(track):
    names = {dict(s).get("fontname", "") for s in track.styles}
    for e in track.events:
        for block in e.overrides:
            names.update(re.findall(r"\\fn([^\\})]+)", block))
    return {name.strip() for name in names if name.strip()}


def _inventory(env):
    try:
        data = subprocess.run(["fc-list", "--format=%{file}\t%{index}\t%{family}\n"],
                              capture_output=True, check=True, timeout=10, env=env).stdout.decode()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return {}
    return {(file, index): {n.casefold() for n in names.split(",")}
            for file, index, names in (row.split("\t") for row in data.splitlines() if row.count("\t") == 2)}


def _render(data, canvas, points, env, observe=None):
    width, height = canvas
    # Put subtitles INSIDE the lavfi input so graph negotiation cannot reopen stdin.
    pts = "+".join(f"{p.ms}*eq(N,{i})" for i, p in enumerate(points))
    graph = (f"color=gray:s={width}x{height}:r=1:d={len(points)},format=rgb24,"
             f"settb=1/1000,setpts='{pts}',subtitles=filename='pipe\\:0',showinfo")
    command = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-f", "lavfi", "-i", graph,
               "-fps_mode", "passthrough", "-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    proc = subprocess.run(command, input=data, capture_output=True, timeout=45, env=env)
    log = proc.stderr.decode(errors="replace")
    observed = [int(n) for n in re.findall(r"showinfo[^\n]*\bn:\s*\d+ pts:\s*(\d+)", log)]
    if (proc.returncode or len(proc.stdout) != width*height*3*len(points)
            or observed != [p.ms for p in points] or "time_base: 1/1000" not in log):
        raise ValueError("FFmpeg/libass failed or returned unexpected frames or timestamps")
    details = tuple(re.findall(r"(?:libass (?:API version|source)|Using font provider)[: ]+([^\n]+)", log))
    selections = tuple(re.findall(r"fontselect: ([^\n]+)", log))
    fallback = bool(re.search(r"Glyph .*not found|failed to find|fallback", log, re.I))
    if any("fontselect:" in line and " -> " not in line for line in log.splitlines()):
        fallback = True
    if observe is not None:
        observe(points, details, log)
    return proc.stdout, details, selections, fallback


def _font_context(required, inventory, logs):
    available = set().union(*inventory.values())
    missing = tuple(sorted(n for n in required if n.casefold() not in available))
    selected = set()
    fallback = False
    same = True
    resolved = set()
    for left, right in logs:
        same &= left[1] == right[1]
        for _, selections, failed in (left, right):
            fallback |= failed
            for selection in selections:
                match = re.fullmatch(r"\((.*), -?\d+, -?\d+\) -> (.*), (\d+), (.*)", selection)
                if not match:
                    fallback = True
                    continue
                family, path, index, face = match.groups()
                selected.add(f"{family} -> {face} [{index}]")
                if family.casefold() not in inventory.get((path, index), set()):
                    fallback = True
                resolved.add(family.casefold())
    if not logs or not inventory or not selected or "fontconfig" not in logs[0][0][0]:
        status = FontStatus.UNKNOWN
    elif missing or fallback or not same or not required or not {n.casefold() for n in required} <= resolved:
        status = FontStatus.PARTIAL
    else:
        status = FontStatus.COMPLETE
    return FontContext(status, tuple(sorted(required)), missing, tuple(sorted(selected)), same, fallback)


def compare(source: bytes, candidate: bytes, plan: CanonicalPlan | None = None, *,
            focus: tuple[int, ...] = (), budget: int = 96) -> RenderValidation:
    """Compare full trusted local ASS streams. Never persist frames or subtitles."""
    env = os.environ.copy()
    env.pop("FFREPORT", None)
    return _compare(source, candidate, plan, focus, budget, env)


def _compare(source, candidate, plan, focus, budget, env, observe=None):
    """Shared bounded sampling and RGB comparison for host and controlled runs."""
    digests = (sha256(source).hexdigest(), sha256(candidate).hexdigest())
    points, canvas, samples, logs = (), (0, 0), [], []
    renderer = "unavailable"
    fonts = FontContext(FontStatus.BLOCKED)
    try:
        if plan and plan.digest != digests[0]:
            raise ValueError("Source does not match plan")
        tracks = []
        for data in (source, candidate):
            text = data.decode("utf-8-sig")
            if not text.lstrip().startswith("[Script Info]") or "[Events]" not in text:
                raise ValueError("Renderer requires standalone UTF-8 ASS with Script Info and Events")
            tracks.append(parse_ass(text, source="render", language="und"))
        source_track, other = tracks
        required = _families(source_track) | _families(other)
        fonts = FontContext(FontStatus.BLOCKED, tuple(sorted(required)))

        def resolution(track):
            info = dict(track.script_info)
            return int(info["playresx"]), int(info["playresy"])

        canvas = resolution(source_track)
        if canvas != resolution(other) or any(n <= 0 or n > 4096 or n % 2 for n in canvas):
            raise ValueError("Require matching, positive even PlayRes dimensions up to 4096")
        points = select_points(source_track, plan, focus=focus, budget=budget)
        if not points:
            raise ValueError("No Dialogue samples")
        renderer = subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=10,
                                  check=True, env=env).stdout.decode().splitlines()[0]
        inventory = _inventory(env)
        size = canvas[0]*canvas[1]*3
        batch = max(1, min(32, 64*1024*1024//size))
        for start in range(0, len(points), batch):
            chunk = points[start:start+batch]
            a, *left = _render(source, canvas, chunk, env, observe)
            b, *right = _render(candidate, canvas, chunk, env, observe)
            if not left[0] or left[0] != right[0] or logs and left[0] != logs[0][0][0]:
                raise ValueError("Inconsistent or missing renderer identity")
            logs.append((left, right))
            for i, point in enumerate(chunk):
                x, y = a[i*size:(i+1)*size], b[i*size:(i+1)*size]
                samples.append(RenderSample(point, sha256(x).hexdigest(), sha256(y).hexdigest(),
                                            metrics(x, y, *canvas), x.count(x[:3]) != size//3))
        renderer += " / " + " / ".join(left[0])
        fonts = _font_context(required, inventory, logs)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        reason = str(exc) if type(exc) is ValueError else f"Renderer unavailable or invalid input ({type(exc).__name__})"
        return RenderValidation(*digests, State.BLOCKED, renderer, canvas, fonts, points,
                                tuple(samples), (reason,), ())

    assigned = {e.identity.line: e.mapping.alias for e in plan.events if e.mapping} if plan else {}
    covered = {assigned[e.line] for e in source_track.events if e.line in assigned and any(
        e.start_ms <= s.point.ms < e.end_ms for s in samples)}
    reasons = []
    if fonts.status != FontStatus.COMPLETE:
        reasons.append("Required font coverage or equal face resolution unverified")
    if not any(s.visible for s in samples):
        reasons.append("No visible source pixels")
    if plan and len(covered) != len(plan.aliases):
        reasons.append("Incomplete alias sampling")
    state = State.UNVERIFIED if reasons else State.EQUIVALENT
    if any(not s.delta.exact for s in samples):
        reasons.append("Exact RGB mismatch")
        if fonts.status == FontStatus.COMPLETE:
            state = State.MISMATCH
    return RenderValidation(*digests, state, renderer, canvas, fonts, points,
                            tuple(samples), tuple(reasons), tuple(sorted(covered)))


def validate(source: bytes, result: CandidateTransform, plan: CanonicalPlan, **options) -> RenderValidation:
    if result.source_digest != plan.digest or sha256(result.candidate).hexdigest() != result.candidate_digest:
        raise ValueError("Candidate provenance mismatch")
    return compare(source, result.candidate, plan, **options)
