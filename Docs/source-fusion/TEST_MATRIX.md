# Source Fusion test matrix

## Recorded read-only evidence

Historical acceptance outcomes survive in the prototypes’ `REAL_WORLD_CALIBRATION.md`
records and the [Master Specification](../MASTER_SPECIFICATION.md) §§12 and 15.
**Scanner 0.1.8 remains the canonical behavioural baseline.** The measurements
span several versions. Original media pairs and complete machine-readable scanner
reports are unavailable, so individual values cannot all be traced to independent
0.1.8 runs. Synthetic regressions validate selected integrated behaviours without
reproducing those real-media runs. The figures below are observations, not thresholds.

### Bleach 122 — silent audio overrun

The 0.1.3 calibration record reports the 0.1.2 comparison of Judas (Base) and
Monkey D. Lulu (Donor). Video was SAFE with 98.71% confident coverage, slope
1.000000000, 0 ms offset and zero discontinuities. French AC-3 extended
approximately 4.975 s beyond the Base endpoint. The entire overrun was silent,
so the audio boundary was independently SAFE.

### Bleach 215 — canonical negative control

With approximately 0.14% confident coverage, 0.1.4 correctly classified the
video as INCOMPATIBLE but incorrectly reported downstream audio as SAFE and
displayed invalid timing metrics. Version 0.1.5 documented the failure and
introduced the timeline-established gate. No corrected run report survives.

Insufficient visual correspondence must block downstream timing conclusions.
The timing model, boundary mapping and discontinuity count are unavailable
(N/A). Reporting zero would imply a measurement. Neither audio nor subtitles
can inherit a safe timing verdict.

### Bleach 221 — canonical complex stress fixture

The 0.1.6 notes record observations from 0.1.5. Later records carry forward
the 0.1.6 measurements for the Ryūjin Remaster Base (absolute 221) and alternate
Donor (S12E09). The 0.1.8 baseline consolidates the case. The Master Specification
records the final identity score and major structural count.

- **17 raw coarse offset steps** appeared in the initial alignment.
- **16 drift-normalised residual changes** remained in the 0.1.7 series.
- **4 major local structural changes** were identified at the 0.1.8 baseline.

Visual identity reached 86% (`STRONG_MATCH`, `SAME_EPISODE_LIKELY`) despite
only 47.99% confident coverage. The shared core was `STRONG_PARTIAL_CORE_MATCH`
with `PROMISING_BUT_COMPLEX` potential. Persistent discontinuities kept audio
and subtitles in REVIEW. No automatic fusion or piecewise repair occurred.

### City Hunter 001 — independent track evidence

The 0.1.3 notes record the 0.1.2 comparison of the French library Base and
sxales BDRip Donor. Video was SAFE with slope 0.999970642, intercept −44.5 ms,
residual P90 48.5 ms and zero discontinuities. The Japanese FLAC endpoint was
missing from metadata, leaving its audio boundary UNKNOWN.

The 0.1.4 notes record the 0.1.3 findings. English and Czech ASS tracks were
structurally SAFE to transplant with required fonts available. The packet scan
recovered the FLAC endpoint but replaced the known 00:00 start with the first
packet in the tail scan, producing a false duration of about 01:30. The
surviving evidence does not establish that every track was safe.

### Semantic subtitle analyser v0.2.2

Bleach episodes 1, 12 and 13 passed 19/19 historical grouping and reporting
regressions. English provided stronger Secondary/Concurrent evidence and French
stronger Special evidence. Cross-language Special promotion was validated on
this material.

## Integrated Phase 1 regression coverage

Run `python3 -m unittest discover -s tests/source_fusion` from the repository root.
The normal Kurina suite also discovers these tests.

- `test_timeline.py` uses constructed visual evidence for identity conflicts,
  timing fits, weak coverage, static and unrelated content, and boundary failures.
  A partial core with four synthetic jumps produces strong identity and blocked
  timing. This is a behavioural analogue of Bleach 221.
- `test_video.py` uses FFmpeg-generated temporary video for repeated scans,
  match, offset, drift, cuts, decode failure and input/output checks. Generated
  video tests skip when FFmpeg is unavailable.

Neither suite reproduces private historical runs. Keep full-media acceptance
inputs under ignored `local-fixtures/`. City Hunter font and subtitle checks
remain outside Phase 1.

## Promotion gates still to demonstrate

