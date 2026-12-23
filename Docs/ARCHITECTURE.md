# Kurina v0.8.x — Evidence, Confidence & Resolution Architecture

v0.8 extends the v0.7 strangler architecture with a shared deterministic reasoning vocabulary. The central product rule is **baseline first, contradictions second**: common media conventions produce explicit hypotheses, evidence and risk flags rather than immediately collapsing into a generic REVIEW state.

```text
                   OBSERVATIONS
                        ↓
                   HYPOTHESES
                        ↓
              EVIDENCE + RED FLAGS
                        ↓
                   RESOLUTION
                 ↙      ↓      ↘
              AUTO     ASK     BLOCK
                        ↓
                 PLAN / EXECUTE
                        ↓
                     VERIFY
```

## Shared inference primitives

`kurina/domain/inference.py` owns pure concepts:

- `Evidence` — supporting or contradicting evidence with provenance and scope;
- `Hypothesis` — one interpretation of one concern;
- `RiskFlag` — informational/warning/blocker flag with an actionable remedy;
- `Resolution` — chosen hypothesis, claim-scoped confidence, action, alternatives and flags;
- `Confidence` — CERTAIN/HIGH/MEDIUM/LOW/UNKNOWN;
- `ResolutionAction` — AUTO/ASK/BLOCK.

A unique highest score is not automatically confidence. Strong contradictions and blocker flags outrank score. Confidence belongs to one concern only: unresolved audio preference must not reduce confidence in an otherwise established episode identity.

## First vertical slice: episode identity

`kurina/application/episode_identity.py` owns the numeric-batch interpretation contract:

```text
Resolved series + 01.mkv, no structural Season folder
→ baseline = absolute episode 1

Resolved series + Season 03/01.mkv
→ baseline = S03E01
```

The application layer validates the baseline against provider episode maps, supports partial/non-contiguous batches, blocks duplicate identities, and exposes provider-range contradictions as structured red flags. Embedded media can raise a blocker only when it positively names another known series; absence of a redundant show token is not a contradiction.

The compatibility runtime consumes this result and still owns effects while the strangler refactor proceeds. Explicit legacy identity grammar remains valid and takes precedence when present.

## Second vertical slice: media identity / workflow routing

`kurina/application/media_identity.py` owns the v0.8.1 Series-vs-Movie baseline. The old top-level `folder_looks_episodic()` gate no longer decides which workflow is allowed to inspect a selection. Media Kind is inferred from local observations such as explicit episode grammar, structural Season folders, repeated numeric/numbered release patterns, known-profile identity and single-feature structure.

A numeric TheTVDB ID is treated as `(provider, entity type, id)`, not an untyped integer. Manual IDs are checked against Series and Movie namespaces; namespace collisions require an explicit user choice. A Series identity discovered from an accidentally-entered Movie path reroutes the selected root rather than reinterpreting the number.

This enforces the architectural invariant: **classification emerges from evidence; classification does not constrain the evidence Kurina is allowed to inspect.**

## Consequence-aware safety

The intended action threshold depends on consequence:

- read-only analysis may present weaker hypotheses clearly;
- additive local Kurina output can auto on strong supported evidence because source remains immutable and output is verified;
- unresolved editorial preference asks the user;
- strong identity contradiction blocks;
- mutation outside managed local output or on network media remains blocked by invariant.

## UX contract

A blocker must communicate:

1. what Kurina believes;
2. why it believes it;
3. what contradicts or worries it;
4. what the user can do to unblock it.

Repeated file-level symptoms that share one root cause are grouped at batch level.

## Migration boundary

v0.8.0 migrated episode identity first; v0.8.1 adds Media Kind / provider-entity routing. Track classification/selection, assessment and Recovery still contain specialised reasoning paths. They are migration targets, not silently rewritten behaviour. The protected media execution core remains frozen while intelligence is extracted around it.

See `INFERENCE AUDIT v0.8.0.md` for the whole-product review and `MEDIA IDENTITY RESOLUTION v0.8.1.md` for the second vertical slice.

---

# Kurina v0.7.x — Foundation Architecture

v0.7.0 begins a strangler refactor around the validated v0.6 compatibility engine. The architectural rule is **dependencies point inward**: pure domain concepts do not know about Terminal, TheTVDB HTTP, MKVToolNix, Finder tags or SQLite; application policy consumes domain concepts; adapters/storage/UI provide effects around those policies.

