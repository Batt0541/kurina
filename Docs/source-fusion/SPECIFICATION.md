# Source Fusion specification

This summary of the [Master Specification](../MASTER_SPECIFICATION.md)
§§5 and 12 and Appendix C describes intended behaviour. The [status](STATUS.md)
defines the limits of existing validation.

## Pair episodes before comparing timelines

Reuse collection discovery and episode resolution to match a Base with one
or more Donors. Preserve identity evidence separately from presentation names.
The Base supplies the authoritative video timeline. Each Donor supplies
candidate tracks and its video serves as the Bridge to the Base.

A correct episode match permits comparison only. Compare perceptual video
fingerprints across the beginning, middle and end, sampling near scene changes.
FPS and duration alone cannot establish compatibility. Video evidence cannot
guarantee lip sync for every dub.

## Evaluate each Donor independently

| Timeline evidence | Eligibility for a future write experiment |
|---|---|
| MATCH | Compatible within accepted tolerance. No timing correction needed. |
| OFFSET | High-confidence constant shift may permit deterministic timestamp delay. |
| DRIFT | Stable linear divergence may permit deterministic timestamp scaling at high confidence with residuals within tolerance. |
| CUT DIFFERENCE | Structural cuts or inserts remain REVIEW. Block automatic import of affected audio and subtitles. Piecewise alignment is diagnostic only. |
| INCOMPATIBLE | Reject import for a different edit, wrong episode or insufficient evidence. |

Show identity confidence, timeline verdict, evidence, correction and proposed
track map per episode and Donor. Explain failed gates and display **NOT SAFE
FOR AUTO-FUSION**. Never trust donor timestamps before establishing the timeline.

## Preserve editorial choices and subtitle meaning

Prefer equivalent good Base tracks. Apply explicit user policy before heuristics,
including language, original-language protection, roles and default/forced flags.
A track flag cannot determine the meaning of every event. Use cross-language
evidence to recognise complementary roles while preserving authored timing and styling.

| Canonical semantic target | Meaning |
|---|---|
| `KRN.Dialogue.Primary` | Main dialogue |
| `KRN.Dialogue.Secondary` | Secondary dialogue. Concurrency is a relationship between events. |
| `KRN.Dialogue.Special` | Special speech such as named attacks, techniques or spells |
| `KRN.Extra` | Signs, labels, effects and other meaningful extras |
| `KRN.OP.Romaji`, `KRN.OP.Kanji`, `KRN.OP.Translation` | Opening lyrics and translations |
| `KRN.ED.Romaji`, `KRN.ED.Kanji`, `KRN.ED.Translation` | Ending lyrics and translations |

The `KRN.*` namespace defines meaning. Prove lossless ASS canonicalisation
before applying any universal visual style.

## Plan before writing

Record each track’s origin, transformation and evidence. Read directly from
Donor containers where possible. Keep originals immutable and NAS sources
read-only by default. The [first write experiment](TEST_MATRIX.md) is limited
to one episode. Batch execution requires separate acceptance.

For a future batch, preflight all episodes. Skip and report a missing Base.
A missing Donor may leave a safe Base INCOMPLETE. Reuse decisions only for
matching signatures and timing evidence. Resolve blockers before execution
and reconcile every expected identity before reporting success.

## Reading structural evidence

The historical scanner counted **raw offset steps** as jumps in the coarse
Donor–Base time difference. **Drift-normalised residual changes** measure
persistent shifts after subtracting the fitted linear timing trend.
**Major local structural changes** are larger change points used to divide
the alignment into diagnostic regions. These counts describe different
analyses of the same pair and must remain separate.

