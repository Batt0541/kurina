**PRODUCT & TECHNICAL SPECIFICATION**

# KURINA MASTER SPECIFICATION

Canonical product behaviour, architecture, safety rules, and approved roadmap

| **Field** | **Canonical value** |
|---|---|
| Specification version | 1.5 — project-wide reconciliation through 13 December 2026 |
| Current Main Build version | Kurina v0.8.3 — final, 384 packaged tests passed |
| Validated regression reference | Kurina v0.8.3 — protected remux machinery preserved |
| Current approved directions | Evidence/confidence resolution; collection-first Discovery Manifest/shared grammar; fail-closed batch integrity; source-variant policy; experimental Source Fusion integration; canonical semantic subtitle/KRN architecture |
| Source Fusion | Approved Kurina capability; experimental/isolated integration on feature/source-fusion. Timeline Compatibility Scanner 0.1.8 is validated as read-only evidence tooling; semantic subtitle analysis v0.2.2 is read-only with 19/19 regressions; fusion write path remains gated. |
| Status | Canonical until superseded by an explicitly approved revision |

| AUTHORITY This document is Kurina’s source of truth. Feature-chat ideas are exploratory until committed here. Feature conversations do not update this specification automatically. If code, reports, or older conversations conflict with this specification, the conflict must be surfaced before implementation. |
|---|

Prepared from the Kurina Main Build, Source Fusion, ASS/subtitle-semantics, architecture/provider, repository-governance, filename/recovery, and Master Specification project conversations through 13 December 2026. Historical implementation details are included only where they define current behaviour, validated invariants, migration obligations, or explicitly approved product direction. Release-by-release history belongs in Git/tags and changelogs; this specification records the canonical behaviour and architecture those releases establish.

## Document control

### Purpose

This specification defines what Kurina is, how it must behave, what is currently implemented, and which future capabilities have been approved. It is an implementation contract for Main Build and a decision boundary for feature work.

### Status vocabulary

| **Label** | **Meaning** |
|---|---|
| IMPLEMENTED | Present in the current baseline and expected to work now. |
| IN PROGRESS | Approved implementation work is underway, but the release has not replaced the validated baseline. |
| EXPERIMENTAL / ISOLATED | Approved prototype/integration work is deliberately separated from validated main and may be opt-in. It must not be treated as production baseline until its acceptance gates pass and it is deliberately merged. |
| TESTED / NOT VALIDATED | A build or capability has been exercised, but one or more acceptance checks remain failed or incomplete. It does not replace the validated baseline. |
| APPROVED / PLANNED | Product direction is accepted, but implementation is not claimed. |
| FUTURE | Useful direction retained for later design; not yet a committed release requirement. |
| SUPERSEDED | Historical behaviour that must not be treated as current. |

### Change discipline

1.  Explore alternatives in the relevant feature conversation.

2.  Define the intended behaviour and technical approach before asking Main Build to absorb a new capability.

3.  For Source Fusion and other technically uncertain capabilities, build and test an isolated prototype/package on representative real media before promotion.

4.  Explicitly approve the validated behaviour, safety limits, and unresolved boundaries before it becomes canonical.

5.  Update this specification and record the decision or revision; feature conversations do not synchronise into it automatically.

<!-- -->

1.  Implement Main Build against the current specification and flag conflicts before changing behaviour.

2.  After regression and real-media validation, update feature status from planned to implemented and record the release.

### Source precedence

- This Master Specification takes precedence for current intent.

- Validated current code and real-media tests determine what is actually implemented.

- Feature conversations provide rationale and unresolved detail, but do not override this document automatically.

- External metadata providers describe source facts; Kurina profiles and explicit user decisions define policy.

- Recency alone does not make a feature-chat proposal canonical: the latest proposal remains exploratory until explicitly approved and committed in this document.

## 1. Product definition

Kurina is a macOS-first media-library intelligence and preparation system for movies and episodic media, initially developed around anime. It analyses media, resolves identity and ordering through provider-independent metadata, normalises MKV structure, produces library-ready copies, assesses collection health, remembers processing state, and reports what needs attention—without modifying originals.

### Product promise

| **CORE PROMISE** Understand, clean, and maintain a media library with preflight-first automation, deterministic safeguards, human review at genuine ambiguity, and no destructive changes to original media. |
|---|

### Primary user intents

| **Intent** | **User need** | **Kurina outcome** |
|---|---|---|
| Remux | Prepare a newly downloaded source | Resolve blockers, create clean copies, validate, report |
| Assess | Understand a file, batch, season, or library | Completeness, quality, normalisation, contextual next actions |
| Source Fusion | Combine the best video and language tracks from multiple releases | Prove timeline compatibility, correct safe timing differences, remux, validate |
| Reports | Review findings and processing history | Purposeful, persistent, series-organised evidence |
| Settings | Define output, metadata, naming, and policy | Persistent configuration with safe defaults |

Information architecture note. The canonical top-level product areas remain Remux, Assess, Reports, and Settings. Fix is a contextual action within the relevant workflow rather than a separate top-level destination. Source Fusion is an approved Kurina capability. Its code may now be integrated experimentally and opt-in on an isolated feature branch, but its final user-facing placement remains open; validated main must not change until Source Fusion acceptance tests pass and a deliberate merge is approved.

### Non-goals

- Kurina is not a downloader or piracy tool.

- Kurina does not promise semantic lip-sync verification for arbitrary dubbed audio.

- Kurina does not silently repair structurally different audio edits in the initial Source Fusion scope.

- Kurina does not overwrite, delete, rename, or move source files as part of normal processing.

- Kurina does not automatically publish processed files back to NAS/SMB libraries.

## 2. Product principles and invariants

| **Principle** | **Mandatory interpretation** |
|---|---|
| Preflight first, remux once | Scan, classify, resolve batch-wide ambiguities, then execute one coherent batch. |
| Originals are immutable | All normalisation and fusion output is written as a new file. |
| Evidence before confidence | Metadata, semantics, technical evidence, and batch consistency inform decisions. |
| Ask only when necessary | High-confidence safe cases are automated; genuine uncertainty becomes review. |
| Colour reinforces meaning | Status text and symbols remain present; colour is never the sole signal. |
| Persistent brain, replaceable build | Profiles, caches, settings, reports, and state survive version-folder replacement. |
| The manifest is authoritative | Finder tags and other visual markers are cosmetic and non-fatal. |
| Validate before promotion | A newly built output must pass structural validation before success or replacement is recorded. |
| Independent claims | Media kind, entity identity, source lineage, track semantics, episode identity, and timeline safety are separate claims. Contradictions are surfaced rather than collapsed into one confidence score. |
| Batch integrity fails closed | Every selected expected item receives a terminal outcome; blocked or failed items may not silently disappear from the batch result. |
| Discover once, reuse evidence | Collection/path/media evidence is captured into a shared discovery model and reused by identity, assessment, planning, and execution rather than reparsed inconsistently by each workflow. |

## 3. System model

### Logical architecture

Kurina must evolve as a reusable engine with multiple interfaces. The current terminal experience is a client of the same product rules that a future native macOS application will use.

| **Layer** | **Responsibilities** |
|---|---|
| User experience | Purpose-driven menus now; future SwiftUI application, progress, review, settings, dashboards. |
| Workflow/session | Persistent Remux and Assessment sessions, contextual actions, batch expectations/terminal outcomes, reusable discovery evidence, and explicit user decisions. |
| Domain engine | Media kind and entity identity, Evidence/Hypothesis/Risk/Resolution/Confidence, episode identity/order, source-family/variant policy, track semantics, state transitions, planning, and batch integrity. |
| Media execution | MKVToolNix command construction, atomic output creation, timing corrections, validation. |
| Metadata | Provider adapters, identity resolution, provider-independent canonical Kurina metadata, episode ordering, series/movie provider roles, caches, profiles, and mappings. |
| Persistence | Settings, profiles/series preferences, metadata cache, aliases, discovery evidence, manifests/fingerprints, library state, reports, processing history, and SQLite-backed session/state data. |
| Integration | Finder selection/opening, optional Finder tags, mounted SMB/NAS read access. |

### v0.5 architecture contract — IMPLEMENTED / VALIDATED v0.5.2.1

v0.5 is the validated architectural foundation beneath the current Main Build line. Kurina v0.5.2.1 is the recovered regression reference: it preserves the v0.4.4.1 behaviour while reorganising the internal structure for Source Fusion and future growth.

- Isolate the proven MKV processing core behind an adapter rather than rewriting working media logic merely to fit the new architecture.

- Establish a real kurina/ package with stable domain models, application/session orchestration, SQLite-backed persistent state, and infrastructure adapters.

- Use Scan → Assess → Plan → Execute → Verify as the canonical application lifecycle. The lifecycle must be exercisable independently of the terminal presentation layer.

- Make episode ordering an explicit domain concern rather than an implicit CLI or filename-side effect.

- Keep the CLI thin: it gathers input, presents outcomes, and invokes application use cases; product policy and workflow orchestration belong outside the CLI.