The following are acceptance criteria from §§12 and 15. Section 17 leaves
the exact evidence for first-write approval open.

| Scope | Required demonstration |
|---|---|
| Isolation | Validate timing and semantic analysis independently. Preserve normal remux regression results and immutable inputs. |
| Pairing and timing | Pair episodes before track or timeline analysis. Use distributed video evidence. Reproduce the unsafe outcomes above even when identity is strong. |
| Corrections | Admit only SAFE or AUTO-FIXABLE relationships. Demonstrate and record deterministic offset and linear drift corrections under the [timing gates](SPECIFICATION.md). Withhold uncertain or discontinuous imports. Never auto-cut audio. |
| First write | Use one episode. Retain Base video, good equivalent tracks, chapters and tags. Add only approved missing Donor tracks and required fonts. Remux once to a new local MKV with a provenance manifest. |
| Output verification | Validate the container, final track map, language and flags, attachments and timing. Report origin, correction parameters and validation evidence for every import. Verify originals are unchanged. |
| ASS rewriting | Before enabling semantic rewriting, demonstrate lossless preservation of timing, layers, overrides, fonts and rendering under KRN.* organisation. Validate before universal restyling. |
| Batch promotion | First validate single-episode writing. Then demonstrate full preflight, missing-source handling, terminal states and output identity reconciliation. No silent omissions or false success. |

Automatic piecewise repair requires separately specified quality gates and
independent validation. Promotion to validated main requires explicit approval.

## Integrated Phase 2 checks

`test_semantics.py` uses invented ASS fragments. The optional checks below
require the ignored `local-fixtures/source-fusion/Subtitle_Fixtures/` directory.
Run them separately from public CI.

```bash
python -m unittest discover -s tests/source_fusion -p acceptance_semantics.py
```

The recovered set contains 11 tracks and 46,716 Dialogue records. Every original
record was retained once, repeated analyses agreed and input bytes matched the
archive after inspection. H/M/R count high-confidence, medium-confidence and
review **moments** after grouping. Counts are observations on this set.

| Bleach | ASS file | Records | Track role | H / M / R |
|---|---|---:|---|---|
| 01 | English Forced.ass | 5030 | SIGNS / SONGS | 4695 / 1 / 242 |
| 01 | English Full.ass | 5331 | FULL | 4701 / 296 / 242 |
| 01 | French Full.ass | 5249 | FULL | 4661 / 278 / 242 |
| 12 | English Forced.ass | 4879 | SIGNS / SONGS | 4735 / 0 / 144 |
| 12 | English Full.ass | 5160 | FULL | 4739 / 277 / 144 |
| 12 | French Forced.ass | 226 | DIALOGUE-ONLY | 4 / 222 / 0 |
| 12 | French Full.ass | 5106 | FULL | 4645 / 223 / 238 |
| 13 | English Forced.ass | 4885 | SIGNS / SONGS | 4637 / 0 / 242 |
| 13 | English Full.ass | 5268 | FULL | 4651 / 369 / 242 |
| 13 | French Forced.ass | 337 | DIALOGUE-ONLY | 9 / 328 / 0 |
| 13 | French Full.ass | 5245 | FULL | 4667 / 318 / 238 |

Of 1,974 review moments, 1,440 were zero-duration records and 534 lacked
sufficient song-region or layer evidence.

### Comparison with the historical record

The archived 0.2.2 result summary lists 12 coverage statements for 19 checks.
It contains neither a numbered assertion list nor the executable suite.
The recovered standalone files lack original container metadata and historical
checksums. For a comparison run of the archived semantic functions, track
labels and languages came from the supplied filenames and the last event end
approximated duration. The original MKV report run was not repeated.

- **01** — Distinct simultaneous signs survived. Two aligned English calls
  gained Special from French. The English companion remained SIGNS / SONGS.
- **12** — French Forced contained dialogue only. The translator note stayed
  Extra / Info-Translation while the three other English Full cues sharing
  its top style were Secondary.
- **13** — Ordinary explanatory speech stayed Primary. Seven jittered sign
  records formed one object. French evidence promoted 13 English calls,
  including all nine named examples in the archive. Nearby introductions
  remained unpromoted. English Full ranked first for Secondary and French
  Full for Special. English Full exhibited all ten canonical roles.

