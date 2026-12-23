# Kurina v0.7.x Test Plan

## Foundation / architecture gates

1. Selected-path identity evidence is nearest-first, provenance-rich and cannot inspect sibling descendants.
2. Domain and application modules do not import `kurina.engine.runtime`.
3. Canonical CLI depends on `EngineAdapter`, not directly on the runtime.
4. Public domain recovery exports remain backward compatible.
5. Core media models (`Track`, `EpisodeIdentity`, `EpisodePlan`, `ExpectedEpisode`, `TitleDB`) are domain types and remain accessible through the compatibility runtime.
6. Japanese-series presentation can deterministically choose English-first or Romaji-first while stable TVDB identity remains unchanged.
7. Arbitrary Latin localisations cannot qualify as Japanese Romaji.
8. A per-series naming decision can override the global preference without changing identity.
9. Generated profiles persist explicit `series_identity` and `series_presentation` contracts.
10. Contradictory provider IDs or unsafe Japanese presentation fail the profile contract before workflow mutation.
11. Managed mutation guard blocks destinations outside Kurina Output, network destinations and source=destination operations.
12. SQLite schema v2 migrates additively to v3 and preserves existing series/episode-order state.
13. v3 stores provider/native identity separately from display/presentation fields.
14. `runtime.interactive_main()` delegates to the canonical CLI; no second main menu exists.
15. Protected `build_mkvmerge_command()`, `validate_output()` and `process_plan()` hashes remain unchanged from the validated baseline.
16. All historical v0.5/v0.6 regression suites remain green.

## Real-media acceptance

1. **Attack on Titan path boundary:** `/Manga/Shingeki no Kyojin/Attack on Titans/Saison 1/S01E01.mkv` resolves TVDB 267440 with no Bleach sibling evidence.
2. **English-first:** default presentation remains `Attack on Titan` for library stability.
3. **Romaji-first:** Settings → File Naming → Japanese series title preference → Romaji first yields `Shingeki no Kyojin` while TVDB identity stays 267440.
4. **Dragon Ball Z ambiguity:** duplicate-named audio candidates still display codec/channels/sample-rate/bit-depth/bitrate/UID/deep metadata.
5. **Closed loop:** a normal episodic remux still requires post-remux assessment and final clean gate before `REMUX SUCCESSFUL`.
6. **Recovery:** historical Samba-mangled/orphan files remain read-only in Recover.

---

# Historical regression gates

## v0.6.2.7 Latin-presentation gates

1. A TVDB result whose native name is `進撃の巨人` but English translation is `Attack on Titan` uses `Attack on Titan` for library/output presentation.
2. If English is absent, a Latin/romaji alias such as `Shingeki no Kyojin` is accepted.
3. Native-script provider identity remains available internally and does not overwrite `library_name` / `show_name`.
4. Japanese/original-script episode names are resolved by stable TVDB episode ID through the English translation endpoint and propagated across all episode orders.
5. Embedded English translation metadata avoids unnecessary network lookups.
6. Older generated profiles with Japanese library titles are healed from known Latin aliases.
7. Cached non-Latin episode titles are detected and refreshed automatically.
8. If no English/Latin title exists, metadata refresh fails closed rather than emitting non-Latin filenames.
9. Numeric series titles such as `1883` remain valid Latin-safe presentation values.
10. All v0.6.2.5 path-boundary and earlier safety regressions remain green.

## v0.6.2.5 series-identity path-boundary gates

1. `S01E01.mkv` provides no series identity; `Season 1` / `Saison 1` are skipped; the nearest meaningful show parent can resolve the series.
2. Multilingual season labels are never accepted as series names.
3. `Manga`, `Anime`, `Library` and `Collection` containers terminate folder identity ascent.
4. Parent folders contribute labels only; their descendant media is never recursively scanned.
5. A populated sibling `Bleach` tree cannot influence an Attack on Titan selection.
6. `Shingeki no Kyojin` can resolve a unique exact TheTVDB alias for `Attack on Titan`.
7. Assessment invokes configured-profile detection only on the selected subtree.
8. All v0.6.2.4 ambiguity-inspection and earlier safety regressions remain green.

## v0.6.2.4 ambiguity-inspection gates

