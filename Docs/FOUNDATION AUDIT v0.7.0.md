# Kurina v0.7.0 — Foundation Audit

## Why v0.7 exists

The v0.6 line proved a large amount of real product behaviour against real media: series identity, TheTVDB ordering, language-aware presentation, SMB-safe naming, ambiguity inspection, orphan recovery, durable provenance, additive output safety and closed-loop remux verification. The behaviour is valuable; the implementation had started to accumulate too much of that policy inside `kurina/engine/runtime.py`.

The goal of v0.7.0 is therefore **not a feature rewrite**. It is the first foundation release in a strangler refactor: keep validated media behaviour intact, extract high-risk concepts behind explicit contracts, and make incorrect states harder to represent.

## Audit findings

### 1. Compatibility runtime had become the product architecture

At the start of the audit the Python codebase was about 10.7k lines and `kurina/engine/runtime.py` accounted for roughly 90% of it. The file mixed series identity, provider metadata, presentation language, naming, track policy, assessment, remux execution, verification, persistence, Terminal prompts and reporting.

The problem is not merely file size. The same module owned both **decisions** and **effects**, so a presentation fix could accidentally affect identity, and a resolver could consume evidence whose origin/scope was not explicit.

### 2. Identity and presentation were represented mostly as strings/dicts

Attack on Titan exposed this repeatedly. These are distinct facts:

- provider identity: TheTVDB series `267440`
- provider/native name: `進撃の巨人`
- trusted local alias: `Shingeki no Kyojin`
- English presentation: `Attack on Titan`
- user presentation preference: English-first or Romaji-first

When those concepts travel as loose dictionary keys and strings, a title can accidentally cross a boundary. v0.7 makes identity, evidence and presentation explicit domain concepts and validates generated profiles before workflows act.

### 3. Evidence lacked first-class provenance

A title string alone is insufficient. Kurina must know whether it came from a filename consensus, a selected-path component, a provider alias or a user decision, and how far from the selected media it originated.

This is the systemic lesson behind the v0.6.2.5 Bleach/Attack-on-Titan sibling-contamination bug. v0.7 evidence carries kind, source, path and ancestor distance. Path discovery walks only the selected path upward; sibling descendants cannot enter the evidence set.

### 4. State ownership was blurred

Settings, generated profiles, provider cache, SQLite state, manifests and reports all existed for valid reasons, but responsibilities were not crisp enough. v0.7 starts enforcing this ownership model:

- **Database** — Kurina's durable knowledge and user decisions.
- **Provider cache** — what an external metadata service said.
- **Profile / preferences** — user policy and series-specific policy.
- **Manifest / processing state** — provenance of media operations.
- **Report** — human-readable explanation; never authoritative state.
- **Filesystem** — what physically exists now.

Database schema v3 stores provider identity and library presentation separately.

Persistent settings now use atomic replacement. If an existing settings file is malformed/unreadable, Kurina fails closed rather than silently falling back to a default output root.

### 5. Two Terminal entry paths had diverged

The package had a canonical `kurina/ui/cli.py`, but the compatibility runtime also retained its own top-level interactive menu. v0.7 makes `ui/cli.py` the one canonical product interface. `runtime.interactive_main()` delegates to it for compatibility.

The UI now depends on `EngineAdapter`, not directly on `engine.runtime`.

### 6. Safety existed as many correct local checks rather than one explicit contract

Kurina already had strong safety behaviour, but it was distributed. v0.7 introduces a small domain safety boundary for managed mutations and adds a workflow guard before the protected processing core.

Automatic media mutation must be confined to Kurina-managed local output, cannot target a network destination, and cannot resolve source and destination to the same file.

## v0.7.0 architecture changes

### Domain layer

New explicit pure concepts live under `kurina/domain/`:

- `identity.py` — provider identity and provenance-rich series evidence
- `presentation.py` — English/Romaji presentation selection with language provenance
- `media.py` — track, episode identity, episode plan, expected-episode and title database models
- `text.py` — matching normalization, canonical series presentation and portable filename rules
- `safety.py` — mutation invariants
- existing recovery models remain part of the public domain API

These modules do not import the compatibility engine, Terminal UI or external binaries.

### Application layer

`kurina/application/` owns deterministic orchestration/policy that can run without Terminal or MKVToolNix:

