# Source Fusion test matrix

## Recorded read-only evidence

These outcomes come from the [Master Specification](../MASTER_SPECIFICATION.md)
§12. The prototype suites and private media are absent from this checkout.
Kurina’s normal validation does not reproduce these results.

| Tool and fixture | Validated result |
|---|---|
| Scanner 0.1.8 · Bleach 122 | SAFE same-timeline comparison |
| Scanner 0.1.8 · City Hunter | SAFE subtitle transplantability with required ASS fonts available |
| Scanner 0.1.8 · Bleach 215 | Incompatible pair. Downstream timing analysis gated. |
| Scanner 0.1.8 · Bleach 221 | Same episode likely despite numbering differences. Fusion remains REVIEW. |
| Analyser v0.2.2 · Bleach 1, 12, 13 | 19/19 semantic grouping and reporting regressions. English provided stronger Secondary/Concurrent evidence and French stronger Special evidence. Cross-language Special promotion validated on this material. |

**Bleach 221 is the canonical complex stress fixture.** Absolute episode 221
resolved as `SAME_EPISODE_LIKELY` with 86% visual identity (`STRONG_MATCH`).
Confident visual coverage was 47.99% (`STRONG_PARTIAL_CORE_MATCH` /
`PROMISING_BUT_COMPLEX`). Four major local structural changes and persistent
residual discontinuities kept audio and subtitles in REVIEW. No automatic
fusion or piecewise repair occurred.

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