The comparison agreed on all whole-track labels and English Special transfer
counts. Grouping differs. Phase 2 retains individual lyric fragments instead
of summarising three layers per song. On episode 01 English Full it reported
60 Extra objects versus 62 in the prototype. Two animated entrances connect
to their stationary labels at the movement endpoints. French Full has 17 Extras,
including three layered captions containing nine original rendering records.
Primary counts differ because separately timed repeated speech stays separate
on English Full (287 vs 286 for 01, 275 vs 273 for 12, 369 vs 360 for 13).
Matching selected behaviours does not establish exact grouping, visual ranking
scores, or equality with the original 19 assertions. No output was generated.

## Phase 3A no-op preservation

Run `python -m unittest discover -s tests/source_fusion -p acceptance_ass_document.py`
with the ignored corpus. All 11 UTF-8 files without BOM reconstructed exactly
in memory, including three CRLF files and eight LF files. All end in a newline.
Physical record order, section headers, source bytes and Phase 2 Dialogue
associations matched. All 190 style declarations and 46,716 Dialogue records
(including 1,440 zero-duration records) plus 873 Comment records were accounted
for. All event style references resolved.

Five empty clip overrides were retained with diagnostics in Bleach 01.
English Forced lines 243–244, English Full lines 537–538 and French Full
line 3983 (vector drawing) remain unresolved for future transformation.
These checks establish preservation only. Writable canonicalisation and
rendering equivalence remain unvalidated.

## Phase 3B planning evidence

Run `python -m unittest discover -s tests/source_fusion -p acceptance_canonical_plan.py`.
The harness reuses the Phase 3A manifest, checks source hashes and repeats
planning with episode-wide evidence. Across 11 documents, 44,737 Dialogue
records were eligible, 1,974 required review and five empty clips were blocked.
All 873 comments stayed unchanged. The 102 document-local aliases covered
ten roles and 35 distinct mapped visual digests. No namespace collision or
unresolved reset was observed. These totals describe this corpus only.

Episode 01 covers progressive graphics, clinic signs, layered French captions
and six song layers. Episode 12 separates Secondary and Extra on one style.
Episode 13 separates introductions from all 13 English Special transfers
and preserves seven jitter components. Synthetic checks exercise collisions,
missing references, resets and unsupported declarations. No ASS was transformed.

## Phase 3C candidate structure

Run `python -m unittest discover -s tests/source_fusion -p acceptance_canonical_transform.py`.
All 11 historical candidates reparsed and replayed byte-identically in memory.
They added 102 cloned declarations and changed 44,737 eligible Style references.
The 1,974 review records, five blocked empty clips and 873 Comment events
remained byte-identical. Source hashes and fixture directory inventory matched.

Checks cover the episode 01 graphics, song layers and French caption components,
episode 12 shared Secondary/Extra style and episode 13 introductions, 13 Special
transfers and seven jitter components. Synthetic cases exercise reordered fields,
UTF-8 and BOM-marked UTF-16, mixed terminators, resets, stale plans, collisions
and tampering. These results establish neither rendered nor font equivalence.

## Phase 3D sampled rendering

F3.1 uses the same temporary ASS input for host rendering, F2 and F3.
Linux FFmpeg 7.1.5 with libass and fontconfig retains the F3 results below.
Linux FFmpeg 9.1 with libass accepts both stdin and file inputs. Without
the subtitles filter, both fail with exit 8 in the 9.1 control build.
`test_renderer_input.py` covers private byte-exact input, cleanup, unusual
paths, capability checks and failure diagnostics.

On the user's Mac, standard Homebrew FFmpeg 9.1 lacked libass and the
`subtitles` filter, causing exit 8. Homebrew ffmpeg-full 9.1_1 restored
rendering. The adapter checks PATH and then installed ffmpeg-full under
/opt/homebrew and /usr/local on macOS. With libass 0.17.5, CoreText was
active despite compiled fontconfig support. All 11 host comparisons had
96/96 exact pairs each (1,056/1,056 total) and covered 102/102 aliases.

F2 was deterministic but UNVERIFIED with HOST_CONTAMINATION_POSSIBLE and
UNRESOLVED synthesis. F3 returned BLOCKED (Unverified font provider).
Private acceptance skips only the controlled assertions for recognised
CoreText after checking the evidence, including independent F3 host
pixels, samples and aliases. Unknown or mixed providers, renderer errors,
changed assets and failed fontconfig isolation or traces fail acceptance.
Linux/fontconfig remains the authority for controlled F2/F3 evidence.
Historical authored equivalence remains UNVERIFIED and ASS publication remained blocked at that checkpoint.

