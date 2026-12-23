"""Reconcile the original observations, independently of the size of the work queue."""
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from uuid import NAMESPACE_URL, uuid5

from kurina.domain.batch import EpisodeTerminalState as State, RunOutcome
from kurina.domain.media import EpisodePlan
from kurina.application.episode_identity import season_context_for_path


@dataclass
class Observation:
    key: str
    source: Path
    plan: Optional[EpisodePlan] = None
    exclusion: str = ""
    issue: str = ""
    compliant: bool = False
    movie: bool = False
    streams: Optional[tuple] = None
    structural_season: Optional[int] = None

    @property
    def destination(self):
        if not self.plan:
            return None
        p = self.plan
        return p.processed_output or (p.source if self.compliant or p.status == "DONE" else p.output)

    @property
    def resolved(self):
        if not self.plan:
            return False
        identity = self.plan.identity
        return bool(identity.title) if self.movie else identity.season is not None and identity.episode is not None


def source_streams(plan):
    return tuple(sorted(t["id"] for t in (plan.source_json or {}).get("tracks", [])
                        if t.get("type") in {"audio", "subtitles"}))


class Selection:
    """Bind once at discovery. Rebuilt plans retain their original observation ID."""
    def __init__(self, paths, root=None):
        self.inference = None
        self.outcome = None
        self.items = {}
        self.by_source = {}
        for path in sorted(set(paths)):
            key = uuid5(NAMESPACE_URL, path.absolute().as_uri()).hex
            season = season_context_for_path(path, root) if root is not None else None
            self.items[key] = Observation(key, path, structural_season=season)
            self.by_source[path] = self.items[key]

    def bind(self, plan):
        item = self.items[plan.observation_id] if plan.observation_id else self.by_source[plan.source]
        plan.observation_id = item.key
        if plan.source_json is not None and item.streams is None:
            item.streams = source_streams(plan)
        item.plan = plan
        return item

    def exclude(self, path, reason):
        item = self.by_source[path]
        if not reason.strip() or item.plan is not None:
            raise ValueError("A file exclusion requires an explicit reason before planning")
        item.exclusion = reason

    def coverage(self):
        items = list(self.items.values())
        resolved = sum(i.resolved for i in items)
        excluded = sum(bool(i.exclusion) for i in items)
        conflicts = sum(bool(i.issue or (i.plan and i.plan.status == "REVIEW")) for i in items)
        return (f"Original selection: {len(items)} · resolved: {resolved} · "
                f"unresolved: {len(items)-resolved-excluded} · review: {conflicts} · excluded: {excluded}")


@dataclass
class Summary:
    outcome: RunOutcome
    counts: Counter
    tracks: Counter
    verified: int
    planned: int
    processed: int
    lines: list = field(default_factory=list)
    details: list = field(default_factory=list)

    @property
    def verdict(self):
        return self.outcome.verdict

    @property
    def complete(self):
        return self.verdict in {"SUCCESS", "SUCCESS WITH KNOWN LIMITATIONS"}


def regional_equivalents(claims):
    """Only explicit regional alternatives serving the same purpose can substitute."""
    return (len({(i.track.type, i.language, i.role) for i in claims}) == 1
            and all(i.language and i.region and not i.conflict and i.role in {"dialogue", "full", "forced", "songs/signs"}
                    for i in claims)
            and len({i.region for i in claims}) == len(claims))