```text
                         DOMAIN
       identity · presentation · media · safety · text
                            ↑
                            │
                       APPLICATION
            series evidence · profile contracts
                            ↑
             ┌──────────────┼──────────────┐
             │              │              │
          ADAPTERS        STORAGE          UI
             │              │              │
             └──── compatibility engine ───┘
                       (strangler boundary)
```

The compatibility engine remains because its media behaviour is extensively regression-tested. New policy is extracted from it rather than rewritten wholesale. `EngineAdapter` is the explicit boundary for the remaining legacy runtime.

## Foundation contracts

**Identity is not presentation.** Stable provider identity (for example TVDB 267440) remains unchanged when the user selects `Attack on Titan` versus `Shingeki no Kyojin`. Generated profiles persist explicit `series_identity` and `series_presentation` objects, and SQLite schema v3 stores provider identity fields separately from display/presentation fields.

**Evidence has provenance and scope.** `SeriesIdentityHint` records evidence kind, source/path and ancestor distance. Path evidence is collected from the selected path only; sibling media cannot become evidence.

**Presentation is policy.** Japanese series use an explicit English-first or Romaji-first preference. Romaji requires trusted Japanese provenance; arbitrary Latin localisations are not accepted.

**Mutation is gated.** Automatic mutations must remain inside local Kurina-managed output. Network destinations, path escapes and source=destination mutations fail closed before the protected processing core executes.

**One UI owns interaction.** `kurina/ui/cli.py` is the canonical Terminal interface; compatibility `runtime.interactive_main()` delegates to it. Domain/application code contains no `input()` or `print()` calls.

**Validated media processing is frozen while extracted.** The protected `build_mkvmerge_command()`, `validate_output()` and `process_plan()` functions remain hash-identical.

See `FOUNDATION AUDIT v0.7.0.md` for the audit findings, invariants, state ownership and migration plan.

---

# Historical architecture evolution (v0.6.x and earlier)

## Latin presentation boundary (v0.6.2.7)

Series / episode identity and library presentation are separate contracts. A TheTVDB canonical identity may legitimately be native-script (for example `進撃の巨人`) while the user's canonical library naming must remain English or Latin-script Japanese romaji. Kurina therefore resolves identity first, then derives presentation independently.

Series presentation priority is English provider translation → other Latin provider title/alias → Latin identity hint. Generated profiles retain stable TVDB series ID and provider identity, but `library_name` / `show_name` are presentation-only values. Episode orders are similarly keyed by stable TVDB episode IDs; if an English order endpoint falls back to original-script names, Kurina resolves the same episode ID through the translation endpoint and propagates the presentation title across all order mappings.

This boundary is fail-closed: if neither English nor Latin/romaji presentation can be obtained, Kurina does not certify or write non-Latin filenames. Older generated profiles/caches are migrated lazily at use time.

## Series identity path boundary (v0.6.2.5)

Series resolution is scope-bound. Strong filename identity remains first. When filenames are generic, configured-profile detection may inspect only the selected subtree; it never recursively evaluates parent folders. Kurina then walks the directory *path* upward, nearest first, and treats each parent label as evidence without reading sibling descendants. Season labels are skipped and collection containers such as `Manga`, `Anime`, `Library` and `Collection` terminate the walk. Exact known-profile aliases or unique exact TheTVDB title/alias matches may resolve automatically; everything weaker stays reviewable.

This prevents sibling contamination such as `Manga/Bleach` influencing `Manga/Shingeki no Kyojin/Attack on Titan/Season 1`.

v0.6 extends the v0.5 lifecycle without creating a second media engine.

## Evidence-rich ambiguity boundary (v0.6.2.4)

A track-selection ambiguity is a user decision only after Kurina has exhausted deterministic scoring. The resolver must therefore expose enough evidence for a confident human decision rather than presenting track IDs or TrackName alone. Candidate presentation fuses cheap MKVToolNix evidence (exact TrackName, language, codec, channels, sample rate, bit depth, Track UID and flags) with optional ffprobe evidence (channel layout, bitrate and useful alternate/source/comment stream tags). ffprobe is enrichment, never a hard dependency.

The scoring and protected remux core are unchanged: richer evidence affects what the user can see, not which track Kurina silently prefers. If two candidates remain indistinguishable after deeper inspection, the ambiguity remains explicit and may be left unresolved.



