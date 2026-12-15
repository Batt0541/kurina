"""Experimental semantic evidence for ASS tracks already paired by the caller."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from enum import Enum

from kurina.domain.inference import Confidence

from .ass import Event, Track


class Role(str, Enum):
    PRIMARY = "KRN.Dialogue.Primary"
    SECONDARY = "KRN.Dialogue.Secondary"
    SPECIAL = "KRN.Dialogue.Special"
    EXTRA = "KRN.Extra"
    OP_ROMAJI = "KRN.OP.Romaji"
    OP_KANJI = "KRN.OP.Kanji"
    OP_TRANSLATION = "KRN.OP.Translation"
    ED_ROMAJI = "KRN.ED.Romaji"
    ED_KANJI = "KRN.ED.Kanji"
    ED_TRANSLATION = "KRN.ED.Translation"
    UNKNOWN = "UNKNOWN"


DIALOGUE = {Role.PRIMARY, Role.SECONDARY, Role.SPECIAL}


@dataclass(frozen=True)
class Reference:
    source: str
    language: str
    line: int
    style: str


@dataclass(frozen=True)
class Moment:
    source: str
    language: str
    events: tuple[Event, ...]
    role: Role
    confidence: Confidence
    reasons: tuple[str, ...]
    overlaps: tuple[int, ...]  # original line numbers, same track
    song_region: str | None = None
    shared_speaker_cue: bool = False
    transferred: bool = False
    corroboration: tuple[Reference, ...] = ()

    @property
    def review(self) -> bool:
        return self.role == Role.UNKNOWN or self.confidence == Confidence.LOW

    @property
    def start(self) -> int:
        return self.events[0].start_ms

    @property
    def end(self) -> int:
        return max(e.end_ms for e in self.events)


@dataclass(frozen=True)
class Analysis:
    track: Track
    moments: tuple[Moment, ...]

    @property
    def track_role(self) -> str:
        roles = {m.role for m in self.moments} - {Role.UNKNOWN}
        if roles & DIALOGUE:
            return "FULL" if roles - DIALOGUE else "DIALOGUE-ONLY"
        if Role.EXTRA in roles:
            return "SIGNS / SONGS"
        return "SONGS-ONLY" if roles else "UNKNOWN"


@dataclass(frozen=True)
class Episode:
    tracks: tuple[Analysis, ...]

    def evidence_sources(self, role: Role) -> tuple[str, ...]:
        """Rank local evidence by role, excluding transfers. Source ID breaks ties."""
        scores = Counter()
        dedicated = set()
        for item in self.tracks:
            for m in item.moments:
                if m.role == role and not m.review and not m.transferred:
                    scores[m.source] += 2 if m.confidence == Confidence.HIGH else 1
                    if not m.shared_speaker_cue:
                        dedicated.add(m.source)
        # Multiple speakers inside one cue do not demonstrate a separate visual lane.
        return tuple(sorted(scores, key=lambda s: (s not in dedicated, -scores[s], s)))


def _hint(e: Event) -> str:
    return re.sub(r"[_./-]", " ", f"{e.style} {e.actor} {e.effect}".casefold())


def _region(e: Event) -> str | None:
    # Actor names such as Ed are not evidence of an ending song.
    label = re.sub(r"[_./-]", " ", f"{e.style} {e.effect}".casefold())
    match = re.search(r"\b(op|opening|ed|ending)(?:\d+|lyrics)?\b", label)
    return match[1][:2].upper() if match else None


def _karaoke(e: Event) -> bool:
    return bool(re.search(r"\\k[fo]?\d", "".join(e.overrides), re.I))


def _song(e: Event, peers: list[Event]) -> tuple[str | None, Role]:
    # Require karaoke, a music marker, or simultaneous authored lyric layers.
    region = _region(e)
    if not region and _karaoke(e):
        layers = {_region(p) for p in peers if _region(p) and _karaoke(p)}
        if len(layers) == 1:
            region = next(iter(layers))
    if not region:
        return None, Role.UNKNOWN
    parallel = any(_region(p) == region and p.style != e.style for p in peers)
    if not (_karaoke(e) or parallel or re.search("[♪♫]", e.visible)):
        return None, Role.UNKNOWN
    if re.search("[ぁ-ヿ一-鿿]", e.visible):
        return region, Role[f"{region}_KANJI"]
    hint = _hint(e)
    if re.search(r"\broma[n]?ji\b", hint):
        return region, Role[f"{region}_ROMAJI"]
    if re.search(r"\b(translat\w*|traduction|english|french|français|eng|fra|en|fr)\b", hint):
        return region, Role[f"{region}_TRANSLATION"]
    return region, Role.UNKNOWN


def _classify(e: Event, peers: list[Event], track: Track) -> Moment:
    text, hint = e.visible, _hint(e)

    def finding(role: Role, reason: str, confidence: Confidence = Confidence.HIGH,
                region: str | None = None) -> Moment:
        return Moment(track.source, track.language, (e,), role, confidence, (reason,),
                      tuple(p.line for p in peers), region)

    if e.start_ms == e.end_ms:
        return finding(Role.UNKNOWN, "Zero-duration record", Confidence.UNKNOWN, _region(e))
    if not text:
        return finding(Role.UNKNOWN, "No readable text", Confidence.UNKNOWN)
    if re.search(r"\b(notes?|gloss)\b", hint):
        return finding(Role.EXTRA, "Info/Translation")
    if re.search(r"^(?:tl\s*)?(?:note|translation|traduction)\s*[:\-]", text, re.I) or re.search(
            r"\b(?:means? .* in (?:spanish|english|french|japanese)|signifie .* en (?:espagnol|anglais|japonais))\b",
            text, re.I):
        return finding(Role.EXTRA, "Info/Translation")
    if re.search(r"\b(signs?|labels?|panneau|sfx|typeset|poster|screen|enseigne|effects?|letter|lettre|pen marker)\b", hint) or re.search(
            r"\\p[1-9]", "".join(e.overrides)):
        return finding(Role.EXTRA, "Sign, label or graphical effect")
    if re.search(r"\b(intro|title|credits?)\b", hint) and e.overrides and any(
            p.start_ms == e.start_ms and p.end_ms == e.end_ms and p.visible == text
            and p.overrides != e.overrides for p in peers):
        return finding(Role.EXTRA, "Layered graphical caption")
    region, song = _song(e, peers)
    if region:
        if song == Role.UNKNOWN:
            return finding(song, "Song layer ambiguous", Confidence.LOW, region)
        return finding(song, "Song region with karaoke, music marker or parallel lyrics", region=region)

    short = len(text.split()) <= 8
    attack = re.search(r"\b(attacks?|attaques?|techniques?|spells?|incantation|special call|kid[oō]|had[oō]|bakud[oō])\b", hint)
    if re.fullmatch(r"(?:bankai|shikai|bakud[oō]|had[oō]|kid[oō])[!！.]*", text, re.I) or (
            attack and short and (e.position or text.endswith(("!", "！")) or text.istitle()
                                  or text.isupper() or re.match(r"^(bakud[oō]|had[oō]) no ", text, re.I))):
        return finding(Role.SPECIAL, "Named technique or authored attack call")
    if _region(e) or _karaoke(e):
        return finding(Role.UNKNOWN, "Unconfirmed song or lyric layer", Confidence.LOW, _region(e))
    if e.position and short and not text.endswith((".", "!", "?")):
        return finding(Role.EXTRA, "Positioned label", Confidence.MEDIUM)
    lines = re.split(r"\\[Nn]", re.sub(r"\{[^}]*\}", "", e.text))
    if len(lines) >= 2 and all(re.match(r"^\s*[-–—]\s*\S", line) for line in lines[:2]):
        return replace(finding(Role.SECONDARY, "Two speakers share one cue"), shared_speaker_cue=True)
    if re.search(r"\b(secondary|concurrent|overlap|second speaker|alt dialogue)\b", hint):
        return finding(Role.SECONDARY, "Authored secondary speaker")
    if re.search(r"\b(default|dialogue|main|primary|normal)\b", hint):
        return finding(Role.PRIMARY, "Dialogue presentation", Confidence.MEDIUM)
    if attack:
        return finding(Role.UNKNOWN, "Insufficient evidence for authored hint", Confidence.LOW)
    if _layered_caption(e, peers):
        return finding(Role.EXTRA, "Layered graphical caption")
    if text.endswith((".", "?", "!")) and len(text.split()) >= 2:
        return finding(Role.PRIMARY, "Sentence-like speech", Confidence.MEDIUM)
    return finding(Role.UNKNOWN, "Unresolved content", Confidence.UNKNOWN)


def _overlaps(events: list[Event]) -> dict[int, list[Event]]:
    peers = {e.line: [] for e in events}
    active = []
    for e in events:
        if e.start_ms == e.end_ms:
            continue
        active = [p for p in active if p.end_ms > e.start_ms]
        for p in active:
            peers[p.line].append(e)
            peers[e.line].append(p)
        active.append(e)
    return peers


def _render_effects(e: Event) -> tuple[str, ...]:
    return tuple(re.findall(r"\\(?:blur|be|bord|shad)[\d.]+", "".join(e.overrides)))


def _layered_caption(e: Event, peers: list[Event]) -> bool:
    effects = _render_effects(e)
    if not e.position or not effects or not re.search(r"\\fade?\(", "".join(e.overrides)):
        return False
    return any(
        (p.style, p.actor, p.start_ms, p.end_ms, p.position, p.visible)
        == (e.style, e.actor, e.start_ms, e.end_ms, e.position, e.visible)
        and re.search(r"\\fade?\(", "".join(p.overrides))
        and (other := _render_effects(p)) and other != effects
        for p in peers
    )


def _destination(e: Event) -> tuple[float, float] | None:
    move = re.search(r"\\move\([^,]+,[^,]+,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)",
                     "".join(e.overrides))
    return (float(move[1]), float(move[2])) if move else e.position


def _same_object(m: Moment, e: Event) -> bool:
    previous = m.events[-1]
    if (previous.style, previous.actor) != (e.style, e.actor):
        return False
    if m.role == Role.SPECIAL and abs(previous.end_ms - e.end_ms) <= 50 and e.start_ms < previous.end_ms:
        # Fragments converge on the final word or phrase at a shared end time.
        return previous.visible == e.visible or any(
            e.visible.casefold() in p.visible.casefold() or p.visible.casefold() in e.visible.casefold()
            for p in m.events)
    gap = e.start_ms - previous.end_ms
    if previous.visible != e.visible:
        # A short, fixed-position reveal can overlap its next frame by one tick.
        return (m.role == Role.EXTRA and previous.position is not None
                and previous.position == e.position and -10 <= gap <= 50
                and previous.start_ms < e.start_ms and previous.end_ms < e.end_ms
                and previous.end_ms - previous.start_ms <= 250
                and e.visible.startswith(previous.visible)
                and _destination(previous) == previous.position == _destination(e))
    if (previous.start_ms, previous.end_ms) == (e.start_ms, e.end_ms):
        if previous.position == e.position:
            return _destination(previous) == _destination(e)
        # Interleaved shadow layers can have a small authored displacement.
        return bool(previous.position and e.position and _render_effects(previous)
                    and _render_effects(e) and _render_effects(previous) != _render_effects(e)
                    and all(abs(x-y) <= 2 for x, y in zip(previous.position, e.position))
                    and _destination(previous) == previous.position and _destination(e) == e.position)
    if previous.position and e.position and (
            _destination(previous) != previous.position or _destination(e) != e.position):
        return 0 <= gap <= 50 and _destination(previous) == e.position
    if not 0 <= e.start_ms - previous.end_ms <= 50:
        return False
    if previous.position and e.position:
        dx, dy = (abs(a - b) for a, b in zip(previous.position, e.position))
        # A jitter animation can move substantially along one axis between frames.
        return dx <= 8 and (dy <= 8 or (
            previous.end_ms == e.start_ms and previous.end_ms - previous.start_ms <= 100
            and dy <= 64))
    return previous.position == e.position and previous.end_ms - previous.start_ms <= 150


def _analyse(track: Track) -> Analysis:
    events = sorted(track.events, key=lambda e: (e.start_ms, e.line))
    peers = _overlaps(events)
    initial = [_classify(e, peers[e.line], track) for e in events]
    primary = {m.events[0].line for m in initial if m.role == Role.PRIMARY}
    counts = Counter(e.style for e in events if e.line in primary)
    baseline = max(counts, key=lambda s: (s.casefold() in {"default", "primary", "dialogue"}, counts[s]),
                   default=None)
    moments = []
    for m in initial:
        e = m.events[0]
        if m.role == Role.PRIMARY and baseline and any(
                p.line in primary and p.style == baseline and
                ((e.style != baseline and (p.actor != e.actor or p.layer != e.layer))
                 or (track.alignment(p) in (1, 2, 3) and track.alignment(e) in (7, 8, 9)))
                for p in peers[e.line]):
            m = replace(m, role=Role.SECONDARY, confidence=Confidence.HIGH,
                        reasons=("Overlapping baseline speech with distinct presentation",))
        elif (m.role == Role.PRIMARY and e.style != baseline and counts[e.style] >= 2
              and track.alignment(e) in (7, 8, 9) and counts[baseline] >= 2
              and e.style.casefold().startswith(baseline.casefold() + " ")):
            m = replace(m, role=Role.SECONDARY, confidence=Confidence.MEDIUM,
                        reasons=("Recurring sibling of the primary dialogue style",))
        # Search recent graphical objects across intervening labels. Special
        # calls retain their original adjacent-only grouping.
        window = 8 if m.role == Role.EXTRA else 1 if m.role == Role.SPECIAL else 0
        for index in range(len(moments) - 1, max(-1, len(moments) - window - 1), -1):
            last = moments[index]
            if last.role == m.role and last.reasons == m.reasons and _same_object(last, e):
                members = last.events + (e,)
                external = set(last.overlaps + m.overlaps) - {event.line for event in members}
                moments[index] = replace(last, events=members, overlaps=tuple(sorted(external)))
                break
        else:
            moments.append(m)
    return Analysis(track, tuple(moments))


def _aligned(source: Moment, target: Moment) -> bool:
    intersection = min(source.end, target.end) - max(source.start, target.start)
    return (intersection >= 0.6 * (target.end - target.start)
            and source.start - 300 <= target.start and target.end <= source.end + 300)


def _names(text: str) -> set[str]:
    """Recognise a short list of calls, allowing punctuation differences."""
    parts = [part.strip().rstrip(".!…") for part in text.split(",")]
    if len(parts) < 2 or not all(p[:1].isupper() and len(p.split()) == 1 for p in parts):
        return set()
    return {p.casefold() for p in parts if len(p) >= 3}


def _corroborate(target: Moment, candidates: list[Moment]) -> Moment:
    if target.role not in DIALOGUE or target.shared_speaker_cue:
        return target
    supporting = [m for m in candidates if m.source != target.source
                  and m.language.casefold() != target.language.casefold()
                  and _aligned(m, target)]
    if not supporting:
        return target
    refs = tuple(Reference(m.source, m.language, m.events[0].line, m.events[0].style)
                 for m in supporting)
    roles = {m.role for m in supporting}
    if len(roles) > 1 or target.role == Role.SPECIAL and Role.SECONDARY in roles:
        return replace(target, confidence=Confidence.LOW, corroboration=refs,
                       reasons=target.reasons + ("Conflicting aligned roles",))
    if target.role in roles:
        return replace(target, confidence=Confidence.HIGH, corroboration=refs,
                       reasons=target.reasons + ("Aligned independent role evidence",))
    text = target.events[0].visible
    names = _names(text)
    shared_names = any(names & _names(e.visible) for m in supporting for e in m.events)
    if (roles == {Role.SPECIAL} and len(text.split()) <= 8
            and (text.endswith(("!", "！")) or shared_names)
            and not re.search(r"\b(means?|in other words|because|signifie|autrement dit)\b", text, re.I)):
        return replace(target, role=Role.SPECIAL, confidence=Confidence.HIGH,
                       transferred=True, corroboration=refs,
                       reasons=target.reasons + ("Aligned authored technique and short target call",))
    # Timing alone cannot establish secondary speech or an attack call.
    return target


def analyse(*tracks: Track) -> Episode:
    """Analyse one already paired episode. No inference about timeline safety."""
    if len({t.source for t in tracks}) != len(tracks):
        raise ValueError("Provide unique source identifiers for each ASS track")
    original = tuple(_analyse(t) for t in tracks)
    # Only independently authored evidence can teach another track. No cascades.
    candidates = [m for item in original for m in item.moments
                  if m.role in (Role.SPECIAL, Role.SECONDARY)
                  and not m.shared_speaker_cue and m.confidence == Confidence.HIGH
                  and m.language.casefold() not in ("", "und")]
    return Episode(tuple(
        Analysis(item.track, tuple(_corroborate(m, candidates) for m in item.moments))
        if item.track.language.casefold() not in ("", "und") else item
        for item in original
    ))