1. Assessment ambiguity text includes codec, channels, sample rate, bit depth and Track UID when MKVToolNix exposes them.
2. Interactive candidate cards show language + technical quality rather than track name alone.
3. Optional ffprobe evidence can surface a distinct alternate title/source label such as Selecta Vision even when the MKV TrackName presented to Kurina is duplicated.
4. Direct ffprobe bitrate and Matroska BPS tags are both accepted; absence of bitrate never blocks selection.
5. Candidate inspection falls back cleanly to mkvmerge-only metadata when ffprobe is unavailable.
6. Identical candidate names trigger a warning; source example is displayed.
7. All v0.6.2.3 naming/recovery/closed-loop gates remain green.
8. Protected processing-core hashes remain unchanged.

## v0.6.2.3 naming / recovery / closed-loop gates

1. All 21 real observed Synology short aliases from the supplied Naruto / One Piece / Dragon Ball reports reproduce exactly from the historical intended filenames using Samba hash2.
2. `DARF9G~R.MKV` resolves deterministically to Dragon Ball S04E01 — Who is Fortuneteller Baba? without source media.
3. `DI1Z7Q~5.MKV` resolves deterministically to Dragon Ball S04E15 — Which Way to Papaya Island? without source media.
4. Question marks and all other Windows/SMB-reserved filename characters cannot survive canonical title/final-filename rendering.
5. A deliberately unsafe custom filename pattern is made portable at the final rendering boundary.
6. Historical Processing Logs can supply intended long-filename provenance when an old manifest is insufficient.
7. Yearful historical report containers (e.g. Sugar (2024)) remain discoverable after the yearless library-name boundary.
8. Processing manifests are mirrored persistently and remain loadable after the local output manifest is removed/moved.
9. Closed-loop naming audit can rename an unsafe local managed filename to its canonical portable form and reaches a clean second audit.
10. Closed-loop naming audit can repair an exact Samba hash2 alias from manifest provenance without original source media.
11. Unidentified managed MKVs block success instead of being guessed.
12. Final assessment gate permits explicitly accepted missing-preferred-content limitations but blocks critical/normalisation/unidentified-media issues.
13. All protected remux/validation/atomic-processing functions remain unchanged.


## v0.6.2.2 recovery gates

1. DOS/8.3-style opaque names such as `NWLMD~X.MKV` are recognised as recovery candidates.
2. A unique exact historical output-size match can propose one manifest episode; equal-size collisions across different episodes never guess.
3. Exact video-content / Track UID identity can reach CERTAIN confidence.
4. Near-tied conflicting evidence stays UNKNOWN.
5. Historical manifests are discovered above a selected season folder as well as in the current central workspace.
6. Recovery contains no rename/copy/remux/Finder-tag mutation calls.
7. The top-level CLI exposes Recover explicitly as read-only.
8. v0.6.2.1 yearless episodic library naming remains active in recovery proposals.
9. All previous v0.5/v0.6 protected-core and behavioural regressions remain green.

### Naruto real-media acceptance

- Select the old Naruto folder containing the opaque MKVs.
- Kurina should identify candidates without modifying them.
- If the old manifest still exists, unique output-size/provenance evidence should recover identities immediately where possible.
- If stronger evidence is required and surviving source media exists, allow the optional reference-folder comparison.
- Confirm every CERTAIN/HIGH proposal by playing the episode before any manual rename.
- UNKNOWN/POSSIBLE items remain untouched and reviewable.

## v0.6 automated gates

1. All v0.5.x regression gates remain green, including One Piece orders, Dragon Ball lineage/preferences, regional ES/PT intelligence, additive season safety and protected processing hashes.
2. A locally present listed episode marked future by provider scheduling is promoted into valid assessment completeness.
3. An unseen future episode remains future and is not invented as released/missing.
4. Adults-style 16-file collection (8 + 8) reaches 16/16 valid when the four stale-provider-date episodes are locally present.
5. General policy requires only original-language audio and does not penalise missing French/other optional audio or subtitles.
6. Existing Anime profiles retain Japanese-required and richer preferred audio/subtitle policy.
7. Common non-MKV source containers are discovered rather than silently ignored.
8. Movie filename parsing strips common release metadata and captures title/year.
9. TheTVDB movie metadata chooses Anime vs General policy and the correct original-language requirement.
10. Assessment report exposes active policy and provider-date override evidence.
11. Every Python module compiles; all profile JSON parses; launcher syntax and ZIP integrity pass.

## Real-media acceptance