- Preserve the validated v0.4.4.1 behaviour and durable Application Support data through migration; architectural work is not permission to change product semantics silently.

- v0.5 lays the foundation for Source Fusion and future interfaces; full Source Fusion execution and the native SwiftUI application remain separate capabilities unless explicitly promoted.

- Validation update (18 August 2026): v0.5.2.1 resolved the named TVDB flexible-order collision so Story and Streaming remain distinct, including One Piece Streaming Order; the recovered regression run passed 18 checks and protected remux functions remained unchanged.

- v0.5.2.1 was subsequently validated across One Piece Streaming Order, absolute-to-season/episode mapping, subtitle role handling, ambiguity resolution, central output, post-remux verification, HTML reports, SQLite state, navigation, and persistent history. The earlier v1.3 “TESTED / NOT VALIDATED” record is superseded.

### v0.7–v0.8 resolution architecture — IMPLEMENTED / VALIDATED v0.8.2

The current Main Build extends the v0.5 foundation with first-class identity, evidence, presentation, source-policy, and fail-closed batch models while continuing to protect the proven remux/validation machinery.

- v0.7.0 established first-class identity/evidence/presentation boundaries, SQLite v3 migration, canonical safety gates, and a consistent presentation layer; the protected remux core remained unchanged.

- v0.8.0 formalised Evidence, Hypothesis, RiskFlag, Resolution, Confidence, and ResolutionAction. Resolution proceeds from baseline evidence through contradictions to an explicit AUTO / ASK / BLOCK action rather than hiding contradictory signals inside one score.

- Media kind is evidence-backed. Numeric provider IDs are entity-aware; where the same numeric ID is plausible in more than one namespace, Kurina requires an explicit entity choice. A resolved entity may reroute the whole selected folder to the correct Series or Movie workflow.

- Alias-aware provider matching combines token coverage, similarity, year evidence, and candidate margin. Confirmed local folder labels may persist as detection aliases rather than being discarded after one run.

- v0.8.2 introduced collection-first Discovery Manifest and shared batch grammar: inventory the selected collection once, parse collection patterns consistently, corroborate with provider evidence, then reuse the manifest downstream. The Albator 84 E01–E22 fixture resolves as a 22-episode Series batch with provider corroboration.

- v0.8.2 was the previous validated main: 204 packaged tests passed, with compile/profile/launcher/ZIP checks and the protected remux machinery preserved.

### External tools and services

- MKVToolNix / mkvmerge is the primary container inspection and remux engine.

- TheTVDB v4 is the primary series provider for series identity, episodic metadata, and episode ordering; local caches reduce repeated calls.

- macOS Finder is used for folder selection, opening outputs/reports, and optional visual tags.

- Future subtitle validation may use ffsubsync and/or ALASS as independent evidence, subject to quality gates.

### Provider-independent metadata architecture — CANONICAL / IMPLEMENTED FOUNDATION (v0.8.x)

Kurina’s canonical metadata is provider-independent. Provider-specific payloads are evidence inputs, not domain objects that leak into assessment, remux, reporting, or policy. The v0.8.x resolver implements the evidence/entity boundary; provider-role policy remains explicit and independently configurable.

- Canonical flow: selected media → provider adapters/evidence → Identity Resolver → provider-independent Kurina canonical metadata → policy → assessment/remux.

- Movies: filename/path evidence resolves primarily through TMDB; TMDB is the primary movie identity and metadata provider.

- Series: filename/path evidence resolves to the TVDB series, then through TVDB episode identity/order; TVDB is the primary series/episode structure provider.

- Kodi-style local NFO/XML is optional local-scan evidence only. It may enrich identity evidence, but it is not a primary provider and must not override the selected primary authority.

- IMDb/Wikidata may act as identity bridges or validation evidence where useful; they do not replace the role-specific primary provider.

- Settings do not require a single global “default provider”. The TV Shows provider setting selects the series/episode provider; TVDB is the current choice while the architecture remains open to another provider later.

## 4. Media identity and metadata

### Collection-first discovery and entity resolution — IMPLEMENTED / VALIDATED v0.8.2

Kurina first builds one Discovery Manifest for the selected collection. The manifest preserves paths, filenames, parse candidates, media-kind evidence, provider/entity evidence, episode candidates, and contradictions so later stages consume the same facts.

- Shared batch grammar is authoritative across workflows. A filename pattern learned by discovery must not be reinterpreted differently by Remux, Assess, Fix, or provider lookup.

- Series identity is path-bounded: walk the nearest meaningful parent labels, skip generic season/collection folders, and do not let sibling titles contaminate one another.

- Media kind is a resolution result, not a menu assumption. If the evidence resolves the selection as a different entity kind, Kurina may reroute the whole target to the correct workflow rather than continuing under the wrong Series/Movie assumption.

- Manual numeric provider-ID recovery must verify the entity namespace. When the same number is valid for more than one kind, Kurina asks rather than guessing.

### Series discovery

1.  The user selects a folder before selecting or configuring a show.

2.  Kurina attempts high-confidence matching against configured and persistent profiles.

3.  If no profile matches, Kurina invokes the applicable identity provider path: TVDB for series; TMDB for movies. The folder/file evidence remains available to the resolver rather than being discarded.

4.  The user chooses the correct result when multiple plausible provider candidates remain.

5.  For series, Kurina generates a safe baseline profile, caches the selected TVDB identity and applicable episode orders, and continues the original workflow without returning to the main menu. Movie-specific policy must use the same provider-independent identity boundary.

### Profile policy

A series profile combines identity and policy: original language, required/preferred/optional languages, subtitle roles, naming rules, release-specific mappings, and exceptions. Unknown original-language codes must not be guessed; the user chooses a supported language or cancels.

#### Series preferences and Japanese presentation — IMPLEMENTED v0.7.1 / v0.7.1.1

Series-level editorial choices such as Japanese display naming are asked once when necessary, persisted as explicit Series Preferences, visible to the user, and refreshable rather than being rediscovered episode by episode.

- Path-based Romaji recovery may support presentation when provenance is trustworthy; early episode detection must not silently lock an accidental episode-1 choice into the whole series.

#### Naming identity versus metadata identity

The library-facing name used for filenames, output folders, and human-facing reports is a Kurina policy value and does not have to equal the provider title. Provider identity remains intact for matching, caches, stable IDs, and episode-order resolution. For current series behaviour, TVDB is the structure authority; for movies, TMDB is the identity/metadata authority.

#### Presentation language provenance — IMPLEMENTED v0.6.2.6 / v0.6.2.7

Presentation titles are separated from provider identity. English-facing presentation may be preferred where policy calls for it; Japanese presentation may use Romaji/Latin only when the language provenance supports that interpretation.

- Latin script alone is never evidence that a title is Romaji. Unrelated Latin-script translations (for example Slovak, French, or Spanish) must not be promoted as Japanese presentation merely because they use Latin characters.

- Trusted path aliases such as Shingeki no Kyojin may act as a Romaji fallback when provider data is inadequate. Legacy profile/cache presentation provenance must be revalidated rather than blindly inherited.

#### Yearless library naming — APPROVED HOTFIX CONTRACT (v0.6.2 line)

Kurina keeps metadata/source identity and library-facing naming as separate values throughout the pipeline. Example: metadata identity “Sugar (2024)” remains intact while the library-facing name is “Sugar”.

- Do not strip a trailing year disambiguator before identity resolution. Repeated filename evidence such as “Sugar (2024)” must remain available while Kurina decides which series the batch belongs to.

- Only after identity is resolved may a trailing parenthesised year disambiguator be removed from the library-facing name.

- The library-facing name drives {show} in the filename pattern, the output series folder, assessment expected filename, and human-facing report series/report folder names. Technical evidence may still show the provider identity with its year.

- Existing year-bearing outputs are not silently renamed or moved during startup/migration. Assessment should report a naming-normalisation issue and the explicit Fix flow handles the change under existing safety rules.

- Regression contract: Sugar (2024) → Sugar; Shōgun (2024) → Shōgun; Doctor Who (2005) → Doctor Who. Blade Runner 2049, 1883, The 100, and Summer (2024) Reunion remain unchanged.

### Episode identity

- Support season/episode notation and absolute episode numbering.

- Use official metadata to map absolute episodes to the desired library order.

- Use series-scoped release aliases and offsets only when explicitly configured.

- Never generalise a dangerous mapping from one series to all series.

- Treat pre-existing library files and Kurina-created outputs as distinct provenance states even when both map to the same episode.

#### Episode-order selection — VALIDATED v0.5.2.1

Episode ordering is an explicit domain concern and the UI must expose supported order modes without collapsing distinct provider orders into one label. Selection must continue through the application/domain path into actual episode resolution.

v0.5.2.1 resolved the flexible-order name collision and validated Streaming Order as distinct from Story alongside Auto, Aired, DVD, and Absolute. One Piece Streaming Order and absolute-to-SxxEyy mapping were included in the recovered validation matrix.

#### Approved Bleach TYBW mapping