Integrated Phase 1 exposes residual steps through `Fit.steps`. The synthetic
four-jump test checks that unsafe timing blocks processing. It does not
reproduce the historical major-region detector or its
[Bleach 221 result](TEST_MATRIX.md#bleach-221--canonical-complex-stress-fixture).

## Integrated Phase 1 limits

The caller supplies one candidate pair. Numbering hints can conflict, agree
or use different systems. The scanner can still compare visuals to investigate
that claim. It does not resolve provider IDs or perform collection discovery.

The implementation adapts 0.1.8’s weighted 17×16 fingerprints, banded sequence
alignment, identity score, robust linear fit and residual checks. It uses
one FFmpeg decode per input at 8 samples/s, refining one-second anchors around
scene changes within a second of the coarse path. The coarse band is 30 seconds
around proportional position. There is no MPEG-7 or adaptive seek retry.
The first non-attached video stream must decode within ten minutes per file.
Sampling stops with an error above two hours. Times are relative to decoded
video, with 125 ms sampling resolution. Timing estimates are diagnostic.

Four reliable anchors and 18% coverage are the minimum to fit a timeline.
High visual support requires 68% coverage, median distance at most 0.16 and
90th percentile at most 0.23. The identity score is a heuristic out of 100.
Persistent residual steps produce CUT DIFFERENCE and require REVIEW. Weak
evidence, unexplained gaps or timing jumps fail closed as INCOMPATIBLE with
a reason. This includes inconclusive comparisons, not just different edits.

The fitted relation is `donor = slope × base + intercept`. A candidate uses
the inverse direction, `base = scale × donor + delay`. The prototype’s 0.30 s
offset and 0.0008 near-unity slope tolerances apply, with an additional drift
check when cumulative divergence exceeds 0.30 s. No correction is offered
when either identity or timing blocks further analysis.

## Integrated Phase 2 limits

`ass.read_ass` reads UTF-8 or BOM-marked UTF-16 ASS v4+ tracks. `parse_ass`
accepts decoded text. Each track retains Script Info, declared style fields
and original Dialogue lines. Event evidence includes source line, milliseconds,
layer, style, actor, margins, effect, raw text, override blocks and layout hints.
A derived visible-text view supports comparisons. Zero-duration events remain
available for review. The parser is for inspection only.

`semantics.analyse` takes tracks already paired by the caller. It classifies
events before reconciling tracks. Track roles come from content, independent
of filenames or forced flags. Explicit notes can override a dialogue style.
Overlaps retain peer line numbers. Distinct presentation during overlapping
speech, recurring dialogue siblings and paired speaker lines provide different
Secondary evidence. A top alignment alone is insufficient.

The analyser retains every source event. It can associate interleaved graphical
layers, short fixed-position text reveals and motion connecting to a stationary
label. Separately timed Primary cues remain separate even when text repeats.

Lyric moments preserve low-level ASS rendering evidence. Several events can
render one syllable or line, so moment counts do not measure meaningful lyric
objects. A hierarchy of song region, semantic language layer, lyric line or
syllable, and rendering component remains future work.

Song evidence uses OP/ED hints together with concurrent lyric layers, karaoke
or music markers. Script evidence can outweigh a misleading layer label.
Unresolved lyrics remain UNKNOWN. KRN identifiers describe meaning only.

Cross-language comparison uses original high-confidence evidence in one pass.
A Special transfer requires an aligned short call or corroborating name list.
Timing alone cannot promote plain dialogue to Secondary. Conflicting evidence
can require review. Role-specific source rankings favour dedicated presentation
over two speakers sharing one cue and exclude transferred roles. They do not
select tracks for output. No language has fixed priority.

These heuristics cannot prove translation equivalence, infer reliable offsets
or establish rendering fidelity. Phase 2 has no timeline, media or styling
actions. It never consults or changes Phase 1 safety decisions.

## Phase 3A physical ASS evidence

`ass_document.parse_document(data)` accepts UTF-8 with or without a BOM and
BOM-marked UTF-16 LE/BE. Unsupported or invalid encodings and embedded NULs
raise `UnsupportedEncoding` without attempting a fallback. Each physical record
retains its bytes, terminator, half-open byte span, section and one-based line.
`reconstruct()` joins the BOM and original records in memory. Parsed fields
are evidence only. No subtitle output is created.

Identities combine document and record SHA-256 digests with physical line,
kind and ordinal. Styles have a declaration ordinal and name. Dialogue and
Comment share an event ordinal sequence. `phase2_identities(track)` checks the
Phase 2 view and each Dialogue line against this document before associating
individual components. Equivalent analysis views alone cannot prove the
original file digest. A semantic moment never replaces its member records.

Declared columns control field interpretation. Text must be last. Malformed
rows, ambiguous layouts, duplicate styles, unresolved event styles, unknown
sections or records and empty clips produce line-specific diagnostics.
Opaque data survives reconstruction. Override syntax is not exhaustively
validated. Even a document without diagnostics has no transformation approval.

## Phase 3B read-only canonical mapping

`canonical_plan.plan_document(document, analysis)` pairs a Phase 3A document
with the matching Phase 2 track analysis. Supply the analysis from the whole
episode to retain cross-language evidence. Each physical Dialogue or Comment
has one entry in source order. Moment members keep separate identities.
The immutable plan retains all original style identities and lexical visual
fields. It contains proposals only, with no transformed ASS or write authority.

Policy `plan-v1` accepts complete V4+ style layouts with supported field syntax.
The visual digest is SHA-256 over compact ASCII JSON containing schema
`ass-v4plus-v1` and the ordered column/value pairs excluding Name. Lexical
differences can distinguish variants. Equal digests do not prove equal rendering.
A planned name such as `KRN.Extra.V_0123456789abcdef.S3` includes the role,
16 hexadecimal digest characters and one-based source style ordinal. Prefix
collisions expand to full digests. The ordinal keeps equal-looking source
declarations distinct. Original names and references are reserved without
assuming ownership of any KRN name. A collision blocks the proposal.

- ELIGIBLE proposes an alias for a known, non-review HIGH or MEDIUM assignment.
  This includes ordinary Phase 2 Primary cues classified MEDIUM.
- REVIEW_REQUIRED retains the original assignment for missing or uncertain evidence.
- UNCHANGED retains valid Comment events.
- BLOCKED retains the original reference and reports the reason. Ambiguous
  layouts, malformed declarations, unsupported styles, opaque sections or
  records, duplicate names and mismatched evidence block document-wide.
  Missing assignments, unsafe resets, empty clips and alias collisions block
  affected records. No other state overrides a blocker.

Bare ASS resets refer to the assigned presentation. Named resets must resolve
exactly to retained original declarations. Ambiguous override structure is
blocked. This is a conservative reference check, not a complete override parser.
No plan establishes rendering equivalence or timeline safety.

## Phase 3C in-memory candidates

`canonical_transform.transform(document, plan)` accepts the exact Phase 3A
source and a supported Phase 3B plan. It rechecks source bytes, identities,
reset references and alias allocation using the original semantic evidence.
A stale plan, inconsistent mapping, collision, malformed layout or ambiguous
style insertion point raises `CandidateError` without returning a candidate.
The initial implementation requires one V4+ Styles section and a common
declared layout across its styles. Insertion needs a terminated final style.

Aliases follow the final original declaration in plan order, using that
declaration's line ending. Each clone changes only the Name token and adopts
that terminator. Eligible Dialogue records change only the Style token.
Declared columns locate both tokens, including in reordered formats.
Original declarations, field padding, override text, named and bare resets,
non-eligible records, comments and opaque data survive unchanged.

The candidate must reparse. Removing the exact alias block must recover
the source record sequence, with only the planned reference substitutions.
Validation compares unedited records byte-for-byte, checks every lexical
field and prefix on edits, verifies reset bindings, encoding, BOM and final
newline, and records each permitted difference by original identity and
candidate line. Successful construction establishes structural checks only.

For replay, pass the parsed candidate to `transform` with the same plan and
`original=document`. The complete permitted-difference check must succeed
against the original before returning the existing bytes unchanged. Counts
describe differences from the original even on replay. A KRN prefix alone
never establishes ownership. Independent replanning of renamed material is
outside this contract. No file publication, rendering or font proof is provided.

## Phase 3D sampled rendering evidence

`render_validation.validate(source_bytes, candidate, plan)` compares a trusted
standalone UTF-8 ASS source with its Phase 3C result. Both digests are checked.
`compare` also accepts deliberately different synthetic controls. The adapter
requires FFmpeg with lavfi and the libass subtitles filter.
Phase 3D, F2 and F3 share `renderer_input`. Each render writes the supplied
bytes unchanged to a private temporary `input.ass` (0600). FFmpeg runs without
a shell in that directory. Only the fixed relative filename enters the filter
graph, so spaces, quotes and punctuation in parent paths need no escaping.
The child has no stdin or FFREPORT. Raw RGB24 frames return through pipe:1.
The directory is removed on success and on exceptions. No subtitle, frame,
video or report is published. Earlier structural checks remain independently
required. Failures distinguish unavailable filters, subtitle input errors,
process errors, frame length and timestamp discrepancies with bounded stderr.

Use matching positive even PlayRes dimensions up to 4096 per axis with square
pixels, a neutral gray canvas and the document's own script and override data.
A 1 fps synthetic frame generator supplies one frame per request. A 1/1000
time base and explicit presentation timestamps replace its clock. showinfo
timestamps and raw frame lengths must agree with the request. Identical bounded
chunks are rendered on both sides (at most 32 frames and 64 MiB per side).
Unsupported encodings, dimensions or renderer failures block this adapter.

Default budget is 96 distinct milliseconds per document (maximum 256).
Prioritise a representative active midpoint per alias, explicit stress lines,
overlap and override families. Add near-start, final active millisecond,
quarter and three-quarter samples as capacity permits, including neighbours
of instantaneous records. Distribute remaining slots across the timeline.
Coverage means an assigned physical event was active. It cannot prove a
particular layer was visible, unobscured, or identical between samples.

Each observation records reasons, frame SHA-256 values, exact differing pixel
count and percentage, maximum channel delta, mean absolute delta across all
RGB channels and half-open difference bounds. No tolerance grants success.
A sampled comparison applies only to its renderer, canvas and font environment.

- EQUIVALENT requires exact samples, visible source output, alias coverage
  when planned, and COMPLETE local font evidence.
- MISMATCH indicates a pixel difference with complete font evidence.
- UNVERIFIED covers incomplete evidence, including missing families, fallback,
  unexpected face selection, incomplete sampling or entirely blank output.
  Raw differences still fail private acceptance even in this state.
- BLOCKED indicates rendering could not be completed safely.

Font evidence includes declared and inline families. The adapter checks
fontconfig's fc-list inventory against libass selections by file and face
index and compares selection traces across both sides. Unobserved families,
glyph fallback and unverifiable providers cannot establish complete coverage.
COMPLETE describes locally observed faces only. No original MKV attachment
identity, cross-platform fidelity or permission to publish follows from it.

## Phase 3D-F1 — private font authority inventory

The experimental inventory runs independently of Phase 3D. `requests(doc)`
retains the document SHA-256, physical line, style and origin for declarations,
Dialogue contexts, inline font changes, bold/italic requests and style resets.
It preserves the authored spelling including vertical `@` and exposes a separate
effective name. These are static requests, including unused declarations and
intermediate overrides. They do not prove visible glyph use or renderer selection.

`inventory(root)` reads explicit private TTF/OTF/TTC/OTC files recursively,
skipping symlinks. An absent directory yields no assets and is never created.
Display paths are root-relative. SHA-256 identifies the bytes, and the digest
plus collection index identifies a face. Standard-library parsing reports
available SFNT names, versions, weight, width, slant, variable axes, glyph
counts and Unicode ranges (cmap formats 4/12). Coverage describes mappings
only. No font installation, system discovery or rendering occurs.

`match(request, assets, evidence)` compares case-folded authored/effective
names against family aliases, full and PostScript names with exact weight
and italic state. It never simulates synthetic styling. A named bold face
requested with a regular flag can remain unresolved. Identical copies share
a face identity. Multiple plausible identities are AMBIGUOUS. Unsupported
metadata, unknown request attributes and variable face instances can yield
UNKNOWN. A missing static match is MISSING. A digest conflict takes precedence.

Provenance is supplied explicitly by a trusted caller, scoped to relative
asset path and subtitle digest. Verified means the caller independently
checked the source association. In descending evidential strength:

1. Original attachment with container, track, attachment ID or UID and pinned bytes.
2. Trusted historical attachment SHA-256 matching the recovered bytes.
3. Reliably archived extraction with container, extraction reference and pinned bytes.
4. Metadata or incomplete verification only (PARTIAL).
5. Local bytes without historical evidence (LOCAL_UNVERIFIED).

Only the first three can establish AUTHORITATIVE with verified document
association. Current hashes, matching names, installed fonts and identical
pixels cannot establish provenance. Document authority is UNKNOWN without
usable evidence. Mixed coverage remains PARTIAL unless ambiguity or conflict
requires review. This model grants no rendering or publication permission.

## Phase 3D-F2 — experimental renderer font-selection diagnostics

`font_selection.diagnose` sends single-request synthetic ASS through FFmpeg
and reads one RGB frame per process. Probes carry family and bold/italic
flags. Results retain the libass request, selected SHA-256 and face index,
names, fallback diagnostics, frame hash and metrics for each repetition.
No historical ASS input, publication or remux action is provided.

Only temporary copies of explicitly supplied fonts and a private fontconfig
configuration/cache are used. A matching child fc-list inventory, fontconfig
provider and verified selection paths, digests and indices are required.
Unverifiable isolation reports HOST_CONTAMINATION_POSSIBLE. The active
libass provider determines capability. CoreText supports host rendering
only for this proof, even when FFmpeg includes fontconfig. Private acceptance
may skip controlled isolation on CoreText while F2 stays UNVERIFIED and F3
stays BLOCKED. Fontconfig must pass all isolation and trace checks. Binary and face identity describe
renderer inputs. Container IDs and UIDs remain separate F1 evidence.

A named family can select a non-400 face at weight 400. An observed choice
does not establish a general nearest-weight algorithm. Synthetic styling
is inferred only from repeated, identical static face selections without
fallback and changed frame hashes under single-flag controls. Increased
glyph intensity supports emboldening. A decrease in the horizontal centroid
slope down the frame supports oblique styling. Both controls are required
for the combined inference. These are indirect measurements on fixed text.
The logs expose no direct synthesis flags. No inference changes F1 authority.

## Phase 3D-F3 — sampled transformation under recovered fonts

`controlled_render.validate` binds source, Phase 3B plan and in-memory Phase
3C candidate digests. The caller supplies one complete verified container
manifest. F3 checks the attachment inventory against its pins, retains each
attachment UID and requires document and track association for a controlled
equivalence verdict. Identical binaries can share a renderer input. Their
attachment identities stay distinct. Embedded ASS fonts are outside this scope.

F3 reuses the Phase 3D RGB comparison and timestamp sampler. A private F2
fontconfig environment contains the complete episode pack, including competing
faces. Each side records ordered selections per timestamp batch, including
requested family, weight, slant, selected file digest, index, PostScript name,
substitution and glyph diagnostics. Batches do not identify the precise frame
that triggered a selection. The result retains exact pixel metrics and alias
coverage. Unobserved static requests remain outside the sampled claim.

- CONTROLLED_EQUIVALENT requires isolated selections, matching traces, visible
  output, exact sampled frames, complete alias sampling and no observed fallback.
- CONTROLLED_EQUIVALENT_WITH_FALLBACK records the same transformation checks
  with controlled substitution or glyph diagnostics. Even identical missing
  glyphs can produce identical frames. Inspect failed lookups separately.
- PROVENANCE_UNVERIFIED preserves diagnostic comparisons without verified
  track association, including related but distinct revisions.
- CONTROLLED_MISMATCH records differing pixels or ordered traces.
- BLOCKED covers unsafe or incomplete evidence, including external selections,
  unknown providers, damaged packs and incomplete sampling.

The F3 verdict applies only to the sampled transformation on the tested renderer.
The original host comparison, F1 authority decisions and F2 observations remain
separate. No verdict grants authored font identity or publication permission.

## Phase 3E — read-only publication readiness

`publication.evaluate_publication_readiness(source, candidate, scope, evidence, receipt)`
assesses **these exact bytes**. It accepts no paths and invokes no renderer,
remuxer, logger or writer. READY means the limited transformation claim is
supported for the isolated Phase 3F writer. The gate itself performs no I/O.
The claim covers preservation of unresolved content and observed rendering
under recorded conditions. It cannot certify unsampled frames, the author's
original fonts, a transplant, timing compatibility or a finished MKV.

### Trust and freshness

A trusted caller independently identifies the episode, source SHA-256,
container SHA-256, track, extraction SHA-256 and sampling focus. For pack-only
evidence both track and extraction are absent. Check the original manifest,
media association and attachment bytes at collection. Never infer association
from filenames, identical font packs or episode resemblance. Preserve the
ordered semantic peer inputs. Capture a `Receipt` once at that trusted
boundary and keep it separate from the evidence under review.

The receipt pins the source and candidate digests, the Phase 2 analysis with
its peers, and the complete plan (its existing digest identifies the source).
A bundle SHA-256 covers these bindings, scope, Phase 3C result, host samples,
assets, F3 provenance, traces and controlled samples. Fingerprints use sorted
compact JSON in memory, hashing byte strings. This internal schema is not a
public interchange format. A digest detects change against a trusted pin.
An actor replacing both evidence and receipt could forge a claim. Before
crossing trust boundaries require an authenticated receipt or fresh trusted
validation. Never issue a replacement receipt just to accept changed evidence.

R2 binds the repeat observation and its invocation references to the receipt.
R3 also binds the independent container listing and manifest digests.
Receipts from `publication-v1` through `publication-v3` are STALE_EVIDENCE.
Require a fresh trusted assessment under `publication-v4` with the current
planner and transform versions and
`rgb24-gray-ms-v1`. Bump the gate schema for incompatible changes to parsing,
semantic inference, planning, transformation, sampling, font resolution,
trace interpretation or the fingerprint format. Reject obsolete receipts.
Retain exact FFmpeg, libass API/build and active provider strings in each
report for reproducibility. No requirement for the assessing machine to run
the same binaries. Independently trusted Linux evidence can be assessed on
CoreText. A compile flag cannot establish provider isolation.

### Decision rules

Checks run in order. A failed prerequisite ends evaluation. The result retains
completed checks, reason codes, explanation, digests and the supplied receipt.

1. Compare current source and candidate bytes with the independently pinned
   identities, Phase 3B source and Phase 3C result. Reparse the physical
   source, bind the Phase 2 track by line, replay episode analysis with its
   peers and rebuild the exact plan. Unclassified events can remain untouched.
2. Require one Script Info, V4+ Styles and Events section, resolved styles
   and resets, unambiguous layout, no embedded fonts and a nonempty set of
   referenced aliases. Reparse and replay the supplied candidate through
   Phase 3C. Independently compare deterministic regeneration byte for byte.
   Only eligible Dialogue Style substitutions and exact style clones with
   new names are permitted. Check case-insensitive collisions, visual fields,
   reset capture, event order and every other physical byte, including
   comments, opaque content, review/blocked records, BOM and terminators.
   No re-encoding or text-mode serialisation. UTF-16 preservation alone
   cannot satisfy the current UTF-8 rendering contract.
3. Require both host and controlled reports. Recompute the per-document
   Phase 3D sampling schedule with the pinned focus and standard budget.
   Require exact timestamps, canvas, sample digests, zero deltas, visible
   output and coverage of every alias. Host UNVERIFIED can carry exact
   sampled evidence. No corpus totals are used by the gate.
4. Require the active fontconfig provider for F3, complete reviewed pins,
   verified episode-local attachment IDs, UIDs, hashes and track binding,
   identical ordered batches and verified selected file hashes and faces.
   Recheck the F3 decision. F2 synthesis diagnostics supply context only.
   Recompute F1 for the pack, retaining ambiguity across distinct attachment
   UIDs even when they share bytes. A static conflict blocks evaluation.
5. Require a matching receipt. READY requires CONTROLLED_EQUIVALENT or the narrow R2 exception, with
   verified association and no remaining review reason. REVIEW
   covers unresolved controlled fallback (including missing glyphs), pack-only
   PROVENANCE_UNVERIFIED or unresolved rendering inputs. No global authored-font
   EQUIVALENT verdict is required. BLOCKED covers missing mandatory proof,
   invalid structure, inconsistent evidence, mismatches and contamination.
   STALE_EVIDENCE covers changed source, candidate, scope, versions or pins.
   UNSUPPORTED covers environments without the required rendering capability
   or usable prior controlled proof. A skipped acceptance check supplies none.

### Phase 3E-R1 — rendering-input equivalence

Keep four identities separate.

- Provenance retains the episode, container, track, extraction, attachment
  ID, UID, filename and relative path. F1 ambiguity survives distinct UIDs.
- A binary is identified by the SHA-256 of verified bytes and their length.
- A face is the binary digest plus face index, including index zero for a
  single-face font. Collection members with different indices remain distinct.
- A rendering input is assessed per ambiguous ASS request and observed F3
  selection. It carries the candidate digest/index pairs and **all** relevant
  provenance records within the receipt's scope.

Only after the preceding checks succeed, revisit every asset behind every
ambiguous match. Require one binary and face, multiple independently pinned
attachment records in this episode's verified track, equal positive lengths,
identical parsed face inventories and explicit glyph counts and Unicode
coverage. Require a static face and at least one selection for the requested
family, weight and slant. Every such selection in the matching isolated F3
traces must use that exact binary, index and face without substitution.
The upstream inventory hashes the bytes. The evaluator consumes trusted
pins and does no filesystem reads. The private regression also compares
duplicate bytes directly. A matching name or a copy in another episode,
an F2 probe or host pixel equality cannot supply this proof.

`render_input_equivalent` removes only the duplicate-identity review reason
for that request. It cannot change F1 AMBIGUOUS into AUTHORITATIVE or identify
an intended UID. Other groups can still report `ambiguous_authority`.
`controlled_fallback`, `missing_glyph`, `glyph_fallback`,
`unverified_track_provenance` and `unknown_font_authority` independently
retain REVIEW. Missing static weight matches remain distinct from an unknown
document or request. No nearest-weight inference is added. A successful
group cannot clear a prior review, stale receipt or blocked prerequisite.
Historical authored-font equivalence stays UNVERIFIED. The writer remained blocked at this checkpoint.

### Phase 3E-R2 — controlled missing-family substitution

R2 evaluates sampled transformation preservation only. Keep the original F3
verdict. For CONTROLLED_EQUIVALENT_WITH_FALLBACK, every substitution must
pass the following checks after the normal scope, provenance, provider,
trace, pixel, alias and freshness checks.

- Match the exact family, weight and slant to an F1 MISSING request.
  The family must be required and unavailable in the controlled report
  and absent from the pinned pack's family, full and PostScript names.
- Require the same ordered selections on both sides, consistent with the
  renderer summary. Each substituted request must select one verified
  recovered binary, SHA-256, face index, metadata and PostScript name with
  the same substitution flag. Reject host selections and renderer diagnostics.
- The trusted collector must independently run F3 twice in fresh isolated
  environments. Retain distinct invocation references and require identical
  complete observations including selections and pixel hashes. The receipt
  binds that evidence but cannot prove that a collector actually ran twice.
  Without a qualifying repeat, the substitution retains REVIEW.

Record both selections, repeat agreement, decision and explanation per
substitution. `controlled_fallback_equivalent` clears only that request's
`controlled_fallback` reason. Nearest or named weight choices and synthetic
styling are separate. Missing glyphs and glyph fallback remain unresolved.
R1 duplicate checks and F1 states are unchanged. R2 alone retains `unknown_font_authority`
as an independent REVIEW because a repeat demonstrates reproducibility
within the supplied pack and cannot establish unknown static authority.
Missing authored identities stay unresolved even for READY documents.
Historical authored-font equivalence remains UNVERIFIED. ASS writer BLOCKED at this checkpoint.

### Phase 3E-R3 — confirmed absence under UNKNOWN document authority

Strict authority remains necessary to claim an authored environment. The
readiness gate evaluates only whether this exact transformation preserves
sampled rendering in the verified recovered environment. F1 UNKNOWN covers
both missing information and a fully inspected pack with no matches.
Only the latter can qualify. No F1 state or R1/R2 decision changes.

- Require a trusted, independently collected `InventoryProof` scoped to
  the episode, container, associated track, extraction and source. Verify
  the entire container identification against the attachment checksum list
  and recovered bytes at collection. Retain both manifest digests. Replay
  must match every ID, UID, name, byte length and digest to the pinned
  pack. A selected-font subset cannot establish completeness. The receipt
  protects the collected evidence against change and relies on the collector
  for the authenticity and completeness of the original manifests.
  R3 used the supplied extraction bundles and did not re-examine the original MKVs.
- Require a nonempty set of exclusively MISSING F1 requests without
  candidates. Any request-level UNKNOWN remains unresolved. Require usable
  family, full and PostScript names throughout the pack. Reject potential
  aliases even after ignoring case, punctuation and spacing. Exclude
  vertical requests. An absent weight of a present family cannot qualify.
- Require exact transformation replay and identical authored family, weight
  and slant variants in source and candidate. Every variant needs an
  equivalent R2 substitution with all isolation, repeat, trace, pixel,
  coverage and glyph checks intact.

Record `unknown_authority_confirmed_absence` only for this exception.
Otherwise retain `unknown_font_authority` or the stricter prerequisite
failure. Independent review reasons still apply. Historical authored-font
equivalence remains UNVERIFIED. ASS writer BLOCKED at this checkpoint.

### Phase 3E-R4 — renderer and glyph diagnostics

R4 grants no deterministic-selection or missing-glyph exception. Repeating
a choice among different binaries shows stability in one pack. It cannot
establish R1 byte identity. A missing-family substitution with glyph
diagnostics fails R2. R3 cannot clear AMBIGUOUS authority.

Separate a glyph supplied by the requested face from one supplied by a
second face. A failed search establishes neither. Check isolated pixels
for invisible output or a visible placeholder. A diagnostic alone does
not establish which occurred. A warning shared by both renders can coexist
with exact sampled pixels. A failed search can generate both
`missing_glyph` and `glyph_fallback` for one event. Preserve both codes
without counting them as independent visual discrepancies.

The gate retains REVIEW for unresolved glyphs. A visible result matching a
second unsupported character supports preserved placeholder behaviour
but does not prove a specific terminal glyph ID or intended appearance.
Event probes are private diagnostics outside the receipt. No new verdict
interpretation applies. Keep `publication-v4`, F1 and R1–R3 unchanged.
Historical authored appearance remains UNVERIFIED. ASS writer BLOCKED at this checkpoint.

### Phase 3E-R5 — revision lineage and track association

Retain the exact-track requirement. The existing association check compares
ordered style and event records and permits the documented intact Comment
block relocation. Common authorship markers, unique matching records and
systematic edits can strongly support a revision relationship without
establishing exact record identity or the direction of editing.

The supplied identification and extraction associate French Full track 5
with the recovered Bleach 01 container. R5 checked the supplied manifests,
extraction and 166 attachments. The original MKV was unavailable for
independent re-extraction. The older fixture has different style definitions,
effective requests and timed effects. Use the episode pack for diagnostic
comparisons only. Never transfer track pins or attachment authority from
the recovered revision to this fixture.

Keep `unverified_track_provenance` and REVIEW even when the fixture and
its own candidate have identical sampled pixels. Cross-revision comparisons
are outside the readiness receipt and grant no exception. Keep
`publication-v4`, F1 and R1–R4 unchanged. Historical authored-font
equivalence remains UNVERIFIED. ASS writer BLOCKED at this checkpoint.

## Phase 3F — isolated ASS publication

`publish.publish_candidate(source, candidate, assessment, destination,
evidence=..., receipt=...)` is an experimental internal API. The caller
supplies a source file path, immutable validated bytes, a trusted Phase 3E
assessment, an explicit output file path, the evidence snapshot and the
independently retained receipt. No CLI, scanner, MKV or remux code calls it.

Only READY with successful gate checks is eligible. Every other verdict
is refused before filesystem access. No override or replacement mode exists.
Check the current `publication-v4` fingerprint against the retained receipt
and assessment, including both byte identities. Recheck before installation.
The caller must validate current external evidence at collection and supply
the genuine gate objects in process. This API cannot authenticate fabricated
objects or discover changed external assets absent from the supplied snapshot.
It never re-renders, regenerates, decodes or serialises the candidate.
Historical authored-font equivalence remains UNVERIFIED. READY covers only
the sampled transformation under the conditions recorded by Phase 3E.

### Filesystem contract

Use absolute paths with real directory components and an explicit `.ass`
destination. Reject traversal, symbolic links, special files, source aliases
and all existing targets. Use a caller-managed, owner-writable directory
owned by the effective user with no group or other write bits. The caller
must exclude untrusted ACL access and concurrent tampering with staging
files. The caller chooses the directory, there is no automatic output root.
Walk components with no-follow directory descriptors. Keep the destination
directory pinned and recheck its identity. Reopen the regular source without
following links and check its device, inode and SHA-256 before staging,
before install and after publication.

1. Exclusively create a random sibling with mode 0600 subject to umask.
   Use unbuffered binary I/O, reject short writes, fsync and reopen the
   staging inode to check length and SHA-256.
2. Install via descriptor-relative `os.link` with no symlink following.
   The same-directory hard link is the atomic commit point. A concurrent
   destination wins without replacement. Never fall back to rename,
   overwrite, copy or shell commands. Linux and macOS require a filesystem
   and Python build supporting these operations. Fail closed on errors.
3. Remove only the staging name if it still identifies the owned inode.
   Sync the directory, reopen the installed regular file and verify identity,
   length and SHA-256 before reporting success.

Pre-install failures leave no partial final output. Interrupted staging or
lost permissions can require manual cleanup. A directory sync, close or
verification failure after linking returns FAILED and flags recovery.
A fully staged file can already be visible. Never blindly unlink the public
path, which may have changed ownership. Inspect the destination and any
staging name against the trusted receipt before recovery. Atomic visibility
does not ensure power-loss durability. Process death can leave a staging
name or an unconfirmed installation without a returned execution record.

The frozen `Execution` result (`ass-publication-v1`) records PUBLISHED,
REFUSED or FAILED, reason code, verdict, readiness receipt, source pin,
candidate and observed output digests, destination, staging byte count,
method, installation acknowledgement, verification and recovery state.
Only PUBLISHED signals completion. The record stays in memory. There is
no sidecar, logging of subtitle content or persistent transaction journal.

### Phase 3F.1 provider-aware acceptance

Linux/fontconfig supplies the authoritative controlled historical evidence.
CoreText supports host rendering. During fresh controlled validation,
`controlled_render._trace` rejects the provider with "Unverified font provider".
The controlled result is BLOCKED. After checking host samples and controlled
identity, `evaluate_publication_readiness` returns UNSUPPORTED at the provider
check, before authority and REVIEW reasons such as `missing_glyph` are evaluated.
The writer refuses this assessment. Native filesystem compatibility can be
tested independently with synthetic READY evidence.

## Phase 3G — isolated single-document orchestration

`orchestrator.run_source_fusion(Request(...))` coordinates one ASS document.
The frozen request supplies a source Path, expected episode/container/track
Scope, trusted Phase 3E Evidence (including track identifier, language and
peers), and its independently retained publication-v4 Receipt. The caller
owns evidence collection and pairing. This API cannot establish timeline
compatibility or generate missing renderer authority.

The coordinator parses current bytes, runs Phase 2 with the supplied peers,
plans with 3B and transforms with 3C. It compares each result with the
retained evidence and checks current source bytes before evaluation. Phase
3E owns readiness, including its internal replay. The coordinator checks the
returned source, candidate and receipt against this request. A changed
source on the final READY recheck prevents publication. No new receipt is
issued. No transformation follows evaluation.

- Default `Mode.DRY_RUN` ignores any destination and never invokes the writer.
  DRY_RUN_COMPLETE means eligible for this snapshot. No file was published.
- Explicit `Mode.PUBLISH` requires a destination Path. Only READY can reach
  Phase 3F, once, with the exact bytes passed to the gate. Use explicit
  absolute paths. The writer owns final freshness, source protection,
  no-clobber installation and verification. A repeat can be refused.
- REVIEW, BLOCKED, STALE_EVIDENCE and UNSUPPORTED retain their checks and
  stop before writing. Stage mismatches return STALE even when no assessment
  exists. Invalid input and I/O failures are distinct from editorial review.

The frozen source-fusion-orchestrator-v1 Report contains digests, byte length,
role and plan counts, alias count, gate verdict and checks, status, reason,
destination and attempt state. It omits subtitle payloads. Writer execution
remains a nested ass-publication-v1 record. REFUSED, FAILED and
RECOVERY_REQUIRED are distinct. Mutation is unknown if a failed attempt
cannot establish whether staging occurred. Inspect the execution record
before recovery. No automatic retry, batch, CLI, MKV or stable remux route exists.

## Phase 3H — experimental manual CLI

Run from the repository root. Supply one source, a private evidence bundle
and its SHA-256 obtained independently from the trusted validator. Replace
the example paths and digest variable with those supplied for that document.

```sh
python -m kurina.source_fusion.cli SOURCE.ass --evidence INPUT.json --trusted-sha256 "$VALIDATOR_PIN"
python -m kurina.source_fusion.cli SOURCE.ass --evidence INPUT.json --trusted-sha256 "$VALIDATOR_PIN" --publish --destination OUTPUT.ass
```

The first command defaults to DRY_RUN. The second explicitly requests one
standalone publication without prompting. Supply both action options or
neither, once each. No force option, implicit output name, automatic
evidence generation, recursion, settings, background work or batch. Stable
menus, Remux and MKV handling have no route to this module.

### Trusted input

A trusted collector with an existing Phase 3E scope, evidence and separately
retained receipt can prepare the private transport in memory:

```python
from hashlib import sha256
from kurina.source_fusion.cli_evidence import Bundle, encode

payload = encode(Bundle(scope, evidence, receipt))
validator_pin = sha256(payload).hexdigest()
```

The collector supplies the exact payload privately as INPUT.json and delivers
the lowercase digest via a trusted independent channel. The bundle contains
sensitive subtitle and renderer evidence. Keep it out of Git. The pin checks
integrity, not who authored the data. Never take a digest from an untrusted
bundle or compute one on arrival to bypass the trust requirement. A standalone
ASS, attachment pack or receipt alone is insufficient.

The source-fusion-input-v1 JSON object has exactly schema, scope, evidence
and receipt. Nested fields follow the fixed local Phase 3E models. Tuples use
arrays, string enums use their values and bytes use Base64. Duplicate keys,
unknown fields, malformed types and obsolete schemas are rejected. The loader
checks the file digest before parsing, compares scope, source, candidate and
the recalculated evidence fingerprint against the supplied publication-v4
receipt, and never substitutes the recalculated receipt. Use direct paths
without parent traversal or symlinks. Regular file limits are 256 MiB for
the transport and 64 MiB for ASS reads. Relative paths start at the current
working directory. Use a real absolute path for symlinked system directories.

### Execution and reporting

One Request goes to Phase 3G. Only READY with explicit PUBLISH reaches
Phase 3F. That writer retains destination authority and no-clobber semantics.
The CLI never renders, remuxes or calls the writer independently. Linux
fontconfig remains authoritative for controlled historical reconstruction.
Fresh CoreText isolation remains unsupported. Previously trusted evidence
is evaluated under the existing gate without platform overrides.

Add `--json` to either command for a single source-fusion-cli-v1 object on
stdout. Human and JSON reports expose mode, digests, counts, verdict,
reason codes, eligibility, attempted state and any execution outcome.
Early stale inputs yield a shorter status report. Usage and file-open errors
go to stderr. No dialogue, renderer traces or font paths are printed.

| Exit | Meaning |
|---|---|
| 0 | Eligible dry run or verified publication |
| 2 | REVIEW_REQUIRED |
| 3 | BLOCKED |
| 4 | STALE, including mismatched pins or obsolete schema |
| 5 | UNSUPPORTED |
| 6 | Writer REFUSED |
| 7 | Operational failure, including unsafe or unreadable inputs |
| 8 | RECOVERY_REQUIRED. Inspect destination before retrying |
| 64 | Usage or malformed input |

## Phase 3I — private evidence collector

`collector.collect(Request(...))` collects one source. The frozen request
contains a Track (ASS path, unique label and language), episode, Full or
Forced role, optional same-episode peer Tracks, focus line numbers, trusted
Pack, optional original container and optional JSON output. Pairing and
episode identity are supplied by the collector operator. No timeline or
episode inference takes place.

Inspect a standalone ASS in memory:

```sh
python -m kurina.source_fusion.collector_cli source.ass --episode E12 --language en --json
```

With a trusted extraction, request a new private JSON file explicitly:

```sh
python -m kurina.source_fusion.collector_cli source.ass \
  --episode E12 --label EnglishFull --language en --role Full \
  --trusted-pack pack --track-id 4 --extracted pack/extracted-subtitles/track.ass \
  --peer other.ass FrenchFull fr --focus 170 --output private/evidence.json
```

Use the actual metadata ID and extraction for the source. Repeat `--peer`
and `--focus` as needed, preserving peer order. Omit both when unavailable.
`--container original.mkv` optionally streams the MKV for SHA-256 checks
before and after collection. With a pack the digest must match its recorded
source. A digest alone establishes no association. No live MKV extraction
or inspection of tracks inside the original is performed.

### Trust and collection

Supply a trusted extraction as a unit, including its track-to-file mapping.
The pack root contains `mkvmerge-identification.json`, `source-mkv.sha256`,
`attachments.sha256` and `attachments/NNN_original-name.ttf` (zero-padded
attachment ID, also OTF/TTC/OTC). Only complete font-only inventories are
supported. The explicit extraction path identifies the subtitle from that
track. Check the provenance of these inputs independently. Consistent
metadata and checksums alone cannot authenticate a fabricated archive.

The collector verifies the selected ASS ID, language, forced status and
extracted style, Dialogue and Comment records using the historical association
rule. Only the previously accepted intact Comment block relocation is
allowed. This is record association, not raw byte equality. Use `--related`
for a known related revision. It keeps the extraction digest in provenance
notes and leaves track and extraction scope unassociated. No filename or
similarity threshold grants exact-track authority.

The collector checks attachment IDs, UIDs, sizes and checksums and retains
duplicate binaries under distinct attachment identities. Temporary verified
font copies and fontconfig caches use private automatically cleaned workspaces.
Use a private system temporary location outside the source tree. No global
fonts are installed. During collection only, FFmpeg consumes ASS via stdin
with bounded process I/O and timeouts. No candidate ASS file is created.
Other renderer calls keep the Phase 3D file adapter.

Phase 2, 3B and 3C build the source-bound analysis, plan and in-memory
candidate. Host RGB evidence records the renderer version, executable
digest, collector version, libass and provider. The existing model retains
transformation and sampling versions. Linux/fontconfig controlled runs
use independent private font environments and repeat observations for the
existing fallback and glyph checks. CoreText supplies host evidence only.
No controlled proof is fabricated. The Phase 3E evaluator performs its
normal internal replay. The collector serializes the original evidence and
receipt once and never substitutes replayed bytes.

### Result and manual handoff

The frozen source-fusion-collection-v1 result retains private bytes and the
source-fusion-input-v1 bundle outside the printable summary. `--json` prints
the summary only. COMPLETE describes collected evidence with a rechecked
container. MISSING_OPTIONAL indicates an archived pack without that MKV.
PARTIAL includes related revisions or incomplete isolated comparisons.
MISSING_REQUIRED covers absent controlled evidence on fontconfig.
PROVIDER_UNSUPPORTED indicates an unsupported isolation provider. These
labels describe collection, independently of publication-v4 readiness.
Invalid inputs or failed host collection stop without issuing a new pin.

An output must be a new .json path in an owner-managed directory. The
collector stages privately (0600), syncs, checks SHA-256, installs by
same-directory no-replace hard link, removes staging, syncs the directory
and reopens the installed file for SHA-256 verification. Inspect any installed
file after an I/O failure. No automatic overwrite, rollback or retry.
Collection exits 0 for successful inspection or writing even on REVIEW,
BLOCKED or UNSUPPORTED. Argument errors exit 2, collisions 6, I/O or tool
errors 7 and invalid collection inputs 64.

Keep this sensitive bundle private. Retain the reported lowercase SHA-256
independently through a trusted channel. It identifies exact serialized bytes,
without authenticating the supplier. Invoke Phase 3H separately:

```sh
python -m kurina.source_fusion.cli source.ass --evidence private/evidence.json \
  --trusted-sha256 "$VALIDATOR_PIN" --json
```

A fresh collection can be compared against the retained pin to detect input,
renderer or policy changes. Phase 3H does not probe local tools on import.
No publication, automatic chaining, normal menu, Remux, batch or MKV output
is part of collection.

## Phase 3J — Manual live MKV evidence

Inspect first, then explicitly select an MKVToolNix subtitle ID. Example commands use
a private output directory and an illustrative ID.

```sh
python -m kurina.source_fusion.container_inspect episode.mkv --json
python -m kurina.source_fusion.collector_cli --container episode.mkv --track-id 4 --episode E12 --output private/evidence.json
```

Inspection alone uses `mkvmerge -J`. The portable
`source-fusion-container-inspection-v1` inventory sorts IDs, excludes local
paths, timestamps and codec-private payloads, and records the container hash,
size, track metadata, attachment metadata and tool identity. Use
`--container-sha256` and `--track-uid` to enforce prior observations. PATH
precedes macOS Homebrew locations under /opt/homebrew and /usr/local.
Both tools are pinned by executable SHA-256 and version. Missing tools fail closed.

Live collection uses `mkvextract` on a read-only descriptor. Exact means the
bytes produced by the identified extractor for that container and track.
The extraction binding includes ID, available UID, language, flags, title,
codec properties and both tools. A positional external ASS must match byte
for byte unless explicitly supplied as `--related`, which withholds exact
authority. Titles cannot prove identity. SSA can be extracted for inspection,
but live canonical collection requires ASS. Other codecs are refused.
Archived `--trusted-pack` still requires the source, track ID and `--extracted`.
In that mode an optional container checks the archive digest only. Live UID
and digest options cannot be combined with archive mode. No evidence is merged.

A private temporary directory outside the media directory holds generated
filenames only. Attachment names are untrusted metadata. Distinct attachments
retain separate IDs even when names or bytes coincide. All extracted lengths
and SHA-256 values enter the inventory proof. Only recognized, parsed font
assets enter controlled rendering. Font provenance requires an attachment UID.
The collector rechecks container digest and filesystem identity across stages,
checks extracted files and tools again, and cleans up before releasing evidence.
Failures invalidate the operation. Only explicit `--output` persists a private
Phase 3H input bundle. A separate manual Phase 3H invocation requires the
matching ASS bytes and independently trusted bundle digest. No automatic
chaining, publication, global font installation or remux occurs.

Limits are 256 tracks, 512 attachments, 64 MiB per attachment or subtitle,
512 MiB aggregate attachments, 4,096 characters per metadata field, 8 MiB
command stdout (4 KiB for version), 4 MiB stderr and 10/60/180 seconds per
version/inspection/extraction command. POSIX children have file-size limits
during inspection and extraction, plus a 2 GiB address-space limit on Linux.
Existing collection, input, CLI, orchestrator, readiness and writer schemas remain unchanged.

## Phase 3K — Trusted live execution

This experimental command composes the Phase 3J, 3I, 3G and 3F APIs for one
explicitly selected ASS track. It supersedes the manual handoff requirement
only for the new entry point. The collector itself never starts a live run.

```sh
python -m kurina.source_fusion.container_inspect episode.mkv --json
python -m kurina.source_fusion.live_cli episode.mkv --track-id 4 --episode E12 --language en --role Full
```

Choose the MKVToolNix ID from inspection. Supply `--container-sha256` and
`--track-uid` to enforce a previous identification. Language, title and flags
cannot select a track. The collector also accepts a logical `--label`, repeated
`--peer ASS LABEL LANGUAGE` and `--focus LINE`. An optional `--external ASS`
must match the extraction exactly unless `--related` explicitly withholds
track authority. There is no live-to-archive retry.

The default DRY_RUN keeps the candidate in memory. Add both `--publish` and
`--destination private/new.ass` to request publication. Only READY can reach
the Phase 3F no-replace writer. Use a private, owner-managed directory.
A separate `--evidence-output private/new.json` explicitly retains the private
canonical bundle through atomic no-replace installation. Export happens before
orchestration and can remain even if publication fails. It contains sensitive
subtitle evidence. Save the reported pin independently for audit. The original
Phase 3H command remains supported with matching source bytes.

```sh
python -m kurina.source_fusion.cli exact.ass --evidence private/new.json --trusted-sha256 "$PIN"
```

The runner holds the private extraction open and decodes canonical
`source-fusion-input-v1` bytes using the collector's SHA-256 pin and Phase 3H
receipt and schema checks. It compares both evidence representations with
those bytes at handoff. Phase 3G reconstructs and checks the candidate once
against that evidence, evaluates readiness and supplies the same bytes and
assessment to the unchanged guarded writer. The live checks cover source and
attachment digests, peers, renderer binary, MKVToolNix identities and the
original container digest and filesystem identity. They run before readiness,
before invoking the writer and after the attempt. Full container rehashing
can be expensive on large media.

Keep the MKV unchanged during the run. A detected change stops publication.
The MKV and destination are independent filesystem objects. A change first
detected after installation cannot be rolled back safely. RECOVERY_REQUIRED
preserves the execution record and requires inspection before retrying. The
runner never deletes an installed destination. Private extraction and rendering
workspaces are scoped to the operation.

Use `--json` for a `source-fusion-live-run-v1` summary with identity, evidence
pin, readiness, candidate digest and writer outcome when available. It excludes
raw evidence and temporary paths. Exit codes are 0 for READY_DRY_RUN or
PUBLISHED, 2 REVIEW_REQUIRED, 3 BLOCKED, 4 STALE_EVIDENCE, 5 UNSUPPORTED,
6 REFUSED, 7 FAILED, 8 RECOVERY_REQUIRED and 64 for usage errors.

Linux/fontconfig can supply controlled READY evidence. CoreText still permits
descriptor-bound inspection and extraction but cannot supply fresh controlled
authority. No automatic selection, background work, batch execution, normal
menu integration, remux or MKV writing is part of this command.
