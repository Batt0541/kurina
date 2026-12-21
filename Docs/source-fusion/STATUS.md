# Source Fusion status

The [Master Specification](../MASTER_SPECIFICATION.md) §§12, 15 and 17
distinguishes prototype evidence from production readiness.

| Scope | Status |
|---|---|
| Historical scanner 0.1.8 behavioural baseline | VALIDATED (historical evidence) |
| Historical numerical evidence | PARTIALLY RECOVERED |
| Historical timeline media reproducibility | UNAVAILABLE |
| Integrated Phase 1 implementation | EXPERIMENTAL |
| Integrated Phase 1 synthetic regression validation | PASSED |
| Integrated Phase 1 historical real-media acceptance | UNVERIFIED |
| Historical semantic analyser 0.2.2 | VALIDATED (historical 19/19) |
| Integrated Phase 2 | EXPERIMENTAL |
| Phase 2 synthetic regression suite | PASSED |
| Recovered ASS checks | PASSED for selected behaviours on 11 tracks |
| Exact replay of historical 19/19 | UNVERIFIED (original harness unavailable) |
| Phase 3A physical ASS document model | EXPERIMENTAL, read-only. Byte-identical no-op checks passed on 11 tracks |
| Phase 3B canonical mapping | EXPERIMENTAL, read-only. Proposals checked on 11 tracks |
| Phase 3C in-memory candidates | EXPERIMENTAL. Structural checks and provenance-bound replay passed on 11 tracks |
| Phase 3D sampled rendering | EXPERIMENTAL. Historical rendering UNVERIFIED due to incomplete font context |
| Phase 3D-F1 font authority | EXPERIMENTAL read-only inventory. The original Bleach 12 inventory left episodes 01 and 13 UNKNOWN. Phase 3E separately evaluates the three recovered packs with episode-local provenance. Historical rendering remains UNVERIFIED. |
| Phase 3D-F2 renderer diagnostics | EXPERIMENTAL. Isolated synthetic probes only. Historical rendering remains UNVERIFIED. |
| Phase 3D-F3 recovered fonts | EXPERIMENTAL sampled transformation. Four controlled matches without observed fallback, six with fallback, one related revision. Authored rendering remains UNVERIFIED. F3 alone cannot authorise publication. |
| Phase 3E readiness | EXPERIMENTAL, read-only gate for one exact candidate. Authored-font equivalence remains UNVERIFIED. The gate performs no filesystem publication. |
| Phase 3E-R1 rendering-input identity | EXPERIMENTAL, read-only. Four candidates READY for the sampled transformation claim, seven REVIEW. Duplicate attachment UIDs remain provenance-distinct and F1 remains unchanged. Historical authored-font equivalence is UNVERIFIED. ASS writer BLOCKED. |
| Phase 3E-R2 controlled fallback | EXPERIMENTAL, read-only. Six READY and five REVIEW for sampled transformation preservation. Missing authored fonts remain unresolved. F1 unchanged, historical authored-font equivalence UNVERIFIED, ASS writer BLOCKED. |
| Phase 3E-R3 confirmed absence | EXPERIMENTAL, read-only. Eight READY and three REVIEW for sampled transformation preservation. French Forced in episodes 12 and 13 retains F1 UNKNOWN. Historical authored-font equivalence UNVERIFIED. |
| Phase 3E-R4 Bleach 01 English | Read-only diagnostics. Both English documents retain REVIEW for distinct Candara inputs and unresolved glyphs under substitution. French Full retains its independent provenance issue. Eight READY, three REVIEW. Authored appearance UNVERIFIED. |
| Phase 3E-R5 Bleach 01 French Full | Strong revision lineage, distinct from recovered track 5. Exact association still required. REVIEW, F1 PARTIAL. Eight READY and three REVIEW overall. Authored-font equivalence UNVERIFIED. |
| Phase 3F guarded ASS publication | EXISTS — EXPERIMENTAL / ISOLATED. Linux validation passed. Native macOS writer unit tests passed. The revised CoreText acceptance run remains OUTSTANDING. A provider skip supplies no historical publication proof. READY only, exact validated bytes, explicit destination and atomic no-clobber installation. Eight historical temporary publications and three refusals. No normal CLI, MKV or stable remux integration. |
| Fusion write path | NOT VALIDATED |

See the [test matrix](TEST_MATRIX.md) for the provenance and limits of each result.

## 1. VALIDATED

Historical prototypes only.

- Timeline Compatibility Scanner 0.1.8 provides read-only evidence. It can
  recognise the same episode and still withhold fusion.
