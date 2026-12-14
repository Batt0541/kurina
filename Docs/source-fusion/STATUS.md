# Source Fusion status

The [Master Specification](../MASTER_SPECIFICATION.md) §§12, 15 and 17
distinguishes prototype evidence from production readiness.

| Scope | Status |
|---|---|
| Historical scanner 0.1.8 behavioural baseline | VALIDATED (historical evidence) |
| Historical numerical evidence | PARTIALLY RECOVERED |
| Historical real-media reproducibility | UNAVAILABLE |
| Integrated Phase 1 implementation | EXPERIMENTAL |
| Integrated synthetic regression validation | PASSED |
| Integrated historical real-media acceptance | UNVERIFIED |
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
  There is no audio, subtitle, font, track-selection or output processing.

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