Public tests cover deterministic sampling and RGB metrics. Optional integration
controls require FFmpeg/libass and a locally verifiable DejaVu Sans face.
Japanese-script coverage additionally uses Noto Sans CJK JP. Missing tools or
test fonts produce explicit skips. Font size, colour, alignment and margin
mutations must produce detectable differences.

Run `python -m unittest discover -s tests/source_fusion -p acceptance_render_validation.py`
for the explicit 11-track corpus. The harness reports per-document hashes,
font evidence, sample results and alias coverage. Renderer failure or a pixel
difference fails the check. Incomplete font evidence reports a skipped
equivalence assertion after collecting observations.

On Linux x86-64 with FFmpeg 7.1.5, libass 0.17.3 and fontconfig 2.15.0,
all 1,056 sampled pairs were exactly equal (96 per document). All 102
document-local aliases had active-event coverage. Sampling included progressive
and interleaved signs, layered captions, OP/ED animation, shared dialogue
styles, named calls and jitter. Libass completed samples at all five unchanged
empty clips, including the French vector drawing. Parser tolerance does not
establish intended clipping. Those records remain blocked in the mapping plan.

All 11 documents required substitution or fallback. Their local selection
traces agreed, but original font attachments were unavailable. Historical
rendering remains UNVERIFIED. Native karaoke and reset syntax are exercised
separately by synthetic controls. No publication or remux is involved.

### Phase 3D-F1 — private font authority

Synthetic SFNT tables exercise family aliases, collections, binary conflicts,
provenance scope, Unicode mappings and variable faces. ASS cases cover
declarations, resets, vertical requests, inline changes and style flags.

Run `python -m unittest discover -s tests/source_fusion -p acceptance_font_authority.py`
against the Phase 3A manifest. The 11 recovered documents contain 22 distinct
declared names plus 68 inline requests for `international playboy`, giving
23 names. Verify hashes before and after. The harness reports private assets
under optional `local-fixtures/source-fusion/Font_Authority/`. Passing the
inventory alone verifies requirements and immutability only.

The optional Bleach_12 bundle supplies identification JSON, source and
attachment SHA-256 lists, attachments and four extracted subtitles. The
private helper trusts the supplied extraction association with the source
hash. It cannot independently verify an absent MKV. It checks attachment
metadata, recovered bytes and exact ordered Style, Dialogue and
Comment streams separately. Three pairs move an intact trailing Comment
block before Dialogue. Combined event order differs in these pairs. Reject
interleaving, within-stream reordering and any record addition or loss.
Different line endings are permitted. Multiple distinct attachment UIDs for a
single binary face remain AMBIGUOUS at the attachment level.
The original ASS bytes remain subject to Phase 3A preservation checks.
Only unique requested faces qualify for container authority. A broad font
pack may include unrelated attachments or competing faces. Presence alone
proves neither use nor release origin. No authority transfers to other episodes
or establishes visual equivalence.

### Phase 3D-F2 — renderer selection diagnostics

Run `python -m unittest discover -s tests/source_fusion -p acceptance_font_selection.py`
with FFmpeg/libass, fontconfig and the private Bleach_12 bundle. The three
recovered packs have identical binary multisets. The harness verifies the
Bleach 12 extraction and probes its bytes without extending track provenance.
Each case runs three times with SHA-based filenames and again with attachment
order prefixes. Additional runs omit each olivier copy separately and remove
the two Candara Light faces. Host leakage or unknown provider precludes a
verified observation. Synthetic unit tests use simulated logs and metrics.

On Linux with FFmpeg 7.1.5 and libass 0.17.3, Qlassik Bold and Raleigh LT Std
selected the 700 and 600 faces at 400. Baar108 and Jester108 retained their
regular faces under styling. Candara at 400 selected the Light variants,
changing to the regular variants when Light was removed. Both olivier copies
gave identical inputs and frames. Missing Helvetica and Haettenschweiler
selected XP Ziba in this private configuration. These observations apply
only to the tested pack, text and renderer. Historical equivalence remains
UNVERIFIED.

### Phase 3D-F3 — controlled historical comparison