| **Release identity** | **Library identity** |
|---|---|
| TYBW S01E01… | Bleach S17E01… |
| TYBW S02E01… | Bleach S17E14… |
| TYBW S03E01… | Bleach S17E27… |
| TYBW S04E01… | Bleach S17E41… |

This mapping is profile-specific. Ordinary ‘Bleach S01E01’ remains S01E01.

### Ignored content

Recognised extras folders are excluded from episode health calculations but reported quietly as ignored content. Defaults include Extras, Featurettes, Bonus, Bonus Features, Behind the Scenes, Interviews, Trailers, Promos, and Deleted Scenes, case-insensitively. ‘Specials’ is not ignored by default because Season 0 may contain genuine database episodes.

## 5. Track policy and classification

### Language importance

| **Policy** | **Meaning** | **Missing-result** |
|---|---|---|
| REQUIRED | Critical to the identity or minimum acceptable source | REVIEW; do not automate |
| PREFERRED | Strongly desired but absence must not create viewing gaps | INCOMPLETE; process safely |
| OPTIONAL | Retain when policy permits; absence is acceptable | No quality penalty |

### Track-role evidence

Role detection is confidence-based and uses multiple signals in descending evidential weight. No single weak naming clue should override contradictory explicit metadata or technical evidence.

1.  Explicit metadata: language, default flag, forced-display flag, codec, channel layout, and track type.

2.  Track-name semantics: e.g. Signs, Signs/Songs, Forced, Foreign Parts, Full Subs, Dialogue, SDH, and CC.

3.  Subtitle event density: sparse signs/forced tracks versus dense full-dialogue tracks.

4.  Batch consistency: repeated structures across episodes strengthen a classification and permit one decision to apply to matching files.

5.  User resolution: only when confidence remains insufficient or evidence conflicts.

#### Batch consistency intelligence — IMPLEMENTED v0.5.3

Kurina uses batch-wide context before escalating per-file ambiguity. Consistency evidence should reflect recurring source families, coverage, and series-wide choices rather than treating each episode as an isolated decision.

- v0.5.3 implemented regional Spanish/Portuguese track-name inference and batch-wide audio source-family analysis.

- Context outranks ambiguity-pattern shape: prefer a recurring, well-covered source family when the evidence is compatible; exact-pattern fallback remains for unresolved cases.

- Partial alternatives are warned about rather than silently auto-selected. A batch-level choice may apply across compatible variants/episodes, with episode-level exceptions only where the evidence genuinely differs.

### Series source-family / source-variant policy — IMPLEMENTED v0.7.1.2

Kurina distinguishes a broad Source Family from a more specific Source Variant. Series policy may persist a preferred subtitle/source variant and an explicit fallback mode rather than rediscovering that preference in every batch.

- Cross-batch discovery may identify compatible variants belonging to the same family. Strict mode blocks fallback when the preferred variant is absent; allow-fallback mode may use a compatible alternative while reporting the substitution.

- Source-variant preferences participate in both Remux and Assessment Fix refresh flows. Partial alternatives remain visible and are not silently promoted over the explicit series policy.

### Main Build subtitle selection roles

| **Role** | **Typical evidence** | **Treatment** |
|---|---|---|
| Full | Full Subs, dialogue, high event count | Retain per language policy; normally not forced |
| Forced / signs | Forced flag, Signs/Songs, Foreign Parts, sparse events | Retain separately; set role/flags per profile |
| Accessibility | SDH or CC naming | Distinct variant; do not silently substitute for standard full subtitles |
| Duplicate / inferior | Same role and language with lower-confidence or profile-deprioritised source | Drop only when deterministic; otherwise resolve |

### Canonical subtitle semantic architecture — APPROVED / READ-ONLY VALIDATED v0.2.2

Whole-track semantic roles are distinct from event-level content roles and from Matroska flags. Canonical whole-track roles are FULL, DIALOGUE-ONLY, SIGNS / SONGS, SELECTIVE / REQUIRED, SONGS-ONLY, COMMENTARY, and UNKNOWN.

- Matroska default and forced-display flags are technical metadata, not semantic role names. A forced/signs track can corroborate content classification, but its absence is not negative evidence and must not force a guess.

- Canonical episode content is organised as Dialogues — Primary, Secondary/Concurrent, and Special (attack/technique/spell); Extras — including signs/labels/SFX, background/media, narration/internal, and info/translation where confidently identifiable; Opening Song and Ending Song are separate, each with Romaji, Kanji, and Translation layers.

- Concurrency is an attribute of an event/relationship, not a replacement semantic category. When a finer Extra subtype is unreliable, preserve the broader Extra meaning rather than manufacturing precision.

- Canonical KRN namespaces are KRN.Dialogue.Primary, KRN.Dialogue.Secondary, KRN.Dialogue.Special, KRN.Extra, KRN.OP.Romaji, KRN.OP.Kanji, KRN.OP.Translation, KRN.ED.Romaji, KRN.ED.Kanji, and KRN.ED.Translation.

- Semantic role and visual recipe are separate. The approved long-term Kurina Style aims for the same KRN semantic role to render consistently across tracks, episodes, and series, but canonicalisation must come before restyling.

- Before deliberate restyling, preserve authored events, timing, layers, overrides, fonts/attachments, and rendering intent. SRT→ASS conversion and universal KRN visual styling are planned capabilities, not permission to discard authored structure.

- Cross-track semantic fusion may use each track’s strengths: current Bleach calibration treats English as the stronger Secondary/Concurrent authority and French as the stronger Special-dialogue authority, allowing semantic promotion across languages while preserving the original events and timing of each track.

- Read-only v0.2.2 passed 19/19 regression checks across Bleach Episodes 1, 12, and 13, including cross-track Special promotion and canonical namespace reporting; Analyse/Assess HTML, TXT, and JSON outputs passed. The next approved step is lossless canonical ASS output before universal restyling or fusion/remux.

### Ordering and metadata

- Track order is profile-driven and deterministic, not inherited accidentally from a release.

- Track names and language codes are normalised while preserving encoded media quality.

- Default and forced flags are explicit policy decisions.

- Anime subtitle attachments/fonts and chapters are preserved when retained tracks require them.

- Internal release titles may be removed when the library filename carries authoritative episode identity.

## 6. State models

### Source processing state

| **State** | **Definition** | **Automation** |
|---|---|---|
| READY | Safe and satisfies required and preferred policy | May process |
| INCOMPLETE | Safe, but one or more preferred tracks are missing | May process; record missing features |
| REVIEW | Ambiguity or critical requirement missing | Block until resolved |
| EXISTING | Pre-existing library copy detected; not proven to be Kurina-created | Assess/adopt only with evidence |
| PROCESSED | Kurina created and validated the retained output | Remember and avoid blind repetition |
| PROCESSED — INCOMPLETE | Validated Kurina output with recorded preferred-track gaps | Eligible for future upgrade |
| INVALID | Output fails current validation or audit | Needs attention; do not treat as success |

### Superseded state

| **SUPERSEDED** HOLD is replaced by INCOMPLETE for safe-but-suboptimal files. REVIEW remains the state for unsafe, ambiguous, or critical failures. |
|---|

### Assessment dimensions

Completeness, content quality, and normalisation are independent. A complete series may still contain episodes needing quality work; a present episode may be incomplete; an otherwise good file may only need naming or metadata normalisation.

| **Dimension** | **Question** | **Example result** |
|---|---|---|
| Presence / completeness | Does the expected episode exist in the selected scope? | 37/37 found; 0 missing |
| Content quality | Does the file contain the required/preferred media? | Missing French audio → INCOMPLETE |
| Normalisation | Does structure and naming meet Kurina policy? | Track order and filename need normalising |
| Provenance | Was this output created and validated by Kurina? | PROCESSED versus EXISTING |

### QC verdict and completeness

Missing episodes are a completeness finding and remain separate from the media-quality verdict for files that are present.

- PASS means the present media satisfies the applicable content-quality and normalisation policy.

- NEEDS WORK means non-critical cleanup or reviewable quality/normalisation issues remain.

- CRITICAL is reserved for required-content, identity, or safety failures that make automatic acceptance inappropriate.

- These report verdicts do not replace the internal READY / INCOMPLETE / REVIEW / EXISTING / PROCESSED state model.

## 7. Remux workflow

### Canonical journey

1.  Select source folder.

2.  Identify the series and assessment scope.

3.  Recursively scan episodes, containers, tracks, attachments, chapters, and candidate identities.

4.  Classify each file as READY, INCOMPLETE, REVIEW, EXISTING, or already PROCESSED.

5.  Resolve recurring ambiguities before execution; allow a decision to apply to genuinely similar files in this batch.

6.  Recompute the preflight plan. If blockers remain, do not start the batch.

7.  Create clean copies in the central Kurina Output location.

8.  Validate every output; record manifest/history only after required validation succeeds.

9.  Present success, incomplete, and needs-attention results within the same session.

### Ambiguity resolution

- Offer meaningful actions such as choosing a role, retaining multiple non-competing roles, keeping all candidates, or cancelling.

