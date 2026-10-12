# Kurina v0.8.0 — Evidence, Confidence & Resolution Audit

## Executive conclusion

The v0.7 foundation significantly improved safety boundaries, identity/presentation separation, persistent decisions and batch integrity, but Kurina still reasoned inconsistently across subsystems. Some areas used evidence and provenance; others used parser-or-fail rules, unique-score shortcuts or string-based REVIEW states.

The new product principle is:

> **Begin with the most reasonable baseline for a recognised media convention, actively search for contradictory evidence, and only interrupt the user when the remaining uncertainty can materially change the result.**

This is not permission to guess. It is a deterministic inference contract with explicit provenance, red flags and consequence-aware action thresholds.

## The failure that exposed the gap

A resolved Dragon Ball GT folder contained `01.mkv` through `64.mkv`. Kurina knew the series, yet produced zero episode identities because the legacy parser required the series token, `Episode`, `Ep`, or SxxEyy syntax in each filename.

Semantically these two layouts carry the same information:

```text
Dragon Ball GT 01.mkv
```

and:

```text
Dragon Ball GT/
  01.mkv
```

The second merely distributes identity across filename and path. Rejecting it was excessive caution rather than genuine safety.

## Universal inference contract

```text
OBSERVATIONS
    ↓
BASELINE HYPOTHESES
    ↓
SUPPORTING EVIDENCE + CONTRADICTIONS / RED FLAGS
    ↓
CLAIM-SCOPED RESOLUTION
    ↓
AUTO / ASK / BLOCK
```

### Observation
A fact gathered without making the decision: filename grammar, folder label, provider mapping, track metadata, embedded title, persistent user policy, filesystem location, etc.

### Hypothesis
One possible interpretation of a specific concern, such as `01.mkv = absolute episode 1`.

### Evidence
Supports or contradicts a hypothesis and records source/scope. A pile of weak hints must not manufacture certainty equivalent to one strong identity fact.

### Risk flag
A user-facing concern with severity and a remedy. A blocker must say how the user can remove or review it.

### Resolution
The result for one concern only: proposed hypothesis, confidence band, action, evidence, alternatives and flags.

## Why confidence is claim-scoped

A media item can simultaneously have:

```text
Series identity       CERTAIN
Episode identity      HIGH
English audio choice  ASK
French subtitles      HIGH
Output safety         CERTAIN
```

An editorial audio choice must not reduce confidence in episode identity. Likewise, strong episode identity cannot justify an unresolved destructive filesystem operation. Different claims have different consequences and therefore different action thresholds.

## Baseline conventions

Kurina should encode common, reversible media conventions as baselines rather than treating every omitted token as an error.

Examples:

- resolved series folder + `01.mkv` → absolute episode 1;
- structural `Season 03` + `01.mkv` → S03E01;
- explicit S03E01 → direct episode identity;
- sparse and dense subtitle candidates → signs/full hypothesis, subject to evidence;
- global English/Romaji preference → presentation baseline, subject to per-series override;
- selected batch of N accepted identities → N expected terminal outcomes.

The baseline is always tested for contradictions.

## Red flags versus absence of evidence

Kurina should distinguish:

- **missing redundant evidence** — often fine;
- **positive contradictory evidence** — materially important.

For example, a container title that contains only an episode title does not conflict with `Dragon Ball GT`. A container title that explicitly says `Dragon Ball Z` does.

Other useful red flags include duplicate numeric claims, provider-range overflow, unexpected series identity, strict source-policy violation, unsafe destination and expected-vs-actual output mismatch.

## UX contract for every blocker

A dead-end should answer four questions:

1. **What I think** — Kurina's baseline interpretation.
2. **Why I think it** — strongest supporting evidence.
3. **What worries me** — the contradiction/risk that prevents automatic action.
4. **What you can do** — an actionable remedy or review choice.

Systemic batch issues should be explained once with scope, not repeated identically for every file.

## Entire-app assessment