## Portable naming + closed-loop success boundary (v0.6.2.3)

Library presentation is now explicitly a cross-filesystem contract. Canonical series, season and episode components are rendered through an SMB/Windows-portable naming boundary before media is written; the final filename stem is sanitised again after the user naming pattern is applied. This prevents Samba/Synology from exposing a valid long filename as an opaque hash2 alias because of reserved punctuation.

Episodic Remux uses a closed-loop success gate:

`Execute → validate media → assess managed output → deterministically repair local naming-only errors → reassess → final assessment/audit gate → success`

A successful mkvmerge process is therefore necessary but no longer sufficient for `REMUX SUCCESSFUL`. Unidentified managed media, PARTIAL artefacts, naming collisions, critical content issues, unresolved selection/normalisation or stale verification state fail closed. Known missing-preferred-content limitations accepted during preflight remain visible quality debt rather than being confused with processing failure. Automatic repair is limited to the local Kurina-managed workspace; NAS/SMB source/library media remains read-only.

Processing provenance is mirrored independently of the disposable output folder under Application Support. New validated outputs also carry a lightweight sampled content fingerprint in the manifest, allowing future recovery after moves/renames/source deletion.

## Samba hash2 recovery provenance (v0.6.2.3)

The 8.3-looking Synology aliases are deterministic representations, not random Kurina temp names. Recovery can forward-compute Samba hash2 from a historical intended filename and accept the match only when one episode identity is unique. Historical Processing Logs supplement old manifests for pre-persistent-state builds. Recover itself remains read-only.


## Read-only recovery boundary (v0.6.2.2)

Recovery is an identity-analysis path, not a mutation path:

`Detect orphan → recover provenance → compare media identity → resolve confidence → propose canonical name → report`

The workflow may read historical manifests, Matroska metadata, surviving source/reference media and the active TVDB cache. It never calls the rename/copy/remux/Finder-tag mutation paths. A normal `Kurina — Incomplete` Finder tag continues to represent missing preferred content and is only provenance support when the filename is also opaque/non-identifiable.

Recovery evidence is ordered by identity strength: exact historical path / exact video identity, unique manifest provenance, embedded metadata, then conservative library-gap support. Near-tied evidence is UNKNOWN. The active episode-order representation and v0.6.2.1 yearless episodic library-name boundary are reused when proposing the canonical filename.

## Understand before policy

`Discover → Identify media kind → Resolve metadata facts → Select policy → Assess → Plan → Execute → Verify → Remember`

Metadata facts and quality policy are intentionally separate:
- **Media kind:** Series or Movie.
- **Original language:** provider fact and required original-audio role.
- **Content policy:** Anime or General.
- **Release state:** provider scheduling evidence, never stable media identity.

### Policy rules

**Anime** preserves the established profile rules: original Japanese where metadata says Japanese, plus the configured preferred/optional dub and subtitle roles.

**General** requires the title's original-language audio. Other supported audio and subtitle roles are optional: Kurina retains/normalises them when present but does not reduce health merely because they are missing.

The rule is metadata-driven rather than `anime = Japanese` or `general = English`; a non-Japanese anime or non-English general title can therefore use the same architecture correctly.

## Provider-date reconciliation

Episode identity outranks scheduling metadata. If a local file confidently maps to an episode that exists in the TVDB episode set, Kurina may promote that episode into the assessed valid set even when the cached provider airdate says future/unreleased. The conflict is retained as informational evidence. An unseen future episode remains future and is not counted missing.

This prevents stale provider scheduling from making real, identified media disappear from completeness while avoiding invention of episodes that are not locally present.

## General media intake

Discovery recognises common source containers (`mkv`, `mp4`, `m4v`, `mov`, `webm`, `avi`, `mpg`, `mpeg`, `ts`, `m2ts`). MKVToolNix remains the inspection/remux adapter and managed output remains canonical MKV.

## Movie path

A selection without episodic evidence can enter Movie understanding. Kurina searches TheTVDB movies, resolves original language and genre/policy, applies the same track classifier and protected remux/verification core, then writes a movie-specific managed output path and assessment report. Movie assessment deliberately has no episode-completeness dimension.

## Report system

Assessment reports now share the Source Fusion visual grammar: compact verdict/status pills, policy/context cards, actionable issue hierarchy, neutral informational evidence, and progressive disclosure. Reports remain generated views; canonical state remains SQLite/provider cache/manifest as appropriate.

