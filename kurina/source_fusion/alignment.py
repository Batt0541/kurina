"""Visual evidence and timing diagnostics, independent of media I/O."""
from __future__ import annotations

from collections.abc import Sequence
from math import ceil, inf
from statistics import linear_regression, median

from .models import Anchor, Evidence, Fit, Step
from .video import FPS, Frame


def _path(base: Sequence[Frame], donor: Sequence[Frame]) -> list[tuple[int, int]]:
    """One sample per second, with gaps for inserted or deleted material."""
    band, gap = 30, 0.28
    n, m = len(base), len(donor)
    previous = {j: j * gap for j in range(min(m, band) + 1)}
    trace = {}
    for i, frame in enumerate(base, 1):
        centre = round(i * m / n)
        row = {}
        for j in range(max(0, centre - band), min(m, centre + band) + 1):
            diagonal = previous.get(j - 1, inf) + frame.distance(donor[j - 1]) if j else inf
            costs = (diagonal, previous.get(j, inf) + gap, row.get(j - 1, inf) + gap)
            row[j] = min(costs)
            trace[i, j] = costs.index(row[j])
        previous = row

    if previous.get(m, inf) == inf:
        return []
    i, j = n, m
    path = []
    while i and j:
        move = trace[i, j]
        if move == 0:
            path.append(((i - 1) * FPS, (j - 1) * FPS))
        if move != 2:
            i -= 1
        if move != 1:
            j -= 1
    return path[::-1]


def _refine(base: Sequence[Frame], donor: Sequence[Frame], i: int, j: int) -> Anchor | None:
    # Include the strongest nearby scene transition in the fine comparison.
    end = min(i + FPS, len(base))
    change = max(range(i + 1, end), key=lambda k: base[k].distance(base[k-1]), default=i)
    points = sorted({i, (i + end) // 2, max(i, change - 1), change})
    if max(base[k].texture for k in points) < 8:
        return None

    def cost(start: int) -> float:
        return sum(base[k].distance(donor[start + k - i]) for k in points) / len(points)

    candidates = range(max(0, j - FPS), min(j + FPS + 1, len(donor) - (points[-1] - i)))
    scores = sorted((cost(k), abs(k - j), k) for k in candidates)
    if not scores:
        return None
    distance, _, best = scores[0]
    if distance > (0.20 if min(base[i].texture, donor[best].texture) >= 18 else 0.14):
        return None
    # A still or loop matching several widely separated positions proves no timing.
    if any(d <= distance + 0.002 and abs(k - best) >= FPS for d, _, k in scores[1:]):
        return None
    return Anchor(i / FPS, best / FPS, distance)


def _p90(values: Sequence[float]) -> float:
    return sorted(values)[ceil(len(values) * 0.9) - 1]


def collect(base: Sequence[Frame], donor: Sequence[Frame]) -> Evidence:
    coarse_base, coarse_donor = base[::FPS], donor[::FPS]
    samples = min(len(coarse_base), len(coarse_donor))
    anchors = []
    for i, j in _path(coarse_base, coarse_donor):
        match = _refine(base, donor, i, j)
        if match and (not anchors or match.donor > anchors[-1].donor):
            anchors.append(match)
    distances = [a.distance for a in anchors] or [1.0]
    return Evidence(len(base) / FPS, len(donor) / FPS, samples, tuple(anchors),
                    len(anchors) / max(1, samples), median(distances), _p90(distances))


def _steps(anchors: Sequence[Anchor], residuals: list[float]) -> tuple[Step, ...]:
    """Look for persistent shifts after removing linear drift. Never repair them."""
    width = max(3, min(12, len(anchors) // 10))
    changes = []
    last = -width
    for i in range(width, len(anchors) - width + 1):
        before = median(residuals[i-width:i])
        after = median(residuals[i:i+width])
        delta = after - before
        # Require a local jump as well as a shift between neighbouring regions.
        jump = residuals[i] - residuals[i-1]
        if abs(delta) >= 0.75 and abs(jump) >= 0.5 and i - last >= width:
            changes.append(Step(anchors[i].base, delta))
            last = i
    return tuple(changes)


def fit_timeline(anchors: Sequence[Anchor]) -> Fit:
    """Robust affine fit using the scanner's median absolute deviation filter."""
    x = [a.base for a in anchors]
    y = [a.donor for a in anchors]
    slope, intercept = linear_regression(x, y)
    errors = [b - (slope * a + intercept) for a, b in zip(x, y)]
    centre = median(errors)
    deviations = [abs(e - centre) for e in errors]
    tolerance = max(0.55, 4 * 1.4826 * median(deviations))
    inliers = [a for a, d in zip(anchors, deviations) if d <= tolerance]
    if len(inliers) >= max(3, len(anchors) / 2):
        slope, intercept = linear_regression([a.base for a in inliers], [a.donor for a in inliers])
    residuals = [b - (slope * a + intercept) for a, b in zip(x, y)]
    return Fit(slope, intercept, _p90([abs(r) for r in residuals]),
               len(inliers) / len(anchors), _steps(anchors, residuals))
