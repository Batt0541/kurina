"""Resolve numeric episodes within a named subset of the selected order."""
from collections import defaultdict
import os
import re

from kurina.domain.media import EpisodeCoordinate
from .decisions import policy_key
from .episode_order import NumberingScope, OrderDecision
from .series import release_stem, series_identity_key

EMBEDDED = re.compile(r"(?i)(?:^|[ ._-])s(\d{1,3})(?=$|[ ._-])")


def release_group(path, root):
    for folder in path.parents:
        if folder != root and root not in folder.parents:
            break
        match = EMBEDDED.search(folder.name)
        if match:
            return release_stem(folder.name[:match.start()]).strip(" ._-")
        if folder == root:
            break
    return ""


def _tokens(text):
    return set(series_identity_key(text.replace("_", " ")).split()) - {
        "the", "of", "season", "part", "series", "complete", "collection", "multi",
        "web", "webrip", "bluray", "1080p", "720p", "x265", "aac"}


def _scope_seasons(text, series, titles):
    words = _tokens(text) - series
    if not words or not any(w.isalpha() for w in words):
        return ()
    return tuple(sorted(s for s, label in titles.season_names.items()
                        if s > 0 and words <= _tokens(label)))


def _title_conflict(sources, targets, titles):
    lookup = defaultdict(set)
    for pair, title in titles.by_season_episode.items():
        if title:
            lookup[series_identity_key(title)].add(pair)
    for path, (_, n) in sources.items():
        match = re.match(rf"(?i)^(?:ep?|episode)?0*{n}[ ._-]+(.+)", release_stem(path.stem))
        if match:
            hits = lookup.get(series_identity_key(match[1]))
            if hits and targets[path] not in hits:
                return True
    return False


def reconcile_scope(rows, root, profile, titles):
    series = set()
    for key in ("profile_name", "show_name", "library_name"):
        series.update(_tokens(profile.get(key) or ""))
    if any(s is None for _, _, s in rows):
        if _scope_seasons(root.name, series, titles):
            # A flat named subset has no group evidence distinguishing a
            # partial season from a collection ordinal.
            unanchored = {p: (s, n) for p, n, s in rows if s != 0}
            return OrderDecision(titles.order, unanchored, 0, (),
                                 reason="Named collection lacks structural anchors. Verify its episode order.")
        return None
    sources = {p: (s, n) for p, n, s in sorted(rows, key=lambda row: (row[2], row[1], row[0]))
               if s > 0}
    if not sources:
        return None
    groups = defaultdict(list)
    for s, n in sources.values():
        groups[s].append(n)
    labels = {release_group(p, root) for p in sources} - {""}
    candidates = {name: _scope_seasons(name, series, titles) for name in sorted(labels | {root.name})}
    matches = {scope for scope in candidates.values() if scope}
    invalid = sum(pair not in titles.by_season_episode for pair in sources.values())
    numbers = list(groups.values())
    continuous = all(a[-1] < b[0] for a, b in zip(numbers, numbers[1:]))
    if not matches and not labels and not (len(groups) > 1 and continuous):
        return None

    decision = OrderDecision(titles.order, sources, invalid, ())

    def review(reason):
        decision.reason = reason
        return decision

    if len(set(sources.values())) != len(sources):
        return review("Duplicate scoped episode. Check the release groups.")
    if not matches:
        if not invalid and labels and all(_tokens(label) == series for label in labels) and not (
                continuous and len(groups) > 1):
            return None
        return review("No reliable provider scope for these release groups. Verify season labels.")
    if len(matches) != 1 or any(not candidates[name] and _tokens(name) - series for name in labels):
        return review("Conflicting collection identities. Verify the provider scope.")
    seasons = matches.pop()
    name = next(key for key, value in candidates.items() if value == seasons)
    if seasons != tuple(range(seasons[0], seasons[-1]+1)):
        return review("Non-adjacent provider scopes match. Verify the collection.")
    catalogue = sorted(pair for pair in titles.by_season_episode if pair[0] in seasons)
    sizes = {s: sum(pair[0] == s for pair in catalogue) for s in seasons}
    if not all(sizes.values()) or catalogue != [(s, e) for s in seasons for e in range(1, sizes[s]+1)]:
        return review("Incomplete provider scope. Check the season boundaries.")

    # Use the actual group and ordinal even for partial selections. Never
    # enumerate the selected files to calculate offsets.
    if (set(groups) <= set(seasons) and seasons[0] != 1
            and all(1 <= s <= len(seasons) for s in groups)):
        return review("Both canonical and release group numbers fit. Verify the starting season.")
    if set(groups) <= set(seasons):
        relative = {s: s for s in groups}
    elif all(1 <= s <= len(seasons) for s in groups):
        relative = {s: seasons[s-1] for s in groups}
    else:
        return review("Source groups cannot be anchored to provider seasons.")
    local = {p: (relative[s], n) for p, (s, n) in sources.items()}
    local_ok = all(pair in titles.by_season_episode for pair in local.values())
    absolute = {p: catalogue[n-1] for p, (s, n) in sources.items() if 1 <= n <= len(catalogue)}
    absolute_ok = (continuous and len(absolute) == len(sources)
                   and all(absolute[p][0] == relative[s] for p, (s, _) in sources.items()))
    if local_ok and absolute_ok and local != absolute:
        return review("Both relative and continuous numbering fit. Verify the episode titles.")
    if local_ok:
        targets, mode = local, "season-relative"
    elif absolute_ok:
        targets, mode = absolute, "scoped absolute"
    else:
        return review("Overlapping ordinals or incompatible season boundaries. Check for missing groups.")
    if _title_conflict(sources, targets, titles):
        return review("Episode titles contradict the proposed provider scope.")
    if targets == sources:
        return None
    ids = tuple(titles.episode_ids.get(pair) for pair in catalogue)
    if None in ids or len(set(ids)) != len(ids) or titles.identity_conflicts.intersection(catalogue):
        return review("Missing or conflicting provider episode IDs in this collection.")
    scope_ids = set(ids)
    for order, other in titles.other_orders.items():
        subset = tuple(i for i in other if i in scope_ids)
        if len(subset) == len(ids) and subset != ids:
            return review(f"Competing {order} ordering within this collection.")
    decision.context = (os.environ.get("KURINA_SESSION_ID"), root, policy_key(profile), tuple(rows),
                        titles.order, tuple(sorted(titles.season_names.items())),
                        tuple(sorted(titles.other_orders.items())), tuple(sorted(titles.by_season_episode.items())),
                        ids, mode)
    decision.scope = NumberingScope(name, mode,
                                    tuple((s, ns[0], ns[-1]) for s, ns in groups.items()),
                                    tuple(sizes.items()))
    decision.reason = "Collection labels, ordinal ranges and provider boundaries agree."
    for p, pair in targets.items():
        decision.coordinates[p] = EpisodeCoordinate(
            sources[p], sources[p][1], pair, titles.episode_ids[pair], titles.order,
            titles.season_names[pair[0]], titles.by_season_episode[pair])
    decision.state = "pending"
    return decision