Run `python -m unittest discover -s tests/source_fusion -p acceptance_controlled_render.py`
with all three extracted bundles under the ignored Font_Authority directory
or a temporary parent specified by KURINA_FONT_ROOT. Each Bleach_01, Bleach_12
and Bleach_13 directory must contain its own identification and checksum
records, attachments and extracted subtitles. Each associated document uses
its episode's verified pack. The related Bleach 01 French Full revision has
no track association. Keep all private evidence and diagnostic logs out of Git.

The Linux fontconfig run compared 96 pairs per document. All 1,056 pairs and
all 11 ordered trace pairs matched with 102/102 alias timestamps covered.
Bleach 12 and 13 English tracks had no observed fallback. Both Bleach 01
English tracks substituted XP Ziba for Tin Doghouse and lacked U+2B1B.
Bleach 12 and 13 French Forced substituted XP Ziba for Helvetica and French
Full for Haettenschweiler. Bleach 01 French Full remained provenance-unverified.
These are observed outcomes. The private F3 regression checks coverage and the 4/6/1 verdict split.

Negative controls change the candidate family, bold, italic, size, colour,
alignment and margin. Additional checks reject missing or modified assets,
host faces, face-index changes, mismatched fallback, partial traces and lost
alias coverage. Real mutation controls require FFmpeg, fontconfig-backed
libass and an existing DejaVu Sans test face.

### Phase 3E — readiness of an exact in-memory candidate

`test_publication.py` exercises a synthetic positive control and adversarial
changes to the source, candidate, peer set, semantic result, plan, schema,
receipt, render samples, trace batches, provider, faces and attachment pins.
Byte edits include dialogue, timing, order, unresolved events, comments,
alias capture, missing references, visual fields, BOM, encoding and line
endings. A separate control denies filesystem access, subprocesses, logging
and calls to the three protected remux functions. Existing runtime hash
guards remain in `tests/test_v05.py`.

Run `python -m unittest discover -s tests/source_fusion -p acceptance_publication.py`
on Linux/fontconfig using the F3 corpus and pack layout above. The harness
collects fresh host and controlled observations with the established private
validators, then checks the unchanged source against the pinned bundle.
Only the upstream validators use private ephemeral renderer inputs. The gate
does no I/O. Inventory snapshots guard the fixtures. The report stays local.

### Phase 3E-R1 — duplicate attachment evidence

`test_rendering_identity.py` covers identical copies, three UIDs, conflicting
metadata and cmap data, different binaries sharing names, collection indices,
wrong episode or track pins, trace divergence, absent selections, fallback,
missing glyphs, unknown authority, v1 receipt rejection and read-only replay.
The private harness above compares the duplicate bytes inside each relevant
pack and checks the new verdicts independently of the checkpoint baseline.

| Episode | Track | Aliases | F1 within recovered pack | F3 | 3E | 3E-R1 | 3E-R2 | 3E-R3 |
|---|---|---:|---|---|---|---| --- | --- |
| 01 | English Forced | 11 | AMBIGUOUS | Fallback, unresolved glyph | REVIEW | REVIEW | REVIEW | REVIEW |
| 01 | English Full | 15 | AMBIGUOUS | Fallback, unresolved glyph | REVIEW | REVIEW | REVIEW | REVIEW |
| 01 | French Full | 15 | PARTIAL | Provenance unverified | REVIEW | REVIEW | REVIEW | REVIEW |
| 12 | English Forced | 7 | AMBIGUOUS | Controlled equivalent | REVIEW | READY | READY | READY |
| 12 | English Full | 10 | AMBIGUOUS | Controlled equivalent | REVIEW | READY | READY | READY |
| 12 | French Forced | 2 | UNKNOWN | Fallback | REVIEW | REVIEW | REVIEW | READY |
| 12 | French Full | 10 | AMBIGUOUS | Fallback | REVIEW | REVIEW | READY | READY |
| 13 | English Forced | 7 | AMBIGUOUS | Controlled equivalent | REVIEW | READY | READY | READY |
| 13 | English Full | 10 | AMBIGUOUS | Controlled equivalent | REVIEW | READY | READY | READY |
| 13 | French Forced | 2 | UNKNOWN | Fallback | REVIEW | REVIEW | REVIEW | READY |
| 13 | French Full | 13 | AMBIGUOUS | Fallback | REVIEW | REVIEW | READY | READY |