def track_account(item):
    plan = item.plan
    if not plan:
        return {}, ""
    states = plan.track_dispositions
    ids = item.streams
    if ids is None or ids != source_streams(plan) or ids != tuple(sorted(states)):
        return states, "Missing or inconsistent source stream inventory"
    selected = [t.id for t in plan.roles.values() if t.type in {"audio", "subtitles"}]
    for track in [*plan.roles.values(), *plan.drop_tracks]:
        if track.type in {"audio", "subtitles"} and (
                track.id not in states or plan.track_identities[track.id].track != track):
            return states, "Stream differs from the classified source"
    dropped = {t.id for t in plan.drop_tracks}
    if (len(selected) != len(set(selected)) or set(selected) & dropped
            or set(selected) & plan.excluded_ids or not plan.excluded_ids <= dropped):
        return states, "Contradictory stream decisions"
    if set(selected) | dropped != set(ids):
        return states, "Incomplete stream decisions"
    for tid, replacement in plan.superseded_by.items():
        if tid not in dropped or replacement not in selected:
            return states, "Missing preferred equivalent"
        a, b = plan.track_identities[tid], plan.track_identities[replacement]
        if not regional_equivalents([a, b]):
            return states, "Unproven track equivalence"
    if any(v in {"eligible", "unresolved"} for v in states.values()):
        return states, "Unresolved source audio/subtitle decisions"
    return states, ""