---

# Kurina v0.5 Architecture Foundation

v0.5 is an architectural refactor of the validated v0.4.4.1 behaviour.

## Canonical lifecycle

`Scan → Assess → Plan → Execute → Verify`

Different user intents enter/exit the same lifecycle rather than maintaining separate engines.

## Package boundaries

- `kurina/domain/` — stable concepts: episode identity, issues, actions, scopes, sessions.
- `kurina/services/` — application/session lifecycle orchestration.
- `kurina/adapters/` — boundaries to the validated media runtime and external infrastructure.
- `kurina/storage/` — SQLite persistence and migrations.
- `kurina/engine/` — isolated validated processing runtime during progressive extraction.
- `kurina/ui/` — replaceable Terminal client; product policy should not live here.
- `tests/` — architecture and regression gates.

## Stable episode identity

The provider series ID + TVDB episode ID is the stable identity when available. Absolute number and
SxxEyy are mappings/representations. A selected episode order therefore changes representation without
changing which episode an MKV represents.

## Persistence

`~/Library/Application Support/Kurina/Kurina.db` stores relational product state. Profiles remain
portable declarative rules; provider JSON remains metadata cache; reports remain generated views.

## Consistency intelligence

Track selection is layered. Per-file metadata remains the base truth, but audio ambiguity may be analysed
across the whole batch before exact candidate-signature prompts. Meaningful source families are derived
from semantic track names, their episode coverage is measured, and a user-selected complete source family
can be applied consistently across episode-level metadata variations. Partial sources remain explicit and
warning-gated. Weak/generic source identity falls back to conservative per-file ambiguity.

Regional language selection follows the same evidence principle: explicit IETF region tags outrank semantic
name inference; clear ES/PT regional names may refine otherwise base-only language tags.

## Safety

The processing core is isolated rather than rewritten. Source preservation, network read-only defaults,
preflight blockers, atomic output behaviour and post-output validation remain release invariants.


## Source lineage (v0.5.4)
Audio intelligence distinguishes a semantic Source Family from concrete Source Variants. A user preference is stored against the family (series + audio role), while individual episodes retain the concrete variant selected. This allows chronological masters such as 2009/2010 FUNi Remastered to form one coherent lineage without conflating Original and Remastered editions.

## Season presentation metadata (v0.5.4)
Stable episode identity and selected TVDB order still determine SxxEyy. Season names are presentation metadata layered on top of that order. When a meaningful name is cached, managed output uses `Season N - <TVDB season name>`; absence of a name never blocks processing.


## Additive managed-output invariant (v0.5.4.1)
A partial Remux batch is additive at season scope. The replacement unit is one canonical episode file, never a season directory. Once a managed season container exists, later batches reuse it. An existing canonical path may only be replaced when the episode identity is compatible; a different absolute identity is a blocker. Kurina also verifies that untargeted managed siblings remain present during processing.

## Presentation language provenance (v0.6.2.7)

Latin script is not equivalent to romaji. For Japanese series, presentation identity is accepted only when its provenance is known: explicit English, a trusted local identity hint used to resolve the series, or Japanese-tagged Latin/romaji metadata. Generated profiles persist this provenance so future runs can distinguish a trusted title from an arbitrary localisation.
## v0.7.2 batch integrity contract

`kurina/domain/batch.py` introduces an operation-level identity contract. A selected episodic preparation has a finite expected set of episode identities and each selected plan must reach an explicit terminal state. Workflow code may block an episode, but may not omit it from reporting or certify success by assessing only files that happened to be produced.

The compatibility runtime currently wires this contract into Remux and Assessment Fix. The long-term application layer should own this orchestration directly as more behaviour is extracted from `runtime.py`.


## v0.8.2 — Discovery & Matching boundary

`kurina/domain/discovery.py` now owns the immutable collection snapshot types:
`DiscoveryManifest`, `MediaObservation`, `NumericSpan` and
`BatchFilenameGrammar`.

`kurina/application/discovery.py` performs the cheap filesystem/name pass. It
contains no Terminal I/O, subprocess execution or media mutation. Its purpose is
to convert a selected folder tree into shared observations before any workflow
classification.

The compatibility runtime caches one manifest per selected root during the
session. Media Kind consumes it first. After profile-aware extras filtering,
Episode Identity either reuses the same manifest or derives a filtered manifest
from the already selected paths without another filesystem walk or deep media
inspection.