Each document requires 96 exact pairs in each environment, full alias
coverage, matching controlled traces and a current receipt. The four clean
F3 observations change solely because the episode-local olivier copies
have identical bytes, metadata and coverage and F3 selects the same face
at index zero. Their UIDs remain distinct. The same finding does not clear
fallback or missing glyphs elsewhere. The episode 01 English tracks also have multiple plausible Candara
faces. The episode 01 French Full revision lacks a verified local track.
F2 probes describe renderer choices and cannot select an authoritative UID.
The private matrix fixes the corpus expectations. Production has no episode
names or corpus totals. Historical authored equivalence remains UNVERIFIED.

The checkpoint had 11 REVIEW. R1 has 4 READY and 7 REVIEW. Both have zero
BLOCKED, STALE_EVIDENCE and UNSUPPORTED in this corpus. No ASS writer was enabled at that checkpoint.

### Phase 3E-R2 — controlled fallback

Run `acceptance_publication.py` with fresh current receipts and no R3 listing before and after
adding an independent isolated F3 repeat. Without the repeat the R1
baseline holds. Both fontconfig runs agree across all 11 documents,
1,056 exact pairs and 102 aliases per run. R2 yields six READY, five
REVIEW and zero BLOCKED, STALE_EVIDENCE or UNSUPPORTED.

- Only French Full in episodes 12 and 13 changes. Haettenschweiler
  (400, upright) consistently selects XP Ziba face 0. R1 resolves the
  separate olivier duplicate issue for the transformation claim.
- French Forced in both episodes requests Helvetica (700, upright and
  italic). XP Ziba face 0 repeats exactly. UNKNOWN still requires REVIEW.
- Episode 01 English retains Tin Doghouse substitution, unresolved U+2B1B
  and Candara ambiguity. French Full still lacks track provenance.

`test_fallback.py` exercises isolated substitution with and without
duplicates, independent review reasons, host contamination, inconsistent
requests, traces, asset pins, scopes, pixels, coverage, repeat changes,
obsolete receipts and read-only replay. F1 and F3 remain unchanged.
Historical authored-font equivalence remains UNVERIFIED. ASS writer BLOCKED at this checkpoint.

### Phase 3E-R3 — confirmed absence

`acceptance_publication.py` compares the same validation evidence at
three levels using fresh v4 receipts. The R1 and R2 controls retain four
and six READY respectively. Adding the complete identification and
checksum listing for each 166-attachment pack yields eight READY and
three REVIEW. All other verdict counts are zero.

Only French Forced in episodes 12 and 13 changes. F1 remains UNKNOWN.
Both Helvetica 700 requests (upright and italic) are MISSING. Helvetica
Neue is a distinct family. The controlled XP Ziba substitutions cover both
variants without changing either request. Episode 01 retains all prior
review reasons, including the French Full track association gap.

`test_unknown_authority.py` checks missing or incomplete listings, scope,
metadata and alias conflicts, request and renderer changes, independent
review reasons, stale v3 receipts and read-only replay. This evidence
covers sampled transformation preservation only. Historical authored-font
equivalence remains UNVERIFIED. ASS writer BLOCKED at this checkpoint.

### Phase 3E-R4 — Bleach 01 English

Run private `acceptance_glyphs.py` with the same font root as F3, alongside
`acceptance_publication.py`. The R3 column above remains the R4 result.
No diagnostic subset contributes to a readiness receipt.

- Complete pack probes select Candara Light and Light Italic for weight 400.
  Omitting those two faces in private diagnostic runs selects regular and
  italic Candara and changes the pixels in both probes.
- All 41 Sign events per document contain one U+2B1B as their only visible
  character from 239260 to 241920 ms (exclusive end). Forced lines 162–202
  map to 173–213. Full lines 191–231 map to 206–246. Tin Doghouse is absent.
  XP Ziba face 0 lacks the character. The subsequent glyph search fails.
- Isolate each layer in memory at 239261, 240590 and 241919 ms, plus 239925
  and 241255 ms for Forced. Both runs give 328 exact source/candidate pairs
  per run with matching traces. The layers produce visible pixels identical
  to an unsupported U+10FFFD control. The final glyph index remains unknown.
- Synthetic `test_glyph_review.py` covers distinct and unstable choices,
  inventory gaps, missing glyphs alone or alongside ambiguity, asymmetric
  traces, selection and pixel changes, and host-only evidence.

F1 remains AMBIGUOUS for these tracks. Historical authored appearance is
UNVERIFIED. ASS writer BLOCKED at this checkpoint.