- ‘Keep both’ is valid when tracks serve different roles, such as Signs and Full Subs; it must not be framed as choosing one to discard.

- ‘Apply to all’ is based on a matching candidate signature, not merely language or position.

- If files differ materially, fall back to per-file resolution.

- Persistent release-learning is future work and must require explicit confirmation; batch decisions are not silently promoted into permanent rules.

- When a track choice remains ambiguous, the review card should expose the technical evidence needed to decide: track name/ID, language, codec, channels/layout, sample rate, bit depth, bitrate, UID, flags, and relevant source/alternate metadata. Technical richness is evidence, not an automatic “best quality” winner.

### Output and reprocessing

- Default local output: ~/Downloads/Kurina Output, configurable to another local folder.

- Already-compliant source files may use a copy-only path rather than unnecessary remuxing.

- When an output already exists, explain when it was processed and whether the retained file still validates.

- Reprocessing requires confirmation and offers Replace Existing or Keep Both.

- Replacement is atomic: build and validate the new file first, then replace the canonical copy.

- Alternate versions belong in a dedicated \_Versions area, not beside Plex-ready canonical episodes.

### Output finalisation, SMB safety, and recovery — IMPLEMENTED

Output naming is sanitised for network/filesystem compatibility before finalisation. Characters illegal or unsafe across Windows/SMB paths — \< \> : " / \\ \| ? \* — must not survive into canonical output names.

- Success is fail-closed and closed-loop: after copy/remux, Kurina reassesses the produced artifact against the expected identity/name/structure and records manifest/fingerprint provenance only when verification succeeds. Opaque, staged, or unresolved outputs are never certified as success.

- Read-only orphan/incomplete recovery uses layered evidence such as prior manifests/provenance, embedded metadata, Track UID, video fingerprint, media signature, and library gaps. It may propose a canonical identity/name with confidence, but it does not blindly rename or overwrite the recovered file.

- Existing season/output containers are treated additively: reuse the container where safe, never delete siblings to make room, guard episode-identity collisions, and preserve a pre-change snapshot/evidence record for explicit replacement paths.

## 8. Assessment workflow

### Assessment scope

| **Scope** | **Question answered** | **Missing-episode behaviour** |
|---|---|---|
| Selected batch | Are these downloaded files healthy and identifiable? | Do not infer the rest of the series is missing |
| Season | Is this database season complete and healthy? | Compare only with that season |
| Series library | Is the full collection complete and healthy? | Compare with all released expected episodes |

Kurina should infer scope where confidence is high. When a folder spans release groupings or the consequence would be a misleading completeness report, ask one concise scope question.

### Persistent assessment session — IMPLEMENTED v0.4.4

- Opening the report must not discard the active target or analysis context.

- Reassess reuses the same target without another Finder selection.

- Choosing another target is a separate explicit action.

- The post-assessment menu is dynamic: show only naming fixes, ambiguity resolution, clean-copy preparation, report, reassess, or back actions that apply.

- After the last blocker is resolved, Kurina may offer to prepare the clean copies immediately.

### Safe fixes

- Naming-only changes may be offered separately from remuxing.

- Case-only renames must be performed safely on case-insensitive filesystems.

- No assessment action modifies NAS sources automatically.

- Assessment remains read-only until the user explicitly chooses an applicable fix or preparation action.

## 9. Reports and visual language

### One human-facing assessment report — IMPLEMENTED v0.4.4

Library Health and Needs Attention should converge into a single self-contained HTML Assessment Report. Text reports remain available under Technical for diagnostics, but are not the primary user experience.

1.  Summary and overall scope/verdict.

2.  Needs Your Attention, with actionable issues surfaced early.

3.  Completeness for the chosen scope, with long lists collapsed or progressively disclosed.

4.  Episode health, with issues shown beside the affected episode.

5.  Ignored extras.

6.  Technical details and evidence.

### Visual rules

| **Status** | **Text/icon** | **Colour intent** |
|---|---|---|
| Pass | ✓ PASS | Subtle green |
| Needs work | ◐ NEEDS WORK | Subtle amber |
| Critical | ⚠ CRITICAL | Subtle red |

- Use proximity: issue details appear next to the episode or decision they affect.

- Use similarity: status treatments are consistent across summary and episode views.

- Use hierarchy: verdict and actions precede exhaustive evidence.

- Use common regions: episode cards/sections group related evidence.

- Never rely on colour alone; plain-text exports remain unambiguous.

### Storage and discoverability

Canonical report storage remains persistent in Application Support so history survives upgrades. Discoverability is provided by direct ‘Show report’ actions, a Reports area, and optionally a shortcut from the installed version folder.

| **Path concept** | **Required use** |
|---|---|
| ~/Library/Application Support/Kurina/Reports/\<Series\>/Assessments/ | Timestamped assessment history and Latest Assessment |
| …/\<Series\>/Processing/ | Processing reports and validation evidence |
| …/\<Series\>/Technical/ | Diagnostic text/JSON not intended as the primary report |

## 10. Persistence, filesystem, and network safety

### Persistent data root

All durable data belongs under ~/Library/Application Support/Kurina/. The downloaded version folder is disposable.

| **Area** | **Contents** |
|---|---|
| Profiles | Discovered/custom profiles, series policy, Japanese/presentation preferences, source-family/source-variant preferences, and explicit release-specific exceptions. |
| Metadata Cache | Provider responses/evidence, canonical Kurina metadata, selected entities, local detection aliases, episode-order data, discovery evidence, and stable cross-provider mappings. |
| Library State | Known episode health, provenance/fingerprints, missing-feature records, batch expectations, terminal outcomes, and recovery evidence. |
| Settings | Output, naming pattern, metadata, and future user preferences |
| Reports | Assessment, processing, and technical history by series |

### Migration

- Migrate legacy Media Automator Application Support data automatically when safe.

- Copy rather than delete legacy data during migration so rollback remains possible.

- Do not rename hidden manifests or Keychain services impulsively when that would break history or credentials.

### NAS / SMB

| **NETWORK INVARIANT** Mounted NAS/SMB libraries are read-only sources by default. Processed media is written locally; Kurina never silently copies or replaces media on the NAS. |
|---|

- A mounted SMB folder may be selected and assessed recursively.

- Local processing/output is required for remuxes originating from network sources.

- Finder tags may not be supported by every network filesystem and must never determine correctness.

- Any future write-back or synchronisation feature requires a separate explicit specification and user action.

### Repository and release governance — APPROVED / IMPLEMENTED December 2026

Git is the authoritative code/release history; the Master Specification remains the canonical product/architecture contract. These roles must not be collapsed into one document.

- main represents the latest validated release. Protect it against force-push and deletion; changes reach main through deliberate review/PR and CI rather than direct experimental work.

- Source Fusion integration proceeds on feature/source-fusion and remains experimental/opt-in until its acceptance gates pass. Stable main must remain unchanged until a deliberate validated merge.

- Release tags are immutable. CI/release automation builds tagged source, and historical recovery must preserve authentic snapshots rather than reconstructing versions that cannot be proven.

- Authentic legacy ZIPs may live on a disconnected archival branch. Do not rewrite the validated v0.6.2.1+ history to make older history look complete; unavailable releases are documented as gaps.

- The canonical Master Specification belongs in the repository; accepted architectural decisions should additionally be captured as ADRs. Detailed release chronology belongs in Git tags/changelogs, not duplicated into this specification.

- As of the December 2026 archive validation, 15 canonical release trees/tags from v0.6.2.1 through v0.8.2 and their source/ZIP checksums were verified; v0.8.2 remained clean with 204 tests passing.

## 11. Validation, audit, and recovery

### Output validation

- Confirm the output exists and the container is readable.

- Confirm expected video, audio, subtitle, attachment, and chapter retention according to the plan.

- Confirm language tags, names, order, default/forced flags, and filename identity.

- Confirm prohibited or deliberately removed tracks are absent.

- Record success only after validation; preserve originals and existing good outputs on failure.

### Batch integrity — IMPLEMENTED / VALIDATED v0.7.2

Every selected expected episode/item must finish in an explicit terminal state. A blocked, failed, unresolved, or skipped item may not silently disappear from the batch summary.

- For a successful batch, the expected identities must reconcile with successful or already-compliant outputs. Any unexplained difference fails the batch-level success gate.

- BatchExpectation, EpisodeTerminalState, and BatchEpisodeOutcome provide the canonical model; Remux and Assessment Fix both fail closed. Batch Integrity.txt is retained as explicit evidence.

### Audit

Audit is read-only. It checks the retained output library for valid, incomplete, invalid, partial, misplaced, archived, managed, and unmanaged files. It must never delete, rename, move, or modify anything.

### Failure behaviour

- Catch per-file execution failures and continue/report where safe.

- Unexpected workflow errors must still return the user to a coherent next-action menu.

- Report explicitly that no source was modified.

- Cosmetic integrations such as Finder tags are warnings, not processing failures.

- Temporary output never replaces a validated canonical copy until the replacement path succeeds.

## 12. Source Fusion