- **Adults:** full collection should identify every locally present listed episode. Stale TVDB future dates are informational, not invalid/unexpected media. General-policy missing subtitles/French do not create NEEDS WORK by themselves.
- **Miyazaki movie:** Movie + Anime + Japanese original; Japanese audio required; canonical MKV output verified.
- **General movie:** original-language audio required; subtitles optional.
- **Anime regression:** Bleach / Naruto / Dragon Ball / One Piece behaviour remains unchanged except where v0.6 metadata/policy presentation is explicitly improved.

---

# Kurina v0.5.4.1 Test Plan

## Automated gates

1. Every Python module compiles.
2. All profile JSON parses.
3. Protected processing functions match the v0.4.4.1 behavioural snapshot.
4. One Piece `Signs (jcraw)` / `Full Subs (jcraw)` remain distinct forced/full roles.
5. Episode-order Auto/manual-selection/Streaming-order regressions remain green.
6. Metadata Library and Settings Back navigation remain valid.
7. Spanish regional name inference treats `Spanish (Latin America) [es]` as es-419 evidence and prefers plain `Spanish [es]` under the configured policy.
8. Portuguese regional name inference treats `Portuguese (Brazil) [pt]` as pt-BR evidence and prefers plain `Portuguese [pt]` under the configured policy.
9. Audio source-family normalisation groups contributor/HiFi variants of the same source while keeping Original vs Remastered separate.
10. Dragon Ball-style differing ambiguity patterns collapse into two complete source families plus partial alternatives.
11. One user choice of the complete Remastered family resolves all synthetic Dragon Ball patterns in one interaction.
12. Persistent sessions, SQLite migration and automatic post-remux output verification remain green.
13. Launcher syntax and ZIP integrity pass.

## Real-media acceptance

- Dragon Ball: preflight should surface Original FUNi and FUNi Remastered as batch-consistent sources; BLT/Harmony Gold should be secondary partial alternatives with coverage.
- Naruto: same-tag Spanish vs Spanish (Latin America) should no longer prompt when the configured regional policy can resolve it.
- Missing preferred French remains INCOMPLETE/processable and Finder grey-tag behaviour remains unchanged.
- One Piece: manual Streaming Order selection and absolute→Streaming mapping remain unchanged.
- NAS source: no automatic network media mutation.


## v0.5.4 regressions
- 2009 + 2010 FUNi Remastered variants merge into one complete semantic family when complementary.
- One family choice resolves all compatible variants across a 73-episode batch.
- Complete per-series audio family preference persists and is reused without per-file prompts.
- Saved preference can be forgotten under Settings → Series Preferences.
- Selected TVDB order season name renders as `Season 1 - Emperor Pilaf Saga`.
- Missing season-name metadata falls back to the prior `Season 01` convention.
- Protected mkvmerge command, validation and atomic processing functions remain hash-identical.


## v0.5.4.1 additive-output regressions
- Process two disjoint partial batches for the same season; the second batch reuses the existing season folder and the first batch remains present.
- A destination recorded for absolute episode A must block replacement by absolute episode B even if the SxxEyy representation collides.
- Untargeted pre-existing managed MKVs are monitored during processing; disappearance is a critical preservation failure.


## v0.6.1 movie identity regressions
- Search requests English presentation and a candidate pool wider than the old 12-result UI.
- Ponyo-style exact translated match is found/ranked even when late in the raw provider result set.
- One unique high-confidence match auto-selects without a redundant prompt.
- Same-title films with different years remain reviewable when filename year does not resolve identity.
- English translated title becomes library/display identity while provider-native title remains evidence.
- Japanese + Animation / Studio Ghibli evidence selects Anime policy even without a literal Anime genre.
- Movie report uses the shared assessment hierarchy and progressive technical evidence.
- Per-item movie exceptions are reported and the collection continues safely.


## v0.6.2 Ponyo search hotfix
- Movie search does not send `language=eng`; Japanese-original titles must remain eligible.
- Filename year is sent when available (e.g. Ponyo + 2008).
- Empty year-filtered provider results retry without year.
- Ponyo (2008), TVDB 370, remains exact-title/year auto-selection once present in candidates.


## v0.6.2 movie plausibility hotfix
- Ponyo year-filter search may return non-empty fuzzy noise; Kurina must retry title-only.
- Raw fuzzy candidates such as Pony Post / War Pony / Pit Pony must not be displayed as legitimate choices.
- Exact Ponyo (2008), TVDB 370, must win when returned by the broader retry.
- Manual TVDB Movie ID fallback remains available when no plausible candidate exists.