| Subsystem | Current state at v0.8.0 | Direction |
|---|---|---|
| Series identity | Strong path-bound evidence/provenance from v0.7 | Keep; eventually express through shared inference primitives |
| Episode identity | **Migrated first vertical slice** | Numeric baseline + provider validation + structured red flags |
| Track role classification | Rich heuristics, but still score/string based | Migrate to explicit role hypotheses and evidence |
| Editorial track selection | Persistent policy improved, but unique-best scoring still exists | Separate media fact, user policy, heuristic and confidence margin |
| Presentation | Good provenance model | Converge on shared Resolution without losing explicit English/Romaji policy |
| Assessment | Strong coverage, many string issues | Replace free-form REVIEW reasons with typed issues/causes/remedies |
| Batch integrity | Strong v0.7.2 invariant | Keep as execution-success contract |
| Recovery | Strong specialised evidence model | Later adapt to common Evidence/Resolution primitives |
| Persistence | Safer state ownership than v0.6 | Add typed provenance/scope to generic decisions over time |
| Reporting | Detailed but sometimes repetitive | Root-cause-first summaries with affected scope |
| Workflow completion | Improved but still legacy-return driven in places | Explicit SUCCESS / NEEDS_REVIEW / BLOCKED / FAILED outcomes |

## Structural audit

v0.8.0 remains a strangler refactor. Current Python code is approximately:

```text
Python product code:       13,583 lines
engine/runtime.py:         10,872 lines
runtime share:               80.0%
```

The compatibility runtime still contains substantial Terminal interaction and effects (approximately 570 `print(`, 57 `input(`, 19 `subprocess.run(` and 100 broad `except Exception` occurrences). Those counts are not defects by themselves, but they show that decision policy and effects are still too coupled for the long-term architecture.

The correct migration strategy remains extraction, not a rewrite. Real-media behaviour accumulated over many validated builds is more valuable than aesthetic purity.

## v0.8.0 implementation boundary

New domain/application modules:

```text
kurina/domain/inference.py
kurina/application/episode_identity.py
```

The compatibility runtime delegates episode-numbering inference into this layer and stores structured resolution/risk objects on `EpisodePlan` alongside legacy review strings. This allows gradual migration without destabilising established workflows.

## Next extraction priorities

### 1. Track evidence and selection
Replace `highest score wins` shortcuts with separate role hypotheses, source-family facts, explicit user policy, evidence margin and contradictions. A unique top score must not by itself mean high confidence.

### 2. Assessment issue model
A typed issue should contain concern, severity, cause, scope, evidence and remedy. `REVIEW` should stop being a catch-all for unrelated problems.

### 3. Workflow outcome model
Use explicit outcome states across Remux and Assessment Fix rather than inferring success from function return. Batch integrity already provides the execution invariant; the session model should expose it directly.

### 4. Decision persistence provenance
Persist whether a decision was explicitly chosen by the user, inferred, imported from a profile or used as a heuristic; include scope and confirmation time. This prevents stale heuristic knowledge from masquerading as a personal preference.

### 5. Recovery convergence
Recovery already has one of Kurina's strongest evidence models. Migrate it onto the shared primitives once episode/track/assessment vocabulary is stable.

## Safety consequence policy

The threshold for automatic action should depend on consequence:

- read-only assessment: may expose medium-confidence hypotheses clearly;
- additive output inside Kurina-managed local workspace: high supported confidence may auto, followed by verification;
- unresolved editorial preference: ask;
- strong identity contradiction: block;
- mutation outside managed local workspace / network source: block by invariant.

This permits Kurina to be less timid without weakening the safety model.

## Testing direction

Historical regression examples remain valuable, but v0.8 adds property/invariant thinking. Examples of target invariants:

- a recognised series with consistent numeric-only filenames produces either a numbering hypothesis or a specific contradiction — never a generic dead end;
- sibling media never becomes positive series evidence;
- every blocker exposes a remedy;
- unique top score alone is insufficient evidence for automatic editorial selection;
- every accepted batch identity reaches a terminal state;
- success requires expected identities to match verified output.

## Definition of success for the v0.8 line

Kurina should increasingly feel like a system that can say:

> “Here is what I believe, here is why, here is the evidence against it, and here is the exact decision I need from you — if any.”

rather than:

> “I could not prove one parser pattern, therefore I stopped.”