| STATUS APPROVED / EXPERIMENTAL / ISOLATED. Source Fusion is a Kurina capability, not a separate application. Timeline compatibility evidence is validated through Compatibility Scanner prototype 0.1.8; semantic subtitle analysis is read-only validated through v0.2.2. Integration may proceed on feature/source-fusion, but stable main remains v0.8.2 until fusion acceptance gates pass. The write path, automatic piecewise repair, universal restyling, and final user-facing placement remain gated. |
|---|

### Purpose

Construct a library-ready episode from the best available video and complementary audio/subtitle tracks across multiple releases, while proving that donor timing is compatible with the base timeline.

### Definitions

| **Term** | **Definition** |
|---|---|
| Base | The authoritative destination timeline and normally the preferred video source. |
| Donor | A release supplying one or more desired audio or subtitle tracks. |
| Bridge | The donor video used to establish the donor tracks’ relationship to the base video. |
| Fusion plan | The chosen source for every final track plus timing transformations and evidence. |

### Canonical pipeline

1.  Select the Base source and one or more Donor sources.

2.  Identify and match corresponding episodes across sources.

3.  Inventory desired tracks and define the final track map.

4.  Compare donor video timelines with the Base using multiple distributed samples and scene-aware evidence.

5.  Classify each donor relationship as MATCH, OFFSET, DRIFT, CUT DIFFERENCE, or INCOMPATIBLE.

6.  Calculate only approved safe corrections.

7.  Read desired tracks directly from donor containers wherever possible to preserve timestamp relationships.

8.  Preflight the entire batch and resolve review items before execution.

9.  Remux once, validate the final container and timing evidence, then report.

#### Batch fusion policy — APPROVED

- The user selects a Base folder/source and one or more Donor folders/sources; Kurina reuses its episode-identity machinery to pair episodes before timing analysis.

- Base video is authoritative. Equivalent tracks prefer Base provenance; donors supply complementary tracks only when policy calls for them.

- If the Base episode is missing, that episode is skipped. If a donor is missing for an otherwise valid Base episode, the episode may remain processable as INCOMPLETE rather than becoming a false blocker.

- Existing language, role, forced/default, naming, original-language protection, and validation rules continue to apply to the fused track map.

- Fusion planning may use READY / INCOMPLETE / INVALID as user-facing plan outcomes, while timeline relationships retain MATCH / OFFSET / DRIFT / CUT DIFFERENCE / INCOMPATIBLE evidence states.

### Timeline outcomes

| **Outcome** | **Evidence** | **Initial action** |
|---|---|---|
| MATCH | Same underlying timeline within accepted tolerance | Import automatically |
| OFFSET | Constant donor-to-base shift | Apply fixed timestamp correction automatically |
| DRIFT | Stable linear divergence | Apply timestamp scale automatically when confidence is sufficient |
| CUT DIFFERENCE | One or more structural discontinuities | Subtitles may use gated piecewise tools; audio requires REVIEW initially |
| INCOMPATIBLE | Different edit/episode or inadequate confidence | Do not import |

### Evidence model

- Matching FPS and duration are useful prefilters but never sufficient proof of timeline equivalence.

- Video comparison is language-independent and is the primary bridge for dubbed audio.

- Perceptual frame fingerprints should be sampled throughout the episode with extra samples near scene changes.

- Offset and drift estimates must be supported across the beginning, middle, and end rather than by one local match.

- Independent subtitle-to-speech validation may raise confidence but must have its own quality gate.

### Correction policy

- Constant offset may be auto-corrected using timestamp delay when confidence is high.

- Linear drift may be auto-corrected using timestamp scaling when confidence is high and residual error remains within tolerance.

- Structural subtitle differences may later be corrected piecewise through an approved, quality-gated tool path.

- Structural audio cutting is REVIEW-only in the initial implementation.

- Kurina must never claim universal lip-sync certainty for arbitrary dubs.

### Compatibility Scanner validation — prototype 0.1.8

The Compatibility Scanner is a standalone read-only evidence tool. It must never promote a result merely because the files are the same episode: episode identity confidence and timeline transplantability are separate gates.

- Validated examples include a SAFE same-timeline case (Bleach 122), SAFE subtitle transplantability with available ASS fonts (City Hunter), an incompatible Bleach 215 pair with downstream timing correctly gated, and the Bleach 221 complex stress fixture.

- Bleach 221 / prototype 0.1.8: episode identity resolved SAME_EPISODE_LIKELY, absolute 221, with 86% STRONG_MATCH visual identity despite different numbering.

- The same Bleach 221 pair remained REVIEW for fusion: 47.99% confident visual coverage, STRONG_PARTIAL_CORE_MATCH / PROMISING_BUT_COMPLEX, four major local structural changes and persistent residual discontinuities. Piecewise auto-align is diagnostic only in 0.1.8, so automatic fusion was withheld.

- Donor audio and subtitle transplantability remain REVIEW when the donor timeline has unresolved cuts/inserts. Track timestamps are not trusted until the timeline-established gate passes.

- Prototype thresholds, fingerprint coverage, and subtitle/style heuristics remain experimental and require continued real-library calibration.

### Semantic subtitle fusion — read-only validation v0.2.2

Source Fusion consumes the canonical whole-track roles, episode semantic map, and KRN namespaces defined in Track policy and classification. It may transfer semantic understanding between tracks/languages without flattening authored timing or styles.

- Current Bleach calibration confirms complementary strengths: English is the stronger authority for Secondary/Concurrent dialogue while French is the stronger authority for Special dialogue; cross-language Special promotion is validated.

- v0.2.2 remains read-only. Its 19/19 regression set across Episodes 1/12/13 validates semantic grouping/reporting, not MKV writing or universal restyling.

- The next approved implementation step is lossless canonical ASS output: reorganise semantics into KRN namespaces while preserving timing, layers, overrides, fonts, and rendering. Universal Kurina Style follows only after that lossless boundary is proven.

### Experimental integration boundary — APPROVED December 2026

Source Fusion may now be integrated incrementally on feature/source-fusion as an opt-in experimental path. Models/parsers/comparison/style work should land in small reviewable increments; runtime fusion remains isolated from validated remux until acceptance tests prove it.

- The planned write path keeps Base video and equivalent good Base tracks, adds only genuinely missing donor tracks plus required font attachments, preserves Base chapters/tags, writes a new MKV plus provenance manifest, and never overwrites originals.

- Only timeline relationships classified safe/auto-fixable under the approved timing gates may enter a write experiment. Structural cuts/discontinuities remain BLOCKED/REVIEW; a successful same-episode identity match alone never authorises track transplant.

- Initial runtime validation should be single-episode and compatibility-gated before any batch write path is promoted.

### Source Fusion state and UX

Fusion results should be presented per matched episode and donor, with identity confidence, timeline safety, correction type, evidence, and the chosen final track map. The preferred prototype information flow is “scan → understand → investigate”: surface the verdict first, keep technical evidence expandable, and show an explicit NOT SAFE FOR AUTO-FUSION signal whenever the timeline gate fails. Batch-wide patterns may be resolved once only when candidate signatures and timing evidence genuinely match.

## 13. Current implementation and validation baseline

Kurina v0.8.3 is the validated Main Build. The previous baseline was v0.8.2. A clean packaged validation passed 204 tests plus compile/profile/launcher/ZIP integrity checks, while the protected remux machinery remained unchanged. Earlier v0.5.2.1 remains a useful architectural regression landmark, not the current baseline.

- Canonical main areas remain Remux, Assess, Reports, and Settings; Fix stays contextual rather than becoming a fifth destination.

- Central local Kurina Output independent of source location, with configurable local destination.

- Folder-first identity/profile detection with persistent provider caches; TVDB remains the primary series/episode structure provider.

- Required / Preferred / Optional track policy; INCOMPLETE files remain processable while critical gaps become REVIEW.

- Preflight ambiguity resolution before batch remux, including repeated-choice application and Keep Both.

- Deterministic track selection, naming, ordering, default/forced policy, attachment/chapter preservation, and validation.

- Assessment scope support, including season-only assessment and selected-folder interpretation.

- Safe naming fixes, including conservative case-only rename behaviour.

- Persistent reports, settings, profiles, metadata cache, manifests, and library state under Application Support.

- Processing memory, retained-output audit, reprocessing confirmation, atomic replacement, and alternate-version handling.

- NAS-aware local output and no automatic NAS write-back.

- Subtle terminal traffic-light hints with accessible text/icons.

- Custom filename pattern persistence and validation; default pattern: {show} s{season:02d}e{episode:02d} - {title}.mkv.

- Already-compliant source recognition and copy-only handling where appropriate.

- Collection-first Discovery Manifest with shared batch grammar and path-bounded identity evidence; Albator 84 E01–E22 is the canonical v0.8.2 batch-discovery acceptance fixture.

- Evidence/Hypothesis/RiskFlag/Resolution/Confidence/ResolutionAction domain model with contradiction-aware AUTO / ASK / BLOCK resolution.

