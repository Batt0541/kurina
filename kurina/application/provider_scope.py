"""Resolve provider claims independently from transport and cache lifetime."""
from kurina.domain.media import TitleDB
from kurina.domain.text import is_latin_presentation_text


def presentation_title(name: object) -> str:
    """Empty means a missing presentation claim, never a fabricated title."""
    return name.strip() if isinstance(name, str) and is_latin_presentation_text(name) else ""


def index_order(selected, absolute, source: str) -> TitleDB:
    """Join only by stable episode ID. Optional rows cannot erase selected pairs."""
    result = TitleDB(source=source)
    by_id = {}
    owners = {}
    for row in selected:
        if not isinstance(row, dict):
            continue
        try:
            eid = int(row["id"])
            season = int(row["seasonNumber"] if row.get("seasonNumber") is not None else row["season"])
            episode = int(row.get("number") or row.get("episodeNumber"))
        except (KeyError, ValueError, TypeError):
            continue
        if season < 0 or episode <= 0 or eid <= 0:
            continue
        pair = season, episode
        title = presentation_title(row.get("name"))
        if pair in owners and owners[pair] != eid:
            result.provider_issues[pair] = "multiple provider episode IDs claim this episode"
        if eid in by_id and by_id[eid][:2] != pair:
            issue = "one provider episode ID claims conflicting episode numbers"
            result.provider_issues[pair] = result.provider_issues[by_id[eid][:2]] = issue
        if row.get("seasonName"):
            result.season_names[season] = str(row["seasonName"])
        owners[pair] = eid
        title = title or result.by_season_episode.get(pair, "")
        result.by_season_episode[pair] = title
        by_id[eid] = (season, episode, title)

    result.episode_ids = owners
    result.identity_conflicts = {pair for pair in result.provider_issues if pair[0] > 0}
    for pair, title in result.by_season_episode.items():
        if not title:
            result.provider_issues.setdefault(pair, "no trusted English or Latin/romaji title")

    for row in absolute if isinstance(absolute, list) else ():
        if not isinstance(row, dict):
            continue
        try:
            number = int(row.get("number") or row.get("episodeNumber"))
            mapped = by_id[int(row["id"])]
        except (KeyError, ValueError, TypeError):
            continue
        if number <= 0:
            continue
        if number in result.by_absolute and result.by_absolute[number] != mapped:
            result.conflicting_absolutes.add(number)
        result.by_absolute[number] = mapped
    for number in result.conflicting_absolutes:
        del result.by_absolute[number]
    return result


def corroborates_selection(item: dict, pairs: set[tuple[int, int]]) -> bool:
    """Optional search evidence. No inference from counts or absent rows alone."""
    rows = item.get("episodes")
    if not pairs or not isinstance(rows, list):
        return False
    catalogue = index_order(rows, [], "search")
    return pairs.issubset(catalogue.by_season_episode)
