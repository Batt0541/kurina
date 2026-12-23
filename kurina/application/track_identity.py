"""Offline semantic evidence and selection policy, independent of Terminal and storage."""
import re
from typing import Mapping

from kurina.application.series import ORDINAL, PAIR
from kurina.domain.inference import Confidence
from kurina.domain.media import Track, TrackIdentity

_TAG = re.compile(r"([a-z]{2,3})(?:-[a-z]{4})?(?:-([a-z]{2}|\d{3}))?(?:-[a-z0-9]{5,8})*", re.I)
_TITLE_TAG = re.compile(r"\b(es|pt|fr|en|ja|it)[-_]([a-z]{2}|\d{3})\b")
_REGIONS = (
    ("es", "419", r"spa[- ]la|latam|latin america[n]?|latinoamerica|latino"),
    ("es", "ES", r"spain|espana|castilian|castellano|european spanish|espanol europeo"),
    ("es", "MX", r"mexic(?:o|an|ana|ano)"),
    ("es", "AR", r"argentin(?:a|ian|o)"),
    ("pt", "BR", r"brasil|brazil|brazilian|brasileir[oa]"),
    ("pt", "PT", r"portugal|european portuguese|portugues europeu"),
)


def title_regions(text):
    tags = {(lang, region.upper()) for lang, region in _TITLE_TAG.findall(text)}
    for lang, region, pattern in _REGIONS:
        if re.search(r"\b(?:" + pattern + r")\b", text):
            tags.add((lang, region))
    return tags


def language_claim(t: Track, aliases: Mapping[str, str]):
    tag = _TAG.fullmatch(t.language_ietf.strip().replace("_", "-"))
    ietf = aliases.get(tag[1].lower(), "") if tag else ""
    declared = aliases.get(t.language.strip().lower(), "")
    tags = title_regions(t.text)
    names = {aliases[word] for word in re.findall(r"\w+", t.text) if word in aliases and len(word) > 2}
    if t.text in aliases:
        names.add(aliases[t.text])
    names.update(lang for lang, _ in tags)
    lang = ietf or declared or (next(iter(names)) if len(names) == 1 else "")
    evidence = []
    if t.language_ietf:
        evidence.append(f"IETF {t.language_ietf}")
    if t.language:
        evidence.append(f"Matroska {t.language}")
    if names:
        evidence.append(f"title {t.name}")
    unsupported = (tag and tag[1].lower() not in {"und", "zxx", "mul"} and not ietf)
    foreign_code = t.language.lower() not in {"", "und", "zxx", "mul"} and not declared
    conflict = bool(unsupported or foreign_code) or len(names | ({ietf, declared} - {""})) > 1
    region = (tag[2] or "").upper() if ietf else ""
    regions = {r for base, r in tags if base == lang}
    conflict |= len(regions | ({region} if region else set())) > 1
    if not region and len(regions) == 1:
        region = next(iter(regions))
    if conflict:
        evidence.append("unsupported or contradictory language or region evidence")
    return lang, region, conflict, evidence


def describe(t, aliases, family, source, role_hint="", role_evidence=()):
    lang, region, conflict, evidence = language_claim(t, aliases)
    if t.commentary:
        role = "commentary"
    elif t.type == "audio":
        role = "description" if t.visual_impaired else "dialogue"
    elif t.forced:
        role = "forced"
    elif re.search(r"\b(?:songs?|karaoke)\b", t.text):
        role = "songs/signs"
    elif t.hearing_impaired:
        role = "sdh"
    else:
        role = role_hint or "unknown"
    evidence.extend(role_evidence)
    if t.commentary or t.visual_impaired or t.hearing_impaired:
        evidence.append(f"special-purpose flag or title: {role}")
    release_hint = ""
    if not lang and t.type == "subtitles" and re.search(r"(?i)(?<![a-z])vostfr(?![a-z])", source.name):
        release_hint = "fr"
        evidence.append("VOSTFR release hint suggests French, confirmation required")
    confidence = Confidence.LOW if conflict else Confidence.HIGH
    if not conflict and not t.language_ietf and t.language.lower() in {"", "und"} and not region:
        confidence = Confidence.MEDIUM
    return TrackIdentity(t, lang, region, role, family or "",
                         confidence if lang else Confidence.UNKNOWN,
                         confidence if region else Confidence.UNKNOWN, tuple(evidence), conflict, release_hint)


def regional_choice(identities, preferences):
    """Return a unique supported winner, ASK, or None for ordinary source ranking."""
    if len(identities) < 2:
        return None
    if any(i.conflict for i in identities):
        return "ASK"
    regions = {i.region for i in identities}
    if regions == {""} or len({i.role for i in identities}) > 1:
        return "ASK"
    for tag in preferences:
        if "-" not in tag:
            if "" in regions:
                return "ASK"
            continue
        matches = [i for i in identities if i.region and f"{i.language}-{i.region}".lower() == tag.lower()]
        if matches:
            return matches[0].track if len(matches) == 1 else "ASK"
        if "" in regions:
            return "ASK"
    return "ASK" if len(regions) > 1 else None


def in_scope(first, other, scope):
    if first is other or scope == "batch":
        return True
    if scope == "season":
        return first.identity.season is not None and first.identity.season == other.identity.season
    if scope == "cohort":
        return cohort(first) == cohort(other)
    return False


def cohort(plan):
    """Mask only the ordinal, keeping season, group, revision and technical tokens."""
    name = plan.source.stem.casefold()
    match = PAIR.search(name)
    if match:
        start, end = match.span(2 if match[2] else 4)
    else:
        match = ORDINAL.search(name) or re.search(r"(?:^| - )(\d{1,4})(?=$|[ ._-])", name)
        if not match:
            return plan.source
        start, end = match.span(1)
    return plan.source.parent, plan.identity.season, name[:start], name[end:]


def candidate_key(claims):
    return sorted([list(i.signature) for i in claims])


def reusable(claims):
    return (len({i.signature for i in claims}) == len(claims)
            and all(i.language and i.role != "unknown" and not i.conflict
                    and (i.region or i.family) for i in claims))


def remembered_index(saved, claims):
    if not saved or not reusable(claims) or saved.get("signature") != candidate_key(claims):
        return None
    return next((n for n, i in enumerate(claims) if list(i.signature) == saved.get("chosen")), None)