- Evidence-backed Series/Movie resolution, entity-aware numeric IDs, alias-aware provider matching, and whole-target rerouting after wrong-workflow detection.

- Persisted series preferences for Japanese presentation and source variants; language provenance prevents arbitrary Latin translations from being misclassified as Romaji.

- Fail-closed batch integrity: every expected item receives a terminal outcome and expected-vs-actual output reconciliation gates batch success.

- SMB-safe canonical naming, persistent manifests/fingerprints, closed-loop post-remux verification, and read-only orphan/short-name recovery.

### Inherited validated behaviour from v0.4.4 / v0.4.4.1

- Multi-signal subtitle-role inference using explicit metadata, track-name semantics, subtitle density, and batch consistency, with review when confidence remains insufficient.

- Persistent Assessment Session with dynamic contextual actions across report, resolve, fix, prepare, and reassess flows.

- Single consolidated self-contained HTML Assessment Report with series-organised history and direct opening from the active workflow.

- Explicit selected-batch versus season versus series-library assessment scope, preventing downloaded batches from being misreported as incomplete full libraries.

### Capabilities still outside the validated Main Build execution path

- Source Fusion runtime fusion/write execution and universal Kurina subtitle restyling. Timeline evidence tooling and semantic analysis are validated read-only, but remain experimental/isolated from main.

- Native SwiftUI frontend. The separated domain/application architecture itself is validated in v0.5.2.1.

### Previous validated baseline — v0.8.2

VALIDATED. v0.8.2 superseded v0.6.2.1 as the project baseline. The earlier v0.5.2.1 Streaming Order regression remains closed and its modular foundation is inherited by the current build.

- Current validation includes the inherited episode-order contract (distinct Story versus Streaming, One Piece Streaming Order, absolute-to-season/episode mapping) plus the v0.8 evidence/entity/discovery architecture.

- Historical packaged regression evidence: 204 tests passed in v0.8.2, with compilation, profile loading, launcher/ZIP checks, and protected remux machinery preserved. The historical v0.5.2.1 flexible-order fix passed its 18-check matrix and remains covered by the inherited behaviour.

- Validated end-to-end areas include discovery/identity resolution, subtitle-role handling, source-family/variant policy, preflight ambiguity resolution, central local output, fail-closed batch integrity, post-remux verification, HTML reports, SQLite state, navigation, and persistent history.

### Validated evolution embodied in v0.8.2

- Consistency and source policy: batch-wide source-family context precedes per-file ambiguity; regional ES/PT inference, Source Family→Source Variant policy, persisted preferred variant/fallback mode, and cross-batch refresh are implemented.

- Output/recovery safety: yearless library naming preserves provider/source identity until resolution; orphan recovery is read-only and evidence-based; SMB-unsafe names are sanitised; closed-loop verification and fingerprints prevent opaque outputs from being certified.

- Identity and presentation: ambiguity review exposes technical track evidence; path-bounded identity prevents sibling contamination; presentation uses language provenance rather than “Latin = Romaji”; confirmed series aliases and preferences persist explicitly.

- Resolution/discovery foundation: v0.7–v0.8 makes identity/evidence/presentation first-class, enforces batch integrity, formalises contradiction-aware resolution, supports entity-aware Series/Movie identity, and culminates in the v0.8.2 collection-first Discovery Manifest/shared grammar.

## 14. Approved roadmap

| **Milestone** | **Status** | **Scope** |
|---|---|---|
| v0.4.4 — Intelligence & Workflow | IMPLEMENTED | Multi-signal role inference, explicit assessment scope, persistent assessment session, contextual actions, consolidated HTML report, series report organisation and direct opening; inherited by current main. |
| v0.5 — Architecture Foundation | IMPLEMENTED / VALIDATED | Isolated MKV core, stable domain/application layers, SQLite state, persistent sessions, Scan → Assess → Plan → Execute → Verify, explicit episode ordering, thin CLI. |
| v0.5.3 — Consistency Intelligence | IMPLEMENTED | Batch-wide source-family consistency before per-file ambiguity; regional ES/PT inference; consistent decisions with partial alternatives warned. |
| v0.6–v0.8 — Current Main Build foundation | IMPLEMENTED / VALIDATED | Previous baseline v0.8.2. Adds safe recovery/SMB finalisation, path-bounded identity, provenance-aware presentation, series source-variant policy, fail-closed batch integrity, contradiction-aware Evidence/Resolution domain models, entity-aware Series/Movie routing, and collection-first Discovery Manifest/shared grammar. 204 tests passed. |
| Source Fusion + canonical subtitle semantics | EXPERIMENTAL / ISOLATED | feature/source-fusion. Timeline scanner 0.1.8 validated read-only; semantic/KRN analyser v0.2.2 validated read-only (19/19). Next: lossless canonical ASS output, then single-episode compatibility-gated fusion write; main remains unchanged until acceptance. |
| Provider-independent metadata architecture | CANONICAL / IMPLEMENTED FOUNDATION | Provider evidence → entity/identity resolution → provider-independent Kurina metadata. TMDB primary for movies; TVDB primary for series/episodes/order; local NFO/XML supporting only; no single global default provider. |
| v1.0 — macOS application | FUTURE | SwiftUI frontend over the reusable engine; drag/drop, dashboard, progress, review, settings, library health, queues, and audits. |

### Future candidates, not yet committed

- Explicit release-family rule learning after successful batch decisions.

- Wanted/better-source lists and upgrade suggestions.

- User-configurable ignored-folder vocabulary and broader language engine.

- Piecewise subtitle repair after validation of external tool quality gates.

- Controlled NAS synchronisation only under a separate explicit safety design.

## 15. Acceptance criteria

### Global release gate

- No original media is modified during assessment, remux, fusion, or failed processing.

- No unresolved REVIEW blocker enters automatic batch execution.

- Every success has a validated output and matching manifest/history record.

- A failure leaves previous validated output recoverable and provides actionable evidence.

- Status counts reconcile with per-file results and do not conflate presence, quality, and normalisation.

- Network-source operations write locally by default and do not silently mutate the NAS.

- All persistent state survives replacement of the version folder.

### Validated v0.4.4 / v0.4.4.1 baseline

- Signs and Full Subs are classified as separate forced/signs and full roles when metadata, names, density, and batch evidence support that conclusion.

- A selected download batch does not generate thousands of false missing-episode findings.

- Show report, resolve, fix, and reassess preserve the current target/session.

- The report surfaces actionable issues before exhaustive missing lists and opens the exact report directly.

- Reports are organised by series and purpose while remaining persistent across versions.

### Validated v0.5.2.1 architecture/behaviour

- v0.5.2.1 preserves the v0.4.4.1 behavioural reference while validating the modular architecture; no unapproved user-visible regression is accepted.

- The proven MKV processing core is isolated behind an adapter rather than rewritten without behavioural need.

- Scan → Assess → Plan → Execute → Verify can be exercised through application/domain interfaces without depending on terminal menu code.

- Persistent sessions and state use the approved SQLite-backed model while durable user data remains under ~/Library/Application Support/Kurina/ and survives migration.

- Episode ordering is explicit in the domain model and does not depend on ad-hoc CLI parsing.

- Episode-order modes claimed by the current implementation are exposed consistently through the selector; an approved/expected mode is not silently omitted at the presentation boundary.

- Story and Streaming remain distinct provider orders; Streaming Order is visible and usable end-to-end, including the validated One Piece path.

- A selected order must continue through the application/domain path into episode-order resolution; displaying a label alone is not sufficient validation.

- The CLI delegates policy and orchestration to the application/domain layers and remains replaceable by future interfaces.

### v0.5.3 consistency-intelligence acceptance

- Batch-wide source-family context is evaluated before per-file ambiguity; recurring compatible source families and coverage may support one consistent batch decision.

- Regional Spanish/Portuguese name inference is available; partial alternatives remain visible warnings and are not silently selected as the preferred family.

- Where a batch-level choice applies, it is reused across compatible episodes; materially different episodes fall back to an exception or explicit resolution.

### Provider architecture acceptance

- Provider-specific data terminates at adapters/resolution; downstream policy, assessment, remux, and reporting consume provider-independent Kurina metadata.

- Movie identity/metadata uses TMDB as the primary provider. Series identity, episode identity, and ordering use TVDB as the primary provider.

- Local NFO/XML can enrich evidence but cannot override the primary provider. No single global provider setting is required; provider choice is role-specific.

### Yearless library-naming acceptance

- Identity resolution preserves the raw metadata/source title, including a trailing disambiguating year where present; the library-facing name is derived only after identity is resolved.

- The canonical filename remains \[Series Name\] sXXeXX - \[Episode Title\].mkv with no disambiguating year in the library-facing series name.

- Sugar (2024), Shōgun (2024), and Doctor Who (2005) normalise to Sugar, Shōgun, and Doctor Who; numeric titles or non-trailing-year strings such as Blade Runner 2049 and Summer (2024) Reunion remain unchanged.

- Existing year-bearing outputs are surfaced as naming normalisation work and are never silently moved/renamed by migration.

