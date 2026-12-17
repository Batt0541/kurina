"""Private diagnostics only. No similarity score or association credential."""
from collections import Counter, defaultdict
from dataclasses import dataclass

from kurina.source_fusion.font_authority import requests


def records(doc, kind):
    result = []
    for row in doc.records:
        if row.identity.kind == kind:
            if not row.values:
                raise ValueError("Malformed record")
            if kind in ("dialogue", "comment") and row.columns != (
                    "Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR",
                    "MarginV", "Effect", "Text"):
                raise ValueError("Unexpected event layout")
            result.append(row.values)
    return tuple(result)


def fonts(doc):
    return Counter((r.authored, r.weight, r.italic) for r in requests(doc))


@dataclass(frozen=True)
class Alignment:
    exact: tuple
    style_only: tuple
    end_only: tuple
    unmatched_left: tuple
    unmatched_right: tuple


def align(left, right):
    """Pair only unique residual keys, preserving duplicate ambiguity and order indices."""
    remaining = [dict(enumerate(rows)) for rows in (left, right)]

    def pair(key):
        groups = defaultdict(lambda: ([], []))
        for side, rows in enumerate(remaining):
            for index, row in rows.items():
                groups[key(row)][side].append(index)
        pairs = []
        for a, b in groups.values():
            if len(a) == len(b) == 1:
                pairs.append((a[0], b[0]))
                del remaining[0][a[0]], remaining[1][b[0]]
        return tuple(pairs)

    exact = pair(lambda r: r)
    styles = pair(lambda r: r[:3] + r[4:])
    ends = pair(lambda r: r[:2] + r[3:])
    return Alignment(exact, styles, ends, tuple(remaining[0]), tuple(remaining[1]))