- Semantic subtitle analyser v0.2.2 passed 19/19 read-only regressions on
  Bleach episodes 1, 12 and 13 for semantic grouping and reporting.

## 2. EXPERIMENTAL

- Integrated Phase 1 compares a single pair of local videos. Synthetic tests
  exercise the implementation. Private real-media acceptance remains outstanding.
  The scanner does not process subtitle or audio tracks.
- Integrated Phase 2 reads standalone ASS. The [test matrix](TEST_MATRIX.md)
  records differences from 0.2.2 in grouping and event counts.
  The recovered set informed development and is not an independent blind test.

- Source Fusion is approved and remains **EXPERIMENTAL / ISOLATED** from
  validated main. Opt-in integration belongs on `feature/source-fusion`.
- Scanner thresholds, fingerprint coverage and subtitle heuristics need
  continued calibration. Piecewise alignment provides diagnostics only.

## 3. NOT YET VALIDATED

- Single-episode fusion writing, automatic correction during output and batch writing.
- Lossless writable ASS canonicalisation into `KRN.*` and universal restyling.
- Automatic structural repair. Discontinuities remain REVIEW.

## 4. OPEN QUESTIONS

- What exact evidence will qualify the first SAFE or AUTO-FIXABLE output?
- What segmentation and quality criteria could justify piecewise repair?
- How should ASS serialisation, fonts, attachments and idempotence be verified?
- Which SRT semantics can be inferred safely? How should generated ASS be identified?
- What visual and accessibility rules should define Universal Kurina Style?
- Should navigation be contextual or use a dedicated entry?

## Phase 3G — experimental / isolated

Single-ASS orchestration defaults to DRY_RUN. Only explicit PUBLISH with a
destination and a current READY assessment invokes the guarded writer.
Linux/fontconfig supplies the controlled historical baseline (8 READY,
3 REVIEW). CoreText remains unsupported for fresh controlled isolation.
Native Phase 3G acceptance is outstanding. Historical authored-font
equivalence remains UNVERIFIED. No automatic, batch, CLI, MKV or stable
pipeline integration exists.

## Phase 3H — experimental manual CLI

`python -m kurina.source_fusion.cli` adapts one externally pinned private
evidence bundle and ASS to Phase 3G. DRY_RUN is the default. Explicit
PUBLISH requires a destination and READY. Optional JSON reports use
source-fusion-cli-v1. No normal menu, Remux, MKV, automatic invocation,
evidence generation or production batch integration. Linux/fontconfig
remains authoritative for the 8 READY and 3 REVIEW historical baseline.
CoreText fails closed for fresh isolation. Native macOS Phase 3H validation
is outstanding. Historical authored-font equivalence remains UNVERIFIED.

## Phase 3I — experimental evidence collection

Manual single-document inspection and explicit private JSON generation exist.
The collector reads standalone ASS and trusted MKVToolNix extraction packs,
with optional read-only hashing of the original MKV. No live extraction,
global font installation, ASS publication, automatic chaining, stable menu,
Remux, MKV output, batch or background integration. Phase 3H consumes the
unchanged source-fusion-input-v1 transport with an independent pin.
Linux/fontconfig is authoritative for controlled historical collection.
Fresh CoreText isolation remains unsupported. Native macOS collection
validation is outstanding. Historical authored-font equivalence is UNVERIFIED.

## Phase 3J — Experimental live evidence

Manual inspection, explicit subtitle and attachment extraction, live collector
input and separate Phase 3H dry-run consumption exist. Linux synthetic live
acceptance passed. Original historical MKVs were unavailable. Archived evidence
remains 8 READY and 3 REVIEW. Historical authored-font equivalence remains
UNVERIFIED. Native macOS inspection and extraction passed after 3J.1. CoreText cannot
establish controlled isolation. Stable remux, MKV injection, automatic selection,
publication from collection, background and batch execution remain outside this path.

## Phase 3K — Experimental manual live chain

The standalone live runner exists. DRY_RUN is the default. ASS publication
requires explicit intent, an explicit destination and READY. Optional private
evidence export and the separate Phase 3H route remain supported. Stable
Kurina and remux remain isolated.

Phase 3K Linux synthetic dry-run and exact-byte publication passed.
The simulated CoreText gate refuses fresh controlled
publication. Native Phase 3K execution has not been verified here.
Historical live MKVs remain unavailable. Archived readiness remains 8 READY
and 3 REVIEW. Historical authored-font equivalence remains UNVERIFIED.
