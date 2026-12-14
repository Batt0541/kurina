# Source Fusion

Source Fusion is an **approved Kurina capability**. It combines the preferred
video from a Base release with complementary audio and subtitles from Donors.
Integration is opt-in and **EXPERIMENTAL / ISOLATED** on `feature/source-fusion`.
Validated main and the protected remux pipeline remain independent.

The [Master Specification](../MASTER_SPECIFICATION.md) governs this work,
especially §§5, 12, 15–17 and Appendix C. It records validated read-only
prototypes. Phase 1 now provides an experimental Python API for one local
video pair. Source media is immutable. No CLI, report writer or fusion writer
is registered.

```python
from pathlib import Path
from kurina.source_fusion import compare

result = compare(Path("base.mkv"), Path("donor.mkv"))
print(result.identity.verdict, result.timeline, result.blocking_reasons)
```

Use `Source(path, episode, season)` from the same package to supply previously
resolved numbering instead of filename hints. FFmpeg must be on PATH.
`ScanError` means decoding failed and processing must stop. A successful
`safe_to_continue` permits further analysis only. It never authorises a write.

- [Specification](SPECIFICATION.md) explains how to distinguish episode identity,
  timeline compatibility and subtitle meaning.
- [Status](STATUS.md) separates validated results from experiments and open decisions.
- [Test matrix](TEST_MATRIX.md) traces the 0.1.8 behavioural baseline to
  earlier calibration runs and distinguishes historical results from the
  integrated synthetic checks. Original media and complete reports are unavailable.

Track selection in ordinary remuxing cannot establish donor timing or the
semantic role of individual subtitle events. Keep experiments isolated in
`kurina/source_fusion/` and `tests/source_fusion/`. Do not commit private
subtitle collections, media or user reports.