### v0.8.2 discovery / resolution acceptance

- One Discovery Manifest represents the selected collection and is reused across identity, assessment, planning, and execution; workflows do not maintain conflicting filename grammars.

- Resolution preserves independent evidence/claims and contradictions, and produces an explicit AUTO / ASK / BLOCK action; no single weak score may erase a material contradiction.

- Media kind/entity resolution can reroute a target when the selected workflow is wrong; numeric IDs are namespace-aware and ambiguous cross-kind IDs require a user choice.

- Albator 84 E01–E22 resolves as a 22-episode Series batch with provider corroboration under the shared grammar.

- v0.8.2 packaged regression remains green at 204 tests and protected remux machinery remains unchanged.

### Batch integrity acceptance

- Every expected selected item has one explicit terminal outcome; blocked, failed, unresolved, or skipped items are represented and cannot vanish from summary counts.

- Batch success requires expected identities to reconcile with successful or already-compliant outputs. Any unexplained mismatch fails closed and leaves evidence.

### Output / recovery acceptance

- Canonical names are safe across local and SMB/Windows-compatible path constraints; illegal SMB characters are sanitised before finalisation.

- An output is not successful until closed-loop verification confirms expected identity/name/structure and provenance/fingerprint records are committed.

- Orphan/short-name recovery is read-only and evidence-backed; the known Samba short-name incident is recoverable without blind renaming, deletion, or source mutation.

### Canonical subtitle-semantics acceptance

- Whole-track roles, episode content roles, and Matroska default/forced flags remain separate concepts. Unknown/ambiguous semantics fall back to UNKNOWN/broader Extra rather than guessed precision.

- KRN namespace output, when enabled, must preserve authored event text, timing, layers, overrides, fonts/attachments, and rendering before any universal restyling is allowed.

- The v0.2.2 read-only regression remains 19/19 across Bleach Episodes 1/12/13 before lossless ASS writing is promoted.

### Source Fusion acceptance focus

- The timing/sync engine and semantic analyser are validated in isolation before runtime fusion enters validated main. Experimental code may live on feature/source-fusion, but main remains unchanged until the write-path acceptance gates pass.

- Episode pairing is correct before any timeline or track analysis begins.

- Timeline compatibility is based on distributed video evidence, not FPS/duration alone.

- High-confidence constant offsets and linear drift are corrected deterministically and recorded.

- Audio with structural cuts is never auto-edited in the initial milestone.

- Every imported track has provenance, correction parameters, and validation evidence in the fusion report.

- The scanner must be able to conclude “same episode” while still withholding fusion when timeline evidence is unsafe or structurally complex.

- Bleach 221 remains the canonical complex stress fixture: SAME_EPISODE_LIKELY / 86% visual identity does not override structural discontinuities; prototype 0.1.8 correctly remains REVIEW and performs no auto-fusion.

- The first write-path promotion is single-episode and compatibility-gated: retain Base video/good tracks, add only approved missing donor tracks/required fonts, preserve Base chapters/tags, create a new MKV + manifest, and validate before any batch write path.

- Piecewise alignment is not automatically executed in prototype 0.1.8. Any future promotion requires independent validation and explicit specification of quality gates.

## 16. Decision log — canonical consolidation

| **Decision** | **Canonical outcome** |
|---|---|
| Product name | Kurina, reflecting the project’s origin in cleaning an anime library. |
| Mental model | Canonical top level: Remux / Assess / Reports / Settings. Fix is contextual, not a separate destination. Source Fusion is an approved capability; final navigation placement remains open. |
| Output safety | New local copies; originals immutable; NAS read-only by default. |
| HOLD behaviour | Superseded by INCOMPLETE for safe files missing preferred tracks. |
| Ambiguities | Resolve preflight; batch choices apply only to genuinely matching signatures. |
| Assessment model | Presence, content quality, normalisation, and provenance are separate dimensions. |
| Reports | Persistent storage; direct access; consolidate into one human-facing HTML report in v0.4.4. |
| Persistence | Application Support is the durable source for profiles, cache, settings, state, and reports. |
| Source Fusion | Kurina capability, not a separate app. Experimental integration proceeds on feature/source-fusion; Base video authoritative; donor video is timing bridge; validated main remains isolated until write acceptance. |
| Timing repairs | Offset and linear drift may auto-correct; structural audio differences require review initially. |
| Long-term UI | v0.5 separates domain/application behaviour from the terminal client; a future native SwiftUI interface must sit over the same reusable core. |
| Validated architecture reference | Kurina v0.8.3 is current validated main (384 tests). v0.5.2.1 remains the historical modular-architecture regression landmark, not the current baseline. |
| Naming identity | Provider/source identity remains intact for resolution, caches, stable IDs, and series ordering. Library-facing naming is a separate Kurina policy value and must not be silently replaced by provider titles. |
| QC verdict | Completeness is separate from media QC. PASS / NEEDS WORK / CRITICAL summarise present-file quality and normalisation; internal processing states remain distinct. |
| v0.5 architecture | Validated architectural foundation: isolated MKV core, stable domain/application layers, SQLite state, persistent sessions, Scan → Assess → Plan → Execute → Verify orchestration, explicit episode-order handling, and thin CLI. |
| v0.5.2.1 validation status | VALIDATED. Story/Streaming order collision resolved; One Piece Streaming Order and 18 regression checks passed, with protected remux functions unchanged. |
| v0.5.3 consistency intelligence | IMPLEMENTED. Batch-wide source-family context precedes per-file ambiguity; regional ES/PT name inference; consistent batch decisions with warned partial alternatives and per-episode exceptions only when needed. |
| Canonical metadata architecture | Provider adapters/evidence feed an Identity Resolver; downstream workflows consume provider-independent Kurina canonical metadata rather than provider-specific structures. |
| Provider roles | TMDB primary for movie identity/metadata; TVDB primary for series identity, episodic metadata and order; local NFO/XML evidence only; IMDb/Wikidata may bridge/validate; no single global default provider. |
| Yearless library naming | Remove only a trailing parenthesised year from the library-facing series name after identity resolution. Never weaken filename evidence by stripping it before resolution; existing outputs are fixed explicitly, not silently migrated. |
| Source Fusion prototype status | Timeline Compatibility Scanner validated read-only through 0.1.8; semantic/KRN analysis validated read-only through v0.2.2 (19/19). Same-episode identity and timeline transplantability remain separate gates; write path is not yet validated. |
| Current validated Main Build | v0.8.3. Clean packaged validation: 384 tests plus compile/profile/launcher/ZIP checks; protected remux machinery preserved. |
| Discovery model | Collection-first Discovery Manifest and one shared batch grammar. Downstream workflows reuse the same parsed evidence rather than reparsing independently. |
| Resolution model | Evidence, Hypothesis, RiskFlag, Resolution, Confidence, and ResolutionAction are first-class. Material contradictions drive explicit AUTO / ASK / BLOCK outcomes. |
| Media-kind/entity identity | Series/Movie kind is evidence-backed; provider numeric IDs are entity-aware; ambiguous namespaces require choice; a resolved entity may reroute the whole target. |
| Batch integrity | Every expected item gets a terminal state; expected identities must reconcile with successful/already-compliant outputs before batch success. |
| Series source-variant policy | Persist Source Family/Source Variant preferences and explicit strict/allow fallback mode; cross-batch variant discovery is allowed but may not silently override policy. |
| Presentation provenance | Latin script is not equivalent to Romaji. Japanese presentation requires language provenance or a trusted series/path alias; legacy provenance is revalidated. |
| Output recovery / SMB safety | Canonical names are SMB-safe; success is closed-loop verified; orphan/short-name recovery is read-only and evidence-backed with manifests/fingerprints/metadata rather than blind renaming. |
| Canonical subtitle semantics | Whole-track roles and episode content roles are separate from default/forced flags. KRN.Dialogue.\*, KRN.Extra, KRN.OP.\* and KRN.ED.\* are the approved semantic namespace; canonicalise losslessly before universal styling. |
| Repository governance | main = latest validated release; protect main and immutable tags; experimental Source Fusion stays on feature/source-fusion; authentic legacy snapshots are archived without reconstructing or rewriting proven history; Master Specification + ADRs define product/architecture intent while Git records release history. |

## 17. Open specification items

These items require explicit decisions or empirical validation before implementation values become canonical:

- Numerical confidence thresholds and residual-error tolerances for track-role and timeline classification.

- Exact fingerprinting algorithm, sample density, scene-change selection, and minimum match coverage for Source Fusion.

- Whether and how title cards, alternate cuts, credits variants, and recaps affect timeline classification.

- Exact quantitative thresholds for whole-track semantic classification, event grouping, and confidence promotion beyond the validated calibration corpus; UNKNOWN/broader roles remain the safe fallback.

- HTML report schema, retention policy, and whether Latest.html is a copy, link, or generated pointer.

- Exact stable adapter/API serialisation contracts for the provider-independent metadata boundary, including cross-provider identity bridge fields and cache/version migration.

- Signing, notarisation, sandbox permissions, cancellation semantics, and distribution model for the macOS app.