## v0.6.2 Series identity evidence
- Sugar (2024) filename parsing returns title Sugar and year 2024.
- 8/8 filename consensus outranks misleading Mega/Season 2 folder context.
- season_alias_rules do not identify a series.
- Season 2 + Downloads with generic filenames yields no folder identity and prompts.
- Sugar (2024)/Season 2 falls back to the Sugar parent when filenames are generic.
- Unique exact TVDB title/year result auto-resolves.

## v0.6.2.7 language-provenance regression

- A Slovak Latin title (`Útok na Titány`) must not qualify as Japanese romaji.
- `Shingeki no Kyojin` from trusted path identity remains an allowed romaji fallback.
- Explicit English (`Attack on Titan`) wins when available.
- A language-specific English endpoint that declares `slk` is rejected.
- Legacy v0.6.2.6 profiles with an unproven Latin title are repaired.
- Episode fallback ignores Slovak/French/etc. Latin translations when English is absent.
## v0.7.2 — Batch Integrity

Real-media acceptance must prove:
- a selected REVIEW episode blocks Assessment Fix before any other selected episode is prepared;
- `Batch Integrity.txt` names the blocked SxxEyy and exact reason;
- a strict source-variant blocker (for example Bleach S08E05 with only `lost108 + modif`) cannot disappear from processing history;
- if an accepted selected identity such as S03E03 is absent from managed output after processing, closed-loop verification fails and `REMUX SUCCESSFUL` is impossible;
- a successful partial-folder operation is compared only with identities selected into that operation, not full-series completeness.


## v0.8.0 — Evidence, Confidence & Resolution Foundation

### Automated / invariant coverage

- Resolved `Dragon Ball GT/01.mkv ... 64.mkv` numeric-only sources infer absolute episode numbering and map through provider metadata.
- Numeric-only files under a structural `Season 03` folder infer S03E01/S03E02 etc.
- Localised structural season labels such as `Saison 4` constrain numeric numbering correctly.
- Numeric partial batches do not need to begin at 1 or be contiguous.
- A numeric value outside the active provider map blocks that affected identity with a specific red flag and remedy; valid identities remain resolvable.
- Duplicate numeric claims in the same structural context block rather than silently selecting one.
- Existing explicit episode identity remains valid without requiring numeric-batch inference.
- Positive embedded title evidence for another configured series raises a structured blocker.
- Absence of the current show name in an embedded title does not create a false conflict.
- A unique but weak hypothesis is not automatically promoted to AUTO simply because it is the only candidate.
- Repeated structured blockers are grouped once with affected scope and an actionable `How to unblock` explanation.
- Domain/application architecture remains independent from the compatibility runtime effects boundary.
- Protected MKVToolNix command construction, validation and atomic processing hashes remain unchanged.

### Real-media acceptance — Dragon Ball GT

Using the source that previously produced 64 unidentified files:

```text
Dragon Ball GT/
  01.mkv
  02.mkv
  ...
  64.mkv
```

Expected:

1. Series remains Dragon Ball GT / TVDB 79275.
2. Kurina reports a numeric-only batch baseline of absolute numbering.
3. 01..64 receive episode identities instead of generic unidentified-file REVIEW states.
4. Provider contradictions, if any, are shown as red flags with remedies rather than opaque failure.
5. Once Episode 1 is established, existing series-baseline source review may ask for competing Dragon Ball GT English audio/subtitle editorial preferences.
6. Source remains immutable and final success still requires v0.7.2 expected-vs-actual batch integrity.

### Follow-up migration targets (not acceptance requirements for v0.8.0)

- Track role/track selection on shared Evidence/Resolution primitives.
- Structured assessment issues replacing catch-all REVIEW strings.
- Typed workflow outcome states.
- Decision persistence provenance (user choice vs inference vs heuristic/profile).
- Recovery convergence onto the shared inference vocabulary.

## v0.8.1 — Media Identity Resolution

### Acceptance contract

Media Kind is evidence, not a precondition. Remux and Assess must resolve a
Series/Movie hypothesis before routing, and the legacy `folder_looks_episodic()`
helper must not be the top-level routing gate.

### Required regressions

- `Arcadia of My Youth - Endless Orbit SSX/01.mkv ... 22.mkv` resolves local
  Media Kind = Series without requiring an existing profile.
- Numbered release names such as `... - 01 [1080p].mkv` are Series evidence when
  repeated coherently across the batch.
- A single ordinary feature file with no episodic evidence retains the Movie
  baseline.