The important dependency is now:

```text
filesystem names / paths
        ↓
DiscoveryManifest
    ↙           ↘
Media Kind    Episode Identity
    ↓             ↓
provider matching / validation
        ↓
track inspection / planning
```

This removes a class of disagreement where separate subsystems used different
filename grammars for the same selected collection.

The batch grammar deliberately identifies the *changing dimension* across a
release. Invariant numbers remain ordinary metadata. Example:

```text
albator 84 E01 ... V2
albator 84 E02 ... V2
...

84  → invariant
V2  → invariant
E01 → E22 → changing ordinal
```

Changing years and common resolution values are excluded from inferred episode
slots. Provider mappings remain the authority that confirms whether an inferred
ordinal corresponds to a real episode in the selected series/order.

The protected remux execution core remains downstream and unchanged.

## v0.8.3 resolution flow

See the [baseline audit](IDENTITY_AUDIT_v0.8.3.md) for reproduction limits.
The final v0.8.3 release includes 3A–3H. Native acceptance passed. The managed-series assessment and the current batch ledger have distinct scopes. Clearer count labels are deferred to v0.8.4.

1. Discovery snapshots paths before profile filtering. Media observations
   remain available even when no grammar matches. Group by parent directory,
   numeric slot and invariant prefix. Each cohort contributes its own ordinal
   map. The singular grammar field is a legacy view.
2. Series hints carry provenance, coverage and optional year. Resolve them
   against path context, profiles and provider aliases. Search may supply
   additional episode evidence. Confirm scope against the selected order
   once the provider cache is available.
3. Episode inference consumes explicit pairs, structural seasons and
   provider-backed ordinals. Resolve duplicate claims on the mapped pair.
   Keep the existing Evidence, Confidence and Resolution objects through
   planning. The provider index joins orders by episode ID and records
   missing naming evidence separately from order conflicts. Runtime owns
   network access, cache writes, interaction and execution.

### Proposed downstream work, outside this milestone

- **3D**. Represent each observed track and independent language, region,
  semantic role and lineage claims. Preserve uncertainty with a reason.
- **3E**. Apply explicit editorial policy, then rank every eligible candidate.
  Keep unresolved tracks available for a decision.
- **3F**. Present all viable choices with evidence and consequences. Reuse an
  answer only within its authorised scope and matching track signature.
- **3G**. Keep raw episode and season titles. Derive a separate display title
  only where a redundant prefix is substantiated.
- **3H**. Carry selection identifiers through planning and Assessment Fix.
  Reconcile each file and track against verified results, explicit exclusions,
  outstanding review and failures. Preserve current remux safety boundaries.

## v0.8.3 semantic track selection, 3D–3F checkpointed

Each EpisodePlan indexes observed audio and subtitle streams by local ID.
TrackIdentity retains the original Track (codec, channels, title, raw tags
and flags), language and region claims with separate confidence, evidence,
role, conflict and source family. The application layer interprets metadata,
compares preferences and matches scopes. Runtime supplies subtitle density,
profile settings, database access and Terminal interaction.

Classification accounts for retained tracks, unresolved evidence, candidates
awaiting a choice and policy exclusions. An explicit choice updates the same
roles, exclusions and review reasons used by the remux planner. The
`track_dispositions` property derives the current state from those decisions.
Phase 3H reconciles these dispositions against the discovery inventory
and installed output. The remux command, validation and execution functions
remain unchanged.

A scope signature includes language, region, role, flags, codec, channels and
lineage. A unique audio family may bridge contributor or master-year variants.
Colliding families require variant comparison. Identical unresolved candidates
cannot be individually propagated by index. Cohort matching additionally
requires a common directory, season and release shape with only the episode
ordinal masked. A confirmed series preference uses the existing Kurina.db
user-decision keys and a stricter, order-independent set of variant signatures.
A changed set, missing signature or ambiguous match cannot replay that choice
on classified plans. Explicit subtitle variant restrictions remain separate.

## v0.8.3 presentation and integrity (3G–3H)

`application.presentation` projects raw season and episode labels into an
inspectable prefix, display title and portable filename component. The
output planner supplies season context only for a matching titled folder.
This projection never edits the provider cache or identity keys.