- Source Fusion information architecture: dedicated top-level entry versus contextual integration into Assess, Remux, and Reports. The latest proposal favours contextual integration while preserving the four existing top-level areas, but explicit approval is still required.

- Source Fusion piecewise alignment: exact segmentation algorithm, confidence/quality gates, and evidence required before any automatic discontinuity repair can move beyond diagnostic-only behaviour.

- Provider expansion policy: criteria for adding or changing a series provider beyond TVDB, and how provider migrations preserve stable Kurina identity without leaking provider-specific structures downstream.

- Lossless canonical ASS writer contract: exact style/event serialisation rules, attachment/font handling, idempotence requirements, and validation needed before KRN namespace rewriting becomes writable.

- Universal Kurina Style: exact visual recipes/tokens for KRN.Dialogue.Primary/Secondary/Special, KRN.Extra, OP/ED layers, and accessibility behaviour across resolutions. Semantic canonicalisation is approved; the visual system is not yet fully specified.

- SRT→ASS conversion policy: which KRN semantics may be inferred safely from unstyled sources, what remains UNKNOWN, and how generated ASS is distinguished from authored ASS.

- Source Fusion write-path promotion: exact acceptance evidence for the first single-episode SAFE/AUTO-FIXABLE merge before any batch execution can be considered.

| **RULE** Open items are not implementation permission to guess. Choose conservative defaults for prototypes, label them experimental, and promote them here only after review and testing. |
|---|

## Appendix A — Canonical default naming

| **Item** | **Default** |
|---|---|
| Filename pattern | {show} s{season:02d}e{episode:02d} - {title}.mkv |
| Example | Death Note s01e01 - Rebirth.mkv |
| Series output | \<Kurina Output\>/\<Series\>/Season XX/\<filename\> |
| Alternate versions | \<Series\>/\_Versions/… |
| Library-facing series name | Remove only a trailing parenthesised year disambiguator after identity resolution; e.g. Sugar (2024) → Sugar. Preserve provider/source identity separately. |

## Appendix B — Canonical terminology

| **Use** | **Avoid or clarify** |
|---|---|
| Frames per second (FPS) | ‘Images per second’ when discussing technical matching |
| Source Fusion | Track Transplant may be used descriptively, not as a separate product. “Same episode” does not imply safe fusion; episode identity and timeline safety are separate gates. |
| Selected batch | Do not call it a full library unless completeness is intended |
| Needs work | Use INCOMPLETE or REVIEW internally according to the actual state |
| Forced/signs subtitle | Default/forced are Matroska flags, not semantic roles. Distinguish whole-track semantics (e.g. FULL, SIGNS / SONGS, SELECTIVE / REQUIRED) from event/content roles and from the forced-display flag. |
| Discovery Manifest | Collection-first canonical evidence model for the selected target; downstream workflows reuse it instead of reparsing independently. |
| ResolutionAction | Explicit AUTO / ASK / BLOCK outcome produced after evidence, hypotheses, risks, confidence, and contradictions are evaluated. |
| Source Family / Source Variant | Family is broad lineage; Variant is a more specific release/subtitle source within that family. Persist policy at series scope when explicitly chosen. |
| KRN namespace | Semantic ASS namespace such as KRN.Dialogue.Primary or KRN.OP.Romaji. Namespace meaning is independent of the eventual visual recipe. |
| Concurrency | An event/relationship attribute (e.g. Secondary/Concurrent), not a technical flag and not a substitute for semantic content role. |

## Appendix C — Canonical subtitle semantic namespace

The namespace below is the approved semantic target for canonical ASS organisation. It defines meaning, not final visual styling. Lossless writable canonicalisation remains the next implementation gate.

| Namespace | Canonical meaning |
|---|---|
| KRN.Dialogue.Primary | Primary/main spoken dialogue. |
| KRN.Dialogue.Secondary | Secondary or concurrent dialogue; concurrency remains an attribute/relationship. |
| KRN.Dialogue.Special | Special spoken content such as named attacks, techniques, or spells. |
| KRN.Extra | Meaningful extra/non-primary-dialogue content where a finer subtype is unnecessary or not sufficiently reliable: signs/labels/SFX, background/media, narration/internal, info/translation. |
| KRN.OP.Romaji | Opening song Romaji layer. |
| KRN.OP.Kanji | Opening song Kanji/Japanese-script layer. |
| KRN.OP.Translation | Opening song translation layer (e.g. English or French according to track language). |
| KRN.ED.Romaji | Ending song Romaji layer. |
| KRN.ED.Kanji | Ending song Kanji/Japanese-script layer. |
| KRN.ED.Translation | Ending song translation layer (e.g. English or French according to track language). |

## v0.8.3 identity and content resolution requirements

Final release. Native acceptance covered Omega (97/97), Lost Canvas (26/26) and naming. The original selection governs batch integrity even when assessment covers a larger managed series.

The first milestone covers 3A–3C. Discover the complete selection before
classification. Interpret evidence at the collection, season, release and file
levels. Explicit season and episode identifiers outrank inferred ordinals.
Partial and non-contiguous selections are valid. Contradictions challenge
only dependent claims. A series match needs identity evidence. Episode counts
can corroborate it. Preserve provider identity separately from presentation.
An unavailable translation requires attention only when that title is needed.

### Track decisions, 3D–3F checkpointed

Keep language, region, role and source lineage distinct. Unknown content is
not unwanted. Prefer explicit IETF evidence, then Matroska metadata and
specific title semantics. Flag conflicting claims. A release hint such as
VOSTFR or a repeated track shape cannot establish language on its own.

Preserve a track safely or request a decision before exclusion. Preferences
rank candidates. Review must expose lower-ranked alternatives and partial
coverage. Allow explicit selection, retention of multiple tracks, permitted
exclusions or cancellation. Required roles stay protected. Limit reuse to
the chosen episode, season, release cohort or batch with compatible semantic
signatures. Persistent choices require opt-in and compatible candidates.

### Presentation and original selection, 3G–3H

Derive episode presentation independently of season labels.
Account for every originally selected file and track through Assessment, Fix
and final verification, including explicit user exclusions. Success requires
evidence against that original scope.

Structural season/subseries/arc context belongs in the containing folder or presentation metadata and must not be redundantly repeated in the canonical episode filename when it is only a provider title prefix.

Keep provider facts and identity intact. When the titled folder carries the context, prefer a complete multi-word season label across safe punctuation, case and spacing differences. For a numbered part, the exact scope preceding the part marker may also match a delimited episode prefix. Keep standalone one-word labels, loose overlaps and titles without meaningful remaining text. Sanitise last.
Missing presentation evidence affects only the selected item's naming.

Count selected files, without inferring gaps in the rest of the series.
Each must be verified after processing, verified as already compliant,
explicitly excluded with a reason, unresolved, blocked, deferred or failed.
Reconcile every observed audio and subtitle stream as retained, deliberately
excluded by user or confirmed policy, superseded by a proven preferred
equivalent, or outstanding. A full profile or uncertain metadata never
authorises a drop.

SUCCESS requires complete intentional accounting. SUCCESS WITH KNOWN
LIMITATIONS allows a genuinely absent preference. Unresolved content,
deferred work and blockers require REVIEW REQUIRED / PARTIAL. Execution
or output verification failure means FAILED. A smaller successful Fix
queue cannot change the denominator.

## Episode order and identity

Explicit SxxEyy identifies the source coordinate strongly, but source and provider numbering schemes may differ.
Keep the release coordinate as provenance. Sequence identity is the episode's one-based position in a supported regular episode order. The canonical coordinate identifies the episode in the selected provider order and determines destination numbering and title.

Prefer compatible literal numbering. A different grouping may cross a provider season boundary inside a single source season. Require corroborated series, sequence and provider evidence and batch authorisation before changing destinations. Counts alone cannot authorise translation. Keep specials separate. Unresolved or conflicting mappings must block processing with an explanation and retain the original selection denominator.

## Scoped episode numbering

Source scope + source coordinate → sequence identity → canonical coordinate.

A structural season identifies source grouping but does not prove that the episode ordinal is season-relative.
A numeric sequence starting at 1 does not prove that it begins at provider series episode 1.

Test repeated numbering against individual release seasons and continuous numbering against the identified collection. Preserve observed positions through gaps. Require independent scope evidence and a single supported mapping before asking for batch approval. Conflicting or ambiguous offsets require review. Keep specials separate and retain every selected file in the ledger.

## Provider window discovery

Series identity → source scope → source numbering mode → candidate provider window → scoped sequence identity → canonical episode identity.

Provider season labels are supporting evidence for scope, not a prerequisite for discovering a canonical provider window.
Total episode count may strongly corroborate a provider window, but count equality alone cannot establish identity.

Compare contiguous regular seasons in the selected order. A continuous release may span different boundaries or a different number of seasons. Respect reset numbering within each group. Preserve original ordinals across omissions. Require review when competing windows, missing anchors or conflicting evidence prevent a unique proposal. Confirm a material translation once per stable assessment.
