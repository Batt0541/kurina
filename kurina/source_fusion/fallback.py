"""Read-only missing-family evidence for the sampled transformation claim."""
from __future__ import annotations

from dataclasses import dataclass

from . import controlled_render as cr, font_authority as fonts
from .font_assets import Asset
from .font_selection import Selection


@dataclass(frozen=True)
class Repeat:
    """Trusted collector's distinct invocation references and second F3 observation."""
    first_id: str
    second_id: str
    observation: cr.ControlledRender


@dataclass(frozen=True)
class Finding:
    original: Selection
    candidate: Selection
    deterministic: bool
    equivalent: bool
    reason: str


def _key(selection):
    return selection.family, selection.weight, selection.slant


def _absence(request, matches, assets, context):
    family, weight, slant = request
    if not family.strip() or slant not in (0, 100):
        return False
    states = [m.state for r, m in matches if r.effective == family and r.weight == weight
              and r.italic is (slant == 100)]
    if not states or any(state is not fonts.State.MISSING for state in states):
        return False
    # Weight mismatch, synthesis and a missing family are different observations.
    for asset in assets:
        if not asset.faces:
            return False
        for face in asset.faces:
            names = face.families + face.full_names + face.postscript
            if not names or family.casefold() in {n.strip().casefold() for n in names}:
                return False
    return family in context.required and family in context.unavailable


def _pinned_face(selection, assets):
    copies = [a for a in assets if a.digest == selection.digest]
    face = selection.face
    return bool(copies and face and face.families and face.postscript and not face.axes
                and face.glyph_count and face.unicode_ranges and selection.reported_name in face.postscript
                and all(a.length == copies[0].length > 0 and a.faces == copies[0].faces
                        and 0 <= selection.index < len(a.faces) and a.faces[selection.index] == face
                        for a in copies))


def assess(result: cr.ControlledRender, repeat: Repeat | None, assets: tuple[Asset, ...],
           matches: tuple[tuple[fonts.Request, fonts.Match], ...]) -> tuple[Finding, ...]:
    """Only for a receipt-bound pair after the gate verifies F3 and the asset pins."""
    pairs = [(left, right) for a, b in zip(result.original, result.candidate, strict=True)
             for left, right in zip(a.choices, b.choices, strict=True)]
    substitutions = dict.fromkeys((a.selected, b.selected) for a, b in pairs if a.fallback)
    if not substitutions:
        return ()
    stable = bool(isinstance(repeat, Repeat) and repeat.first_id.strip() and repeat.second_id.strip()
                  and repeat.first_id.strip() != repeat.second_id.strip()
                  and repeat.observation == result)
    context = result.comparison.fonts
    observed = {f"{s.family} -> {s.reported_name} [{s.index}]" for s in (a.selected for a, _ in pairs)}
    findings = []
    for left, right in substitutions:
        key = _key(left)
        if not result.associated or result.verdict is not cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK:
            reason = "Unverified track or controlled substitution"
        elif not stable:
            reason = "Missing or inconsistent independent isolated repeat"
        elif any(b.diagnostics for b in result.original):
            reason = "Glyph or renderer diagnostics prevent substitution proof"
        elif (context.same_selection is not True or context.fallback is not True
              or observed != set(context.selections)):
            reason = "Incomplete controlled selection evidence"
        elif not _absence(key, matches, assets, context):
            reason = "Missing authored family not established for this exact request"
        elif not _pinned_face(left, assets):
            reason = "Incomplete or inconsistent fallback face evidence"
        elif any(a.selected != left or not a.fallback for a, _ in pairs if _key(a.selected) == key):
            reason = "Multiple selections for the same request"
        else:
            findings.append(Finding(left, right, True, True,
                                    "Absent family, identical isolated substitution in both runs"))
            continue
        findings.append(Finding(left, right, stable, False, reason))
    return tuple(findings)