- A heterogeneous multi-file movie collection is ASK rather than silently
  classified as Series.
- A high-confidence known Series profile remains strong Series evidence even if
  the selected episode filename itself is unusual.
- Arcadia's local title may resolve a unique TVDB candidate from combined aliases
  rather than requiring one exact provider string.
- Manual numeric TVDB IDs query Series and Movie namespaces separately.
- If the same integer exists in both namespaces there is no workflow-based
  default; explicit user choice is required.
- A Series ID entered while in Movie context is not reinterpreted as a Movie ID.
- Series search accepts a direct TVDB ID outside displayed result indices.
- Remux and Assess top-level source code routes through
  `resolve_media_kind_for_folder` and no longer checks
  `folder_looks_episodic(...)` as the Series/Movie gate.
- Package/runtime version reports 0.8.1.

### Compatibility / safety

- All historical v0.5–v0.8.0 regressions remain active.
- Protected `build_mkvmerge_command()`, `validate_output()` and `process_plan()`
  hashes must remain identical to v0.8.0.
- Domain/application layers must not import `kurina.engine.runtime`.
- Source immutability, network read-only policy and v0.7.2 batch-integrity gate
  remain unchanged.

### Real-media acceptance

Use TVDB Series 79765 / Arcadia of My Youth: Endless Orbit SSX:

1. select the same source root that v0.8.0 sent to Movie mode;
2. confirm Kurina reports a Series media-kind baseline or asks a meaningful
   Series/Movie question rather than silently entering Movie;
3. verify automatic provider matching if available;
4. if needed, enter `79765` and verify Series 79765 is explicitly shown/selected;
5. confirm Kurina never silently substitutes Movie 79765;
6. continue through normal episode mapping, track review, Remux and batch
   verification.

## v0.8.2 — Discovery & Matching Pipeline

Regression coverage must validate principles, not only one filename:

- Real Albator grammar `albator 84 E01 Multi VF VOSTFR V2` through E22 produces
  one batch grammar whose changing numeric slot is E01–E22, not 84 or V2.
- The same real Albator batch resolves Media Kind = Series / AUTO without a user
  media-type prompt and without a pre-existing profile.
- A resolved Series + 22 provider episodes maps all 22 inferred ordinals.
- Exact local/provider count agreement appears as corroborating evidence.
- A structural Season folder changes the same inferred ordinal from absolute to
  season-relative interpretation.
- An ordinal beyond provider range blocks only the affected episode identity and
  produces an explicit batch warning.
- A heterogeneous movie-year collection does not create an episode grammar.
- A lone `E01` feature filename does not by itself force Series classification.
- Explicit E01 outranks a title-adjacent invariant number such as `Albator 84`.
- Media Kind and Episode Identity both consume the shared Discovery Manifest.
- The discovery application layer contains no `subprocess`, `input()` or
  `print()` effects.
- Historical v0.5–v0.8.1 regressions remain green.
- Protected processing functions remain source-identical to the uploaded v0.8.1
  baseline.

## v0.8.3 first milestone regressions

Run `python -m pytest tests/test_v083.py`, the complete suite and
`bash scripts/release.sh --check`. The new fixtures are synthetic filenames,
empty directory entries and local provider doubles.

| Selection | Expected evidence |
|---|---|
| Saint Seiya Hades | 31 selected and resolved, 13 in S04, 12 in S05, 6 in S06 |
| Ghost in the Shell | Clean title, 10/10 despite untranslated Special, only E05 affected if its title is missing |
| Cyberpunk Edgerunners | Clean alias, S02E01–10 in all three profile modes |
| Albator 84 and DBGT | 22 marked ordinals and 64 numeric absolute identities |
| Mixed and partial | Reversal invariant, multiple grammars per season, unexplained files retained |
| Contradictions | Duplicate releases, incompatible explicit evidence and conflicting absolute claims scoped to affected files |
| Provider | Legacy cache, absent alias, missing season title, selected versus optional orders, competing identities |
| Negative controls | Movie sequels, changing technical tokens and years, bonus material and release labels |

At the 3A–3C checkpoint, original-media and live-provider acceptance were outstanding. Track semantics,
regional choices, title-prefix safety and original-selection verification require
separate regression gates in 3D–3H.

## v0.8.3 semantic track matrix, 3D–3F checkpointed

Run `python -m pytest tests/test_track_resolution.py` and the full release
check. All inputs are synthetic Matroska metadata. Density probes are mocked.