def reconcile(selection, planned, results, verify, *, blocked=False, failed=False, cancelled=False, blockers=(), report="", policy_blockers=()):
    """verify(plan) must inspect the actual destination and return (ok, explanation)."""
    planned = list(planned)
    for plan in planned:
        selection.bind(plan)
    queue = Counter(p.observation_id for p in planned)
    counts, tracks, seasons, verified_seasons = Counter(), Counter(), Counter(), Counter()
    details = []
    limitations = False
    destinations = Counter(i.destination for i in selection.items.values() if i.destination)
    processed = 0
    policy_reviews = []
    reasons = list(blockers)
    assessed = 0
    for item in selection.items.values():
        p = item.plan
        result = results.get(str(p.source)) if p else None
        processed += int(bool(result and result[0]))
        states, problem = track_account(item)
        tracks.update(states.values())
        season = p.identity.season if item.resolved else item.structural_season
        if season is not None and not item.movie and not item.exclusion:
            seasons[season] += 1
        if item.exclusion and not p:
            state, reason = State.EXPLICITLY_EXCLUDED, item.exclusion
        elif result and not result[0]:
            state, reason = State.FAILED, result[1]
        elif not item.resolved:
            state = State.UNRESOLVED
            reason = item.issue or (p and "; ".join(p.reviews)) or "No resolved identity"
        elif destinations[item.destination] > 1:
            state, reason = State.BLOCKED, "Multiple selected files claim the same output"
        elif queue[item.key] > 1 or item.issue or p.status == "REVIEW" or problem or p.ambiguities:
            state = State.BLOCKED
            reason = item.issue or "; ".join(p.reviews + p.metadata_issues) or problem or "Conflicting plans"
        elif not result and not (item.compliant or p.status in {"DONE", "PROCESSED"}):
            state = State.BLOCKED if blocked else State.DEFERRED
            reason = "Batch withheld" if blocked else "No completed processing decision"
        else:
            ok, reason = verify(p) if verify else (False, "Output validation unavailable")
            state = (State.SUCCESS if result else State.ALREADY_COMPLIANT) if ok else State.FAILED
            if ok:
                limitations |= bool(p.incomplete)
                if not item.movie:
                    verified_seasons[p.identity.season] += 1
        counts[state] += 1
        code = f"S{season:02d}E{p.identity.episode:02d}" if item.resolved and not item.movie else ""
        details.append(f"[{state.value}] {code} · {item.key} · {item.source} · {reason}")
        if state in {State.FAILED, State.BLOCKED, State.UNRESOLVED, State.DEFERRED}:
            reasons.append(f"{code} {item.source.name} — {reason}")
        if p:
            issues = p.policy_issues or ([problem] if problem else [])
            if not issues and p.ambiguities:
                issues = [a["message"] for a in p.ambiguities]
            if p.track_identities or issues:
                assessed += 1
            if issues:
                message = f"{code} {item.source.name} — {'; '.join(issues)}"
                policy_reviews.append(message)
                details.append(f"  [TRACK REVIEW] {message}")
            details.extend(f"  {text}" for text in p.incomplete)
            for tid, disposition in sorted(states.items()):
                claim = p.track_identities[tid]
                target = next((role for role, track in p.roles.items() if track.id == tid), "")
                why = target or p.exclusion_reasons.get(tid, "")
                details.append(f"  Track {tid} {claim.track.type} {claim.language or 'und'} "
                               f"{claim.region} {claim.role} → {disposition} {why}")
    total = len(selection.items)
    verified = counts[State.SUCCESS] + counts[State.ALREADY_COMPLIANT]
    accounted = verified + counts[State.EXPLICITLY_EXCLUDED]
    resolved = sum(i.resolved for i in selection.items.values())
    if failed or counts[State.FAILED]:
        status = "failed"
    elif cancelled:
        status = "cancelled"
    elif blocked or not total or accounted != total:
        status = "partial" if verified or not blocked else "review_required"
    elif policy_reviews or policy_blockers:
        status = "review_required"
    else:
        status = "success_with_limitations" if limitations else "success"
    if policy_blockers:
        details.extend(policy_blockers)
    output_status = "PASS" if verified and accounted == total else "INCOMPLETE"
    if failed or counts[State.FAILED]:
        output_status = "FAILED"
    track_status = "REVIEW" if policy_reviews or policy_blockers else ("PASS" if assessed else "NOT ASSESSED")
    translated = {i.source: i.plan.coordinate for i in selection.items.values() if i.plan and i.plan.coordinate}
    issues = [f"{i.source.name} — {i.plan.numbering_issue}" for i in selection.items.values()
              if i.plan and i.plan.numbering_issue]
    decision = selection.inference.translation if selection.inference else None
    numbering = "not required"
    if decision:
        details[:0] = decision.diagnostics()
        if not decision.confirmed or translated != decision.coordinates:
            issues.append("The approved mapping does not cover this selection.")
    if issues:
        numbering = "unresolved"
        details.extend(issues)
        reasons.extend(issues)
        if status.startswith("success"):
            status = "review_required"
    elif translated:
        numbering = f"PASS · {len(translated)} translated to {next(iter(translated.values())).order}"
    unresolved = total - resolved - counts[State.EXPLICITLY_EXCLUDED]
    identity_status = "REVIEW REQUIRED" if unresolved or issues else "PASS"
    dimensions = (
        f"Selection coverage: {'PASS' if total and accounted == total else 'PARTIAL'}",
        f"Episode identity: {identity_status} · {resolved} confirmed · {unresolved} unresolved",
        f"Numbering translation: {numbering}",
        f"Track policy: {track_status} · {assessed-len(policy_reviews)} compliant · {len(policy_reviews)} need review",
        f"Output validation: {output_status} · verified: {verified}/{total}",
    )
    outcome = RunOutcome(status, dimensions, tuple(reasons + policy_reviews + list(policy_blockers)), str(report))
    selection.outcome = outcome
    lines = ["FINAL INTEGRITY", selection.coverage(),
             f"Planned: {len(planned)} · processed: {processed}", *dimensions,
             f"Blocked: {counts[State.BLOCKED]} · deferred: {counts[State.DEFERRED]} · failed: {counts[State.FAILED]}",
             f"Track decisions: {tracks['retain']} retained · {tracks['superseded']} superseded · "
             f"{tracks['explicitly excluded'] + tracks['policy excluded']} intentionally excluded · "
             f"{tracks['eligible'] + tracks['unresolved']} unresolved",
             f"Selection verdict: {outcome.verdict}"]
    if outcome.reasons:
        lines.append("Reason: " + outcome.reasons[0])
    if counts[State.UNRESOLVED]:
        lines.append(f"{counts[State.UNRESOLVED]} selected file(s) have no resolved identity.")
    details[:0] = [f"Season {s:02d}: {verified_seasons[s]}/{n} verified from selection"
                   for s, n in sorted(seasons.items())]
    return Summary(outcome, counts, tracks, verified, len(planned), processed, lines, details)
