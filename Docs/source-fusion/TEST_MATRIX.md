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