- `series.py` — path-bounded identity evidence and structural-folder rules
- `contracts.py` — profile identity/presentation invariant validation

This layer also has no dependency on `engine.runtime`.

### Storage layer

`kurina/storage/settings.py` now owns user settings paths/defaults/load/save. Runtime wrappers remain for compatibility.

SQLite schema v3 adds additive series columns:

- `provider_name`
- `original_language`
- `presentation_source`
- `presentation_preference`

Existing v2 databases migrate with `ALTER TABLE`; episode-order state and existing rows are preserved.

### Compatibility engine boundary

`kurina/engine/runtime.py` remains intentionally large in v0.7.0. It is now treated as a **compatibility engine**, not the architectural destination.

The validated MKVToolNix processing functions are deliberately frozen. `build_mkvmerge_command()`, `validate_output()` and `process_plan()` remain hash-identical to the protected baseline.

New code should reach the engine through `EngineAdapter`; future extractions can replace one subsystem at a time with differential/regression tests.

## Identity / presentation contract

For Japanese series, v0.7 represents the choice explicitly instead of relying on provider fallback accidents:

- `english_then_romaji`
- `romaji_then_english`

Provider identity does not change when the preference changes. Example:

```
Provider identity:  TheTVDB 267440 / 進撃の巨人
English title:      Attack on Titan
Trusted Romaji:     Shingeki no Kyojin
Preference:         romaji_then_english
Library name:       Shingeki no Kyojin
```

The default remains English-first for existing-library stability. The user can switch the global preference under Settings → File Naming without changing TheTVDB identity.

Arbitrary Latin localisations do not qualify as Romaji. Latin script is only a script predicate; language provenance is required.

## Evidence contract

Series resolution follows a scoped evidence pipeline:

```
explicit filename identity
    ↓
filename consensus
    ↓
selected subtree evidence
    ↓
selected path components (nearest first)
    ↓
exact known/provider alias
    ↓
user decision when unresolved
```

A parent directory contributes **its label only**. Its descendants are never recursively searched to identify the selected series.

Collection containers such as `Manga`, `Anime`, `Library`, `Media`, `Downloads` and similar roots terminate path ascent. Season-like folders are structural and skipped.

## Safety invariants

v0.7 formalises the following rules as architectural constraints:

1. Source media is immutable in normal operation.
2. Mounted/network library media is read-only by default.
3. Automatic mutations are confined to Kurina-managed local output.
4. A workflow may not mutate media without resolved identity/policy state.
5. Ambiguous evidence remains ambiguous; Kurina does not invent certainty.
6. Provider identity is stable even when presentation or episode order changes.
7. Canonical filenames satisfy the portable SMB/Windows/macOS naming boundary.
8. Every processed output retains durable provenance independently of disposable output folders.
9. `REMUX SUCCESSFUL` requires fresh post-remux verification; mkvmerge success alone is insufficient.
10. Provider/cache failure may reduce automation, but must not weaken identity or mutation safety.

## Deliberately not rewritten in v0.7.0

A full rewrite would discard a large amount of behaviour validated against real Naruto, Dragon Ball, One Piece, Bleach, Sugar and Attack on Titan media. The following remain inside the compatibility engine for incremental extraction:

- TVDB HTTP/cache transport details
- track classification and ambiguity scoring
- assessment report generation
- remux execution / media validation
- closed-loop verification orchestration
- most recovery orchestration

These are migration targets, not architectural endorsements of the current file size.

## Next extraction order

The safest next passes are:

1. metadata-provider adapter + provider DTOs
2. track-evidence/classification policy
3. assessment result model + report renderer separation
4. execution/verification application service
5. recovery application service

Each extraction should preserve old behaviour by differential or fixture regression before deleting the compatibility path.

## Acceptance bar for v0.7.0

v0.7.0 is accepted only if:

- all historical regressions remain green;
- the protected processing core is hash-identical;
- v2 → v3 database migration is additive;
- domain/application layers have no dependency on `engine.runtime`;
- canonical UI has no direct dependency on `engine.runtime`;
- path evidence cannot consume sibling media;
- provider identity survives English/Romaji preference changes;
- invalid identity/presentation profiles fail before remux planning;
- managed-output mutation guards fail closed;
- all profiles parse and the launcher/package compile successfully.