The canonical filename is `[Series Name] sXXeXX - [Episode Presentation Title].mkv`.
`episode_presentation` tries the full label first. For a titled folder such as
`Omega - Part 1`, it can also match the complete scope `Omega` at a colon
or dash boundary. The shorter match preserves internal punctuation and
requires meaningful suffix text. A generic folder supplies no such evidence.
Generation and the managed naming audit both call `render_output_path`.
Assessment compares the source filename with the same planned filename.

`application.integrity.Selection` snapshots the discovery scope before
filtering. Each original path seeds a deterministic observation ID carried
by the plan across rebuilds and output renames. This is a selection-local
key, not a content fingerprint. Assessment Fix keeps the same inventory
even when only a subset needs work. The processing manifest records the ID,
stream dispositions and reasons for omissions.

Reconciliation compares the initial audio/subtitle IDs with current
TrackIdentity decisions and checks for missing or duplicate assignments.
The runtime reopens installed outputs, checks the existing validation
contract and compares ordered codecs and channel counts. Already-compliant
items also need readback. The report separates queue execution from verified
coverage and lists per-season totals, file outcomes and stream decisions.

### RC2 decision and outcome boundaries

A grouped ordinal can denote a local collection. Provider season labels,
contiguous ranges and complete episode sets must corroborate it. Competing
destinations require one batch confirmation. Assessment Fix carries forward
the selected mapping. Folder numbering alone cannot establish a TV season.

Each authorised observation carries a session decision bound to the episode,
policy, scope and candidate signatures with multiplicity. Rebuilds replay
compatible choices. Managed readback checks the authorised set projected
through the existing target metadata rules, independently of local IDs.
Manifest records are audit evidence. They grant no authority to another run.

RunOutcome connects the integrity report, CLI, session and action history.
Output checks and editorial review have separate results. Extracting wider
workflow orchestration from the runtime adapter remains post-v0.8.3 work.

## Release numbering reconciliation

Provider indexing retains episode IDs, season labels and order evidence from the existing cache. The episode_order resolver checks explicit regular coordinates against the selected order. A literal contradiction triggers comparison of the sorted source sequence with a contiguous provider prefix ending at a season boundary. The prefix may exclude later arcs. For a partial single season, at least two unique title anchors must cover every selected episode and agree on the offset. Competing orders need discriminating evidence. Absolute and collection-local inference keep their existing paths.

EpisodeCoordinate binds source, sequence position and canonical pair to provider ID, order and titles. Assessment previews a proposal once. Reuse is limited to the same session, root, profile policy, file mapping and catalogue evidence. Persistent release fingerprints are deferred. Recheck the selection and catalogue at handoff and before execution. Verify the canonical provider identity on output and report translation separately from execution. The original ledger remains authoritative.

## Numeric release groups and subseries

Episode identity reads bounded Sxx tokens inside release folders. The prefix supplies name evidence and the technical suffix is discarded. The scoped resolver compares distinctive root or release words with adjacent season labels in the selected provider cache, discounting series and release terms. It tests local ordinals against group lengths and continuous ordinals against the scoped catalogue. It checks group membership, provider IDs and competing orders. A reset preserves each group's episode numbers. A missing file never moves subsequent coordinates.

NumberingScope records the name, mode, observed group ranges and provider lengths on the existing OrderDecision. Material changes use the same one-time preview, session evidence checks and canonical verification as explicit release translation. Unchanged literal mappings need no approval. Named flat subsets without structural anchors require review. Genuine series-root ordinals retain their existing path.

An exact recognised title following a leading ordinal can contradict a proposed destination. Unmatched translated titles supply no negative evidence. There is no fuzzy translation or new provider request. Missing or ambiguous collection labels can leave a release unresolved.

## Structural provider windows

When season labels are absent or insufficient, scoped_order searches adjacent regular seasons with complete episode numbering. A partial matching label constrains the search. The resolver requires a collection cue, consecutive source groups and a compatible span. Continuous ordinals index the window directly. Reset groups must match individual season lengths. Whole-series position one cannot substitute for an unanchored collection.

Structural discovery requires a start at one and allows one internal omission in a continuous span. Sparse or partial selections need independent scope evidence such as matching cached season labels. Recognised conflicting episode titles reject a window. Canonical folder numbers can distinguish otherwise compatible windows. Equal alternatives stay unresolved and appear in the report. Provider ID checks and the existing decision context still apply. The selected cache supplies episode identities and titles. No date inference or new metadata calls are used.
