"""Reconcile release coordinates within the selected provider order."""
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
import os

from kurina.application.decisions import policy_key
from kurina.application.series import PAIR, filename_hint, release_stem, series_identity_key
from kurina.domain.media import EpisodeCoordinate, TitleDB


def code(pair):
    return "S%02dE%02d" % pair


@dataclass(frozen=True)
class NumberingScope:
    name: str
    mode: str
    groups: tuple
    season_sizes: tuple

    def lines(self):
        return [
            f"Source scope: {self.name} · {self.mode}",
            "Source groups: " + ", ".join(f"S{s:02} {start}–{end}" for s, start, end in self.groups),
            "Provider scope: " + ", ".join(f"S{s:02} ({size})" for s, size in self.season_sizes),
        ]


@dataclass
class OrderDecision:
    order: str
    sources: dict
    invalid: int
    context: tuple
    coordinates: dict = field(default_factory=dict)
    reason: str = ""
    state: str = "unresolved"
    scope: Optional[NumberingScope] = None
    window_search: tuple = ()

    def scope_lines(self):
        if not self.scope:
            return []
        return [*self.scope.lines(), f"Literal coverage: {len(self.sources)-self.invalid}/{len(self.sources)}"]

    @property
    def confirmed(self):
        return self.state == "confirmed"

    def matches(self, other):
        return bool(other and other.confirmed and self.context == other.context
                    and self.coordinates == other.coordinates)

    def preview_lines(self):
        rows = list(self.coordinates.values())
        examples = []
        for i, row in enumerate(rows):
            boundary = (row.source[0], row.canonical[0])
            if i in (0, len(rows)-1) or any(
                (other.source[0], other.canonical[0]) != boundary for other in (rows[i-1], rows[i+1])
            ):
                examples.append(row.describe())
        if len(examples) > 14:
            examples = examples[:7] + ["…"] + examples[-7:]
        return ["EPISODE ORDER TRANSLATION",
                f"Release seasons: {len({s for s, _ in self.sources.values()})} · TheTVDB order: {self.order}",
                f"Literal coordinates absent: {self.invalid} · proposed coverage: {len(rows)}/{len(self.sources)}",
                *self.scope_lines(), self.reason, *examples]

    def diagnostics(self):
        mapped = len(self.coordinates) if self.confirmed else 0
        lines = ["NUMBERING SCHEME", *self.scope_lines(), f"Release-specific season numbering → TheTVDB {self.order}",
                 f"Translation: {self.state} · {self.reason}",
                 f"Selected regular episodes: {len(self.sources)} · mapped: {mapped} · unresolved: {len(self.sources)-mapped}"]
        if self.window_search:
            lines.extend(("PROVIDER WINDOW SEARCH", *self.window_search))
        if self.confirmed:
            lines.extend(row.describe() for row in self.coordinates.values())
        return lines


def _contiguous(pairs):
    """Require both the beginning and every boundary, independent of path order."""
    previous = (1, 0)
    for season, episode in pairs:
        s, e = previous
        if (season, episode) not in ((s, e+1), (s+1, 1)):
            return False
        previous = season, episode
    return True


def _title_positions(sources, canonical, titles):
    by_title = defaultdict(list)
    for position, pair in enumerate(canonical, 1):
        title = series_identity_key(titles.by_season_episode[pair])
        if title:
            by_title[title].append(position)
    anchors = {}
    for path in sources:
        stem = release_stem(path.stem)
        marker = PAIR.search(stem)
        if marker:
            matches = by_title.get(series_identity_key(stem[marker.end():]), [])
            if len(matches) == 1:
                anchors[path] = matches[0]
    return anchors


def reconcile_order(explicit, conflicts, root: Path, profile, titles: TitleDB):
    """Propose a translation, never grant permission to use one."""
    sources = dict(sorted(((p, pair) for p, pair in explicit.items() if pair[0] > 0),
                          key=lambda item: (item[1], item[0])))
    canonical = sorted(pair for pair in titles.by_season_episode if min(pair) > 0)
    invalid = sum(pair not in titles.by_season_episode for pair in sources.values())
    if not canonical or not sources:
        return None
    anchors = _title_positions(sources, canonical, titles)
    contradictory_titles = sum(canonical[pos-1] != sources[p] for p, pos in anchors.items())
    if not invalid and not contradictory_titles:
        return None
    ids = tuple(titles.episode_ids.get(pair) for pair in canonical)
    context = (os.environ.get("KURINA_SESSION_ID"), root, policy_key(profile), titles.order,
               tuple(sorted(explicit.items())), tuple(canonical), ids,
               tuple(titles.by_season_episode[p] for p in canonical),
               tuple(sorted(titles.season_names.items())), tuple(sorted(titles.other_orders.items())))
    decision = OrderDecision(titles.order, sources, invalid, context)

    def review(reason):
        decision.reason = reason
        return decision

    seasons = {s for s, _ in sources.values()}
    if conflicts or len(set(sources.values())) != len(sources):
        return review("Duplicate or contradictory source coordinates. Check the release.")

    names = {series_identity_key(str(profile.get(k) or "")) for k in ("profile_name", "show_name", "library_name")}
    names.update(series_identity_key(t) for t in profile.get("episode_detection", {}).get("show_tokens", []))
    names.discard("")
    hints = {series_identity_key(h.title) for p in sources if (h := filename_hint(p))}
    root_name = series_identity_key(root.name)
    root_match = any(f" {name} " in f" {root_name} " for name in names)
    identified = hints or root_match or profile.get("metadata", {}).get("series_id")
    if not names or hints - names or not identified:
        return review("The release does not independently corroborate the selected series.")
    n = len(sources)
    complete = (len(seasons) > 1 and _contiguous(sources.values()) and n <= len(canonical)
                and (n == len(canonical) or canonical[n][0] != canonical[n-1][0]))
    if complete:
        positions = dict(zip(sources, range(1, n+1)))
        if any(positions[p] != pos for p, pos in anchors.items()):
            return review("Episode titles contradict flattened release order.")
        decision.reason = "Contiguous release seasons align with a complete provider season range."
    elif len(anchors) == n and n >= 2 and len(seasons) == 1:
        # A partial season has no known starting offset. Require every title
        # to independently pin the same offset, including any holes.
        offsets = {anchors[p] - e for p, (_, e) in sources.items()}
        if len(offsets) != 1 or min(offsets) < 0:
            return review("Provider title matches disagree about the source season offset.")
        positions = anchors
        decision.reason = "Unique provider titles independently establish the partial season offset."
    else:
        return review("Incomplete release boundaries. Verify the source sequence or select a complete range.")

    end = max(positions.values())
    relevant = canonical[:end]
    if (not _contiguous(relevant) or None in ids[:end] or len(set(ids[:end])) != end
            or titles.identity_conflicts.intersection(relevant)):
        return review("The provider sequence has missing or conflicting identities. Check the selected order.")

    for order, other in titles.other_orders.items():
        if len(other) >= end and set(other[:end]) == set(ids[:end]) and other[:end] != ids[:end]:
            if any(other[i-1] != ids[i-1] for i in positions.values()) and not any(
                    other[i-1] != ids[i-1] for i in anchors.values()):
                return review(f"Competing {order} episode order. Verify the intended provider order.")
    for path, pos in positions.items():
        pair = canonical[pos-1]
        decision.coordinates[path] = EpisodeCoordinate(
            sources[path], pos, pair, ids[pos-1], titles.order,
            titles.season_names.get(pair[0], ""), titles.by_season_episode[pair])
    decision.state = "pending"
    return decision
