"""Experimental transformation evidence scoped to one supplied container pack."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path
import re
import subprocess

from . import render_validation as rgb
from .ass_document import parse_document
from .canonical_models import CanonicalPlan
from .canonical_transform import CandidateTransform
from .font_assets import inventory
from .font_authority import Kind, Provenance, requests
from .font_selection import Selection, _private_fonts, _selection


class Verdict(str, Enum):
    CONTROLLED_EQUIVALENT = "CONTROLLED_EQUIVALENT"
    CONTROLLED_EQUIVALENT_WITH_FALLBACK = "CONTROLLED_EQUIVALENT_WITH_FALLBACK"
    PROVENANCE_UNVERIFIED = "PROVENANCE_UNVERIFIED"
    CONTROLLED_MISMATCH = "CONTROLLED_MISMATCH"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class Choice:
    selected: Selection
    fallback: bool


@dataclass(frozen=True)
class Batch:
    timestamps: tuple[int, ...]
    choices: tuple[Choice, ...]
    diagnostics: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class ControlledRender:
    source_digest: str
    candidate_digest: str
    provenance: tuple[Provenance, ...]
    associated: bool
    isolated: bool
    requested: tuple[tuple[str, int | None, bool | None], ...]
    original: tuple[Batch, ...]
    candidate: tuple[Batch, ...]
    comparison: rgb.RenderValidation | None
    verdict: Verdict
    reason: str

    @property
    def equal_traces(self):
        return bool(self.original) and self.original == self.candidate


def _trace(points, details, log, files):
    if "fontconfig" not in details:
        raise ValueError("Unverified font provider")
    choices, diagnostics = [], []
    for line in log.splitlines():
        if "fontselect: " in line:
            raw = line.split("fontselect: ", 1)[1]
            if re.fullmatch(r"failed to find any fallback with glyph 0x[0-9a-fA-F]+ for font: \(.*\)", raw):
                diagnostics.append((len(choices), raw))
                continue
            selection = _selection(raw, files)
            if not selection or not selection.face:
                raise ValueError("Unverified selected font path, digest or face index")
            face = selection.face
            if face.postscript and selection.reported_name not in face.postscript:
                raise ValueError("Selected PostScript name differs from face metadata")
            aliases = face.families + face.full_names + face.postscript
            fallback = (raw.startswith("Using default font") or
                        selection.family.casefold() not in {n.casefold() for n in aliases})
            choices.append(Choice(selection, fallback))
        else:
            issue = re.search(r"(Glyph .*not found|failed to find|fallback).*", line, re.I)
            if issue:
                diagnostics.append((len(choices), issue[0]))
    return Batch(tuple(p.ms for p in points), tuple(choices), tuple(diagnostics))


def _decide(comparison, original, candidate, aliases, associated):
    if comparison.state == rgb.State.BLOCKED:
        return Verdict.BLOCKED, " ".join(comparison.reasons)
    if comparison.mismatches or original != candidate:
        return Verdict.CONTROLLED_MISMATCH, "Pixels or ordered selection traces differ"
    timestamps = tuple(ms for batch in original for ms in batch.timestamps)
    if (timestamps != tuple(s.point.ms for s in comparison.samples)
            or timestamps != tuple(p.ms for p in comparison.points)):
        return Verdict.BLOCKED, "Incomplete trace or frame coverage"
    visible = {s.point.ms for s in comparison.samples if s.visible}
    if not visible or any(not b.choices and visible.intersection(b.timestamps) for b in original):
        return Verdict.BLOCKED, "No verified selection or visible source"
    if {a.alias for a in aliases} != set(comparison.covered_aliases):
        return Verdict.BLOCKED, "Incomplete alias sampling"
    if not associated:
        return Verdict.PROVENANCE_UNVERIFIED, "No verified container track for this document"
    if any("failed to find" in msg for b in original for _, msg in b.diagnostics):
        return Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK, "Exact samples with unresolved missing glyphs"
    if any(b.diagnostics or any(c.fallback for c in b.choices) for b in original):
        return Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK, "Controlled substitution or glyph fallback"
    return Verdict.CONTROLLED_EQUIVALENT, "Exact sampled transformation under this pack"


def compare(source: bytes, candidate: bytes, plan: CanonicalPlan, root: Path,
            provenance: tuple[Provenance, ...], *, focus=(), budget=96) -> ControlledRender:
    """Compare trusted standalone documents against a complete, caller-verified manifest."""
    digests = sha256(source).hexdigest(), sha256(candidate).hexdigest()
    traces = []
    associated = isolated = False
    variants = ()
    comparison = None
    try:
        if not provenance or len({p.container for p in provenance}) != 1:
            raise ValueError("Require one episode container")
        assets = inventory(root)
        if (not assets or any(a.issues for a in assets)
                or len(provenance) != len(assets)
                or {p.path: p.recovered_digest for p in provenance} != {a.path: a.digest for a in assets}
                or len({p.attachment_id for p in provenance}) != len(assets)
                or len({p.uid for p in provenance}) != len(assets)
                or not all(p.kind == Kind.ORIGINAL and p.verified and p.uid and p.attachment_id
                           and (not p.historical_checksum or p.historical_checksum.lower() == p.recovered_digest)
                           and re.fullmatch("[a-f0-9]{64}", p.container) for p in provenance)):
            raise ValueError("Missing, changed or unverified attachment evidence")
        associated = (len({p.track for p in provenance}) == 1
                      and all(p.track and digests[0] in p.documents for p in provenance))
        for data in (source, candidate):
            if re.search(rb"^\s*\[fonts\]", data, re.I | re.M):
                raise ValueError("Embedded fonts are outside the verified pack")
        variants = tuple(dict.fromkeys((r.authored, r.weight, r.italic)
                                       for r in requests(parse_document(source))))
        with _private_fonts(root, assets) as (env, files, checked):
            if not checked:
                raise ValueError("Private font inventory could not be isolated")

            def observe(points, details, log):
                traces.append(_trace(points, details, log, files))

            comparison = rgb._compare(source, candidate, plan, focus, budget, env, observe)
        isolated = comparison.state != rgb.State.BLOCKED and bool(traces)
        verdict, reason = _decide(comparison, traces[::2], traces[1::2], plan.aliases, associated)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        verdict, reason = Verdict.BLOCKED, str(exc)
    return ControlledRender(*digests, provenance, associated, isolated, variants,
                            tuple(traces[::2]), tuple(traces[1::2]), comparison, verdict, reason)


def validate(source: bytes, result: CandidateTransform, plan: CanonicalPlan, root: Path,
             provenance: tuple[Provenance, ...], **options) -> ControlledRender:
    if result.source_digest != plan.digest or sha256(result.candidate).hexdigest() != result.candidate_digest:
        raise ValueError("Candidate provenance mismatch")
    return compare(source, result.candidate, plan, root, provenance, **options)
