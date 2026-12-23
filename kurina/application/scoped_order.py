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


def _windows(titles, extent):
    """Yield adjacent regular seasons with the requested span, excluding holes."""
    episodes = defaultdict(list)
    for s, e in sorted(titles.by_season_episode):
        if s > 0 and e > 0:
            episodes[s].append(e)
    for start in episodes:
        pairs = []
        season = start
        while season in episodes and len(pairs) < extent:
            numbers = episodes[season]
            if numbers != list(range(1, len(numbers)+1)):
                break
            pairs.extend((season, e) for e in numbers)
            season += 1
        if len(pairs) == extent:
            yield tuple(range(start, season)), pairs


def _discover(decision, groups, continuous, root, labels, series, titles, anchors):
    """Compare complete release spans. Partial ranges need an independent anchor."""
    sources = decision.sources
    group_ids = tuple(groups)
    cues = {frozenset(_tokens(name) - series) for name in labels}
    cues.discard(frozenset())
    root_words = _tokens(root.name)
    root_cue = root_words - series
    # A release prefix or a series-qualified collection root is independent
    # evidence. An arbitrary download directory is not.
    if len(cues) > 1 or (cues and series & root_words and root_cue and root_cue not in cues):
        decision.reason = "Conflicting collection identities. Verify the source groups."
        return None
    cue = next(iter(cues), root_cue)
    if (len(groups) < 2 or not series or not any(w.isalpha() for w in cue)
            or not (cues or series & root_words)
            or group_ids != tuple(range(group_ids[0], group_ids[-1]+1))):
        decision.reason = "No independent collection and group anchors. Verify the provider scope."
        return None

    if continuous:
        extent = max(n for _, n in sources.values())
        # Without a named anchor allow one internal omission, never a
        # shifted start or a sparse range that merely ends at this count.
        if min(n for _, n in sources.values()) != 1 or extent - len(sources) > 1:
            decision.reason = "Incomplete scoped span. Verify the starting ordinal and provider range."
            return None
    else:
        if any(ns != list(range(1, len(ns)+1)) for ns in groups.values()):
            decision.reason = "Overlapping or partial groups lack reliable reset boundaries."
            return None
        extent = len(sources)

    name = next((label for label in sorted(labels) if _tokens(label) - series), root.name)
    evidence = [f"Source scope: {name} · {len(groups)} groups · {len(sources)} regular episodes",
                "Rejected whole-series fallback: the release has a distinct collection cue."]
    contenders = []
    for seasons, pairs in _windows(titles, extent):
        label = f"S{seasons[0]:02}–S{seasons[-1]:02}"
        if not set(anchors).issubset(seasons):
            evidence.append(f"{label} rejected: excludes a matching collection label.")
            continue
        if seasons[0] == 1:
            evidence.append(f"{label} rejected: no independent anchor to the series premiere.")
            continue
        if continuous:
            targets = {p: pairs[n-1] for p, (_, n) in sources.items()}
        else:
            if len(seasons) != len(groups):
                continue
            relative = dict(zip(groups, seasons))
            targets = {p: (relative[s], n) for p, (s, n) in sources.items()}
            if set(targets.values()) != set(pairs):
                continue
        if _title_conflict(sources, targets, titles):
            evidence.append(f"{label} rejected: conflicting episode title.")
            continue
        canonical = not labels and group_ids == seasons
        support = "canonical folders" if canonical else "collection cue and compatible ordinal span"
        evidence.append(f"{label} · {extent} episodes · coverage {len(targets)}/{len(sources)} · {support}")
        contenders.append((canonical, seasons, label))
    if any(canonical for canonical, _, _ in contenders):
        contenders = [row for row in contenders if row[0]]
    if len(contenders) == 1:
        _, seasons, label = contenders[0]
        decision.window_search = (*evidence, f"Selected canonical scope: {label}")
        return seasons, name
    decision.window_search = tuple(evidence)
    if contenders:
        ranges = ", ".join(label for _, _, label in contenders)
        decision.reason = f"Competing provider windows ({ranges}). Verify titles or canonical folders."
    else:
        decision.reason = "No reliable provider window. Verify source ordinals and provider evidence."
    return None