### Phase 3E-R5 — Bleach 01 French Full revision comparison

Run private `acceptance_revision.py` with the F3 font root. Compare the
fixture against the supplied French Full extraction, separately from
historical source-to-candidate validation. The R3/R4 readiness matrix holds.

| Evidence | Historical fixture → recovered track 5 |
|---|---|
| Script Info | All 14 fields identical. Aegisub generator comment differs. |
| Styles | 16 shared definitions identical in all fields. Only the fixture has Default 2. |
| Dialogue | 5,249 → 5,250. Pair unique full records first, then unique residuals excluding Style or End. Never guess duplicate pairings. |
| Matches | 4,948 exact, 284 style-reference changes, 17 end-time changes, one added Pseudo event. All historical Text fields including overrides survive. |
| Effects | Seven OP Kanji, six ED Kanji and four ED Romanji zero-duration records become positive-duration records. |
| Comments | Same 99 records in a different permutation. |
| Font requests | Both use 12 family names. Jester108 weight 400 upright and italic requests disappear. The recovered revision uses bold variants for these lines. |

Default 2 and Default differ in bold, outline, shadow and all three margins.
Under the same isolated pack, all 284 affected midpoints differ. Switching
only the style references in memory reproduces the recovered pixels at
all 284. At the 17 extended effect midpoints and the Pseudo midpoint,
omitting those recovered events reproduces historical pixels. Shared-content
controls match at 2000, 118000, 144000 and 1287850 ms. Reversing only
Comment records changes none of the 306 sampled frames. This targeted
sample is not a whole-episode similarity estimate.

Synthetic tests cover exact association, systematic changes, ambiguous
alignment, retiming, rewritten content, overrides, unrelated comments,
font changes, foreign scope, stale identities and read-only evaluation.
Historical authored-font equivalence remains UNVERIFIED. ASS writer BLOCKED at this checkpoint.

### Phase 3F — guarded single-file publication

Run `test_publish.py` with ordinary regression tests. Exercise real temporary
directories and synthetic Phase 3E assessments. Check direct byte equality
including UTF-8 BOM, non-ASCII opaque content, CRLF and absent final newline.
Cover every non-READY state, stale snapshots, changed inputs, unsafe paths,
permissions, short writes, interruption, sync errors, checksum failures,
staging replacement and directory swaps. Inject a competing file or symlink
at installation and race four publishers. Exactly one publisher can succeed.
Post-install failures require explicit recovery without deleting a competing
file. Check isolation from transformation, subprocesses and remux functions.

Private `acceptance_publication.py` uses each current v4 assessment and
an independently retained receipt. Publish only to a fresh temporary
directory for each document. The R3–R5 matrix above remains authoritative.

| Corpus | Expected execution |
|---|---|
| Bleach 12 and 13, English and French Forced and Full | 8 PUBLISHED, exact candidate bytes and digest, distinct source identity |
| Bleach 01 English Forced, English Full and French Full | 3 REFUSED, empty destination directories |

Verify source and pack snapshots, no sidecars or staging remnants and removal
of each temporary directory. Historical authored-font equivalence remains
UNVERIFIED. This exercise provides no MKV, CLI or stable remux integration.

### Phase 3F.1 native filesystem and controlled evidence

Run `python -m unittest discover -s tests/source_fusion -p acceptance_publication.py -v`.
The historical table above applies to Linux/fontconfig. On CoreText require
all 11 host comparisons, 11 provider-specific UNSUPPORTED assessments and
11 refusals without output before skipping the controlled historical assertions.
Unknown or inconsistent providers and unexpected errors must fail.

On both providers the same command independently runs the synthetic writer
suite against temporary native files. It checks exact bytes and digests,
source and link collisions, descriptor-relative staging, no-clobber races,
fsync and cleanup. Passing this suite or skipping controlled isolation gives
no new historical readiness or authored-font evidence.

### Phase 3G — single-document orchestration

Run `test_orchestrator.py` on both providers. Synthetic assessments exercise
both modes for all five verdicts, deterministic reports, exact candidate
identity at the gate and writer, stale inputs, invalid receipts, source
changes, destination collisions, real writer failure and post-install
recovery. Check that dry runs and non-READY requests never call the writer.