| Case | Expected outcome |
|---|---|
| Hades VOSTFR and undeclared ASS | Block until confirmation. A cohort decision retains 13 matching streams with varying IDs. The command keeps ASS and permits attachments. |
| Cyberpunk regional pair | Spain preference selects explicitly tagged SPA over SPA-LA across ten plans. Generic SPA remains uncertain. |
| Portuguese | Distinguish pt-PT from pt-BR by tag or specific title. |
| Roles | Separate commentary, description, SDH, forced, songs/signs and dialogue. Respect explicit flags and density. |
| Uncertain evidence | Review conflicts and unknown streams. Cancel preserves the blocker. Explicit exclusion cannot remove required roles. |
| Choices | Show partial coverage and lower ranks. Keep both when permitted. Resolve by signature under varying order, ID, season and release. |
| Kurina.db | Require confirmation and reject changed candidate sets. Family alone cannot settle different regions. |

Real-media remux, actual font attachment verification and native macOS
interaction are separate from synthetic regression coverage.

## 3G–3H synthetic regression matrix

Run `python -m pytest tests/test_selection_integrity.py` with the earlier
identity and track suites. The output probes use synthetic metadata.

- Saint Seiya S04E02 retains the titled season folder and uses Lamentation
  Triad. Check punctuation, cache stability, generic folders, partial matches,
  legitimate colon and hyphen titles and final filename sanitisation.
- Verify 13 + 12 + 6 selected episodes. Compare 31 verified, 30 verified with
  one authorised exclusion, 30 with one unresolved and 13 successful Fix
  operations with 18 unidentified files. Only the first two can complete.
- Confirm 13 unknown ASS tracks block success until a scoped French full
  decision preserves each stream in the command. Test a filled role,
  commentary policy, an explicit exclusion and genuinely absent preferences.
- Check ten Ghost in the Shell selections with an untranslated Special and
  then a missing selected title. Check ten Cyberpunk pairs with explicit
  Spanish regions and ask when the region remains uncertain.
- Reverse discovery and track order. Reject lost tracks, duplicate claims,
  missing attachments, codec drift and failed readback of compliant media.

Before release, verify actual streams, attachments, playback, managed
destinations and Assessment Fix on representative media and native macOS.

Final v0.8.3 passed 384 automated tests and native macOS acceptance for Omega, Lost Canvas and naming. Follow the [real-media guide](ACCEPTANCE%20v0.8.3.md).

RC2 adds 24 synthetic tests in tests/test_rc2.py. Cover Chapter offsets,
insufficient provider context, Yomi ASS, both Assessment handoffs, standalone
baseline review, changed candidates, session isolation, scope validation,
stream labels and six persisted outcomes. Media and provider I/O are simulated.

## Episode order regression

Run `python -m pytest tests/test_episode_order.py`. Exercise 114 synthetic files grouped 15/16/10/32/25/16 against multiple provider splits. Check positions 99 and 100 across a boundary, full ledger coverage, canonical output readback and original provenance. Retain literal, absolute and collection-local controls. Exercise partial title anchors, missing files, gaps, duplicates, specials, conflicting provider orders, refusal, changed evidence and a changed plan before writing. Synthetic readback does not establish native media acceptance.

## Scoped release numbering

Run `python -m pytest tests/test_scoped_order.py`. Use a valid 100-episode series prefix as a false-positive control. Verify both embedded and canonical Omega groups through the 51/52 boundary, a different provider split, Lost Canvas resets and canonical 7/8. Check partial ranges, gaps, duplicates, explicit and structural specials, conflicting titles, unavailable IDs, ambiguous labels and changed confirmation context. Retain the original 114-file release, Hades, DBGT and explicit S02 controls.

## Canonical episode filenames

Run `python -m pytest tests/test_structural_prefix.py`. Check Omega parts 1 and 2, Lost Canvas and Hades through generation, assessment and the managed naming audit. Require COMPLIANT for each canonical name and NEEDS_NORMALISATION with the exact canonical destination for each redundant name. Keep generic folders, lexical overlaps, empty suffixes, provider records and identities unchanged.

## Provider window controls

Run `python -m pytest tests/test_provider_windows.py`. Check generic and absent labels, a partial label, 97 mapped episodes through synthetic readback, duplicate candidate spans, canonical-folder and title tie breaks, different group counts, season resets, specials exclusion, holes and unanchored subsets. Verify refusal and confirmation reuse. A valid whole-series prefix or exact count alone must never authorise a scoped mapping.