def reconcile_scope(rows, root, profile, titles):
    series = set()
    for key in ("profile_name", "show_name", "library_name"):
        series.update(_tokens(profile.get(key) or ""))
    if any(s is None for _, _, s in rows):
        parent, separator, collection = root.name.partition(" - ")
        named_subset = (separator and _tokens(parent) == series
                        and any(word.isalpha() for word in _tokens(collection) - series))
        if named_subset or _scope_seasons(root.name, series, titles):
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
    if len(matches) > 1 or (matches and any(not candidates[key] and _tokens(key) - series for key in labels)):
        return review("Conflicting collection identities. Verify the provider scope.")
    anchors = next(iter(matches), ())
    named_size = sum(s in anchors and e > 0 for s, e in titles.by_season_episode)
    # A lone matching label may identify one season of a larger release.
    # Require any expanded window to contain the known anchor.
    if not anchors or (continuous and len(groups) > 1 and numbers[-1][-1] > named_size):
        if not anchors and not invalid and labels and all(_tokens(label) == series for label in labels) and not (
                continuous and len(groups) > 1):
            return None
        found = _discover(decision, groups, continuous, root, labels, series, titles, anchors)
        if not found:
            return decision
        seasons, name = found
    else:
        seasons = anchors
        name = next(key for key, value in candidates.items() if value == seasons)
    if seasons != tuple(range(seasons[0], seasons[-1]+1)):
        return review("Non-adjacent provider scopes match. Verify the collection.")
    catalogue = sorted(pair for pair in titles.by_season_episode if pair[0] in seasons)
    sizes = {s: sum(pair[0] == s for pair in catalogue) for s in seasons}
    if not all(sizes.values()) or catalogue != [(s, e) for s in seasons for e in range(1, sizes[s]+1)]:
        return review("Incomplete provider scope. Check the season boundaries.")

    # Use the actual group and ordinal even for partial selections. Never
    # enumerate the selected files to calculate offsets.
    relative = {}
    if set(groups) <= set(seasons):
        if seasons[0] != 1 and all(1 <= s <= len(seasons) for s in groups):
            return review("Both canonical and release group numbers fit. Verify the starting season.")
        relative = {s: s for s in groups}
    elif all(1 <= s <= len(seasons) for s in groups):
        relative = {s: seasons[s-1] for s in groups}
    local = {p: (relative[s], n) for p, (s, n) in sources.items() if s in relative}
    local_ok = bool(local) and all(pair in titles.by_season_episode for pair in local.values())
    absolute = {p: catalogue[n-1] for p, (s, n) in sources.items() if 1 <= n <= len(catalogue)}
    full_span = (len(groups) > 1 and numbers[0][0] == 1
                 and max(n for _, n in sources.values()) == len(catalogue))
    absolute_ok = (continuous and len(absolute) == len(sources)
                   and (full_span or all(absolute[p][0] == relative.get(s) for p, (s, _) in sources.items())))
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
    if not decision.window_search:
        decision.window_search = (
            f"Selected canonical scope: S{seasons[0]:02}–S{seasons[-1]:02} · matching collection labels",
            f"Regular episodes: {len(catalogue)} · coverage {len(targets)}/{len(sources)}",
        )
    decision.reason = "Collection evidence and ordinal ranges support this provider window."
    for p, pair in targets.items():
        decision.coordinates[p] = EpisodeCoordinate(
            sources[p], sources[p][1], pair, titles.episode_ids[pair], titles.order,
            titles.season_names.get(pair[0], ""), titles.by_season_episode[pair])
    decision.state = "pending"
    return decision