The Phase 3F.1 command also exercises orchestration independently of direct
writer checks. On Linux/fontconfig require 11 dry runs with zero attempts,
eight eligible documents and three Bleach 01 reviews. In separate temporary
directories require eight byte-exact installations and three reviews with
zero writer calls. Check source and evidence snapshots and directory cleanup.
On CoreText verify UNSUPPORTED in both modes with no orchestrated write
before the controlled historical skip. The independent native synthetic
suite remains required. A provider skip establishes no historical authority.

### Phase 3H — manual CLI

Run `python -m pytest tests/source_fusion/test_cli.py` on both platforms.
Exercise the module entry point, one request and gate evaluation, prior
trusted synthetic evidence, all verdicts and exit codes, JSON and human
privacy, explicit publication, link and collision refusal, source swaps,
recovery, invalid bundles and independent digest checks. Verify ordinary
startup, menu isolation and absence of shell and remux calls.

The Phase 3F.1 publication command also passes each Phase 3G evidence set
and its retained receipt through a temporary private JSON transport. Pin
the bytes before writing the transport. On Linux/fontconfig expect 11 CLI
dry runs with no writer calls, then 8 byte-exact temporary publications
and 3 pre-writer REVIEW refusals. Check directory cleanup and immutable
source, evidence and font inventories. On CoreText require UNSUPPORTED
for fresh controlled inputs in both modes before the historical capability
skip. Independent synthetic CLI and native writer tests remain required.

### Phase 3I — evidence collection

Run `python -m pytest tests/source_fusion/test_collector.py`. Check standalone
collection, provider capabilities, explicit association and related revisions,
inventory and duplicate provenance, stale inputs, cross-process determinism,
bounded stdin rendering, no ASS staging, private JSON installation, races,
pin verification and Phase 3H consumption. The real controlled test requires
FFmpeg with libass, fontconfig and the DejaVu Sans control font.

Run `python -m unittest discover -s tests/source_fusion -p acceptance_collector.py`
with the same historical subtitle fixtures and KURINA_FONT_ROOT as Phase 3F.
Use real directories without symlink components. Supply the existing peer
order and focus lines and the exact trusted extraction mappings. Mark only
Bleach 01 French Full as related. Require 11 fresh private bundles, 11 pins
verified from disk and 11 separate CLI dry runs. Linux expects all eight
Bleach 12/13 READY and all three Bleach 01 REVIEW. CoreText checks unsupported
dry runs before skipping controlled assertions. Require no ASS writer calls,
no retained bundles and unchanged source and pack snapshots. The independent
Phase 3H publication harness continues to own temporary publication checks.

## Phase 3J — Live MKV evidence

- `test_container_inspect.py` covers discovery, identity, bounded execution,
  hostile metadata, deterministic JSON and replacement during inspection.
- `test_container_extract.py` covers explicit selection, private cleanup,
  attachment identity, exact and related ASS, source races, stale evidence,
  provider boundaries, archive conflicts and isolation from remux and publication.
- The synthetic live test requires MKVToolNix, FFmpeg, fc-match and DejaVu Sans.
  It creates a disposable MKV solely as test input, compares independently extracted
  bytes, checks repeat pins and container identity, then runs Phase 3H manually.
  A prerequisite skip supplies no live evidence.
- Keep the 11 archived cases separate. Historical live acceptance requires
  original containers and independent track identification. Native macOS must
  verify extraction and inventory while controlled CoreText proof stays unsupported.

## Phase 3K — Trusted live execution

Run `python -m pytest tests/source_fusion/test_live_run.py -q`.

- Chain tests exercise explicit selection, identity pins, external and related
  ASS, stale inputs, changed tools, tampered evidence, candidate drift, all
  readiness outcomes, writer refusal, destination races, recovery and cleanup.
- CLI tests cover usage, exit codes, privacy and deterministic reports. Private
  export must round-trip through the unchanged Phase 3H manual command.
- Linux acceptance creates a disposable video MKV with ASS and DejaVu Sans.
  Real MKVToolNix, FFmpeg and fontconfig must produce READY, stable dry-run
  and publish pins, exact installed bytes and an unchanged source.
- The renderer-independent case uses real MKVToolNix and a simulated CoreText
  host result without fontconfig. Require UNSUPPORTED and zero writer calls.
  This does not establish native CoreText rendering equivalence.
- Keep archived acceptance independent. Bleach 12/13 remain READY and all
  three Bleach 01 documents remain REVIEW. No stable remux calls are allowed.
