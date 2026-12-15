# Source Fusion

Source Fusion is an **approved Kurina capability**. It combines the preferred
video from a Base release with complementary audio and subtitles from Donors.
Integration is opt-in and **EXPERIMENTAL / ISOLATED** on `feature/source-fusion`.
Validated main and the protected remux pipeline remain independent.

The [Master Specification](../MASTER_SPECIFICATION.md) governs this work,
especially §§5, 12, 15–17 and Appendix C. It records validated read-only
prototypes. Phase 1 compares one video pair. Phase 2 independently analyses
ASS tracks from one episode. Both APIs are experimental. Source media is immutable. No CLI, report writer or fusion writer
is registered.

## Phase 1 timeline comparison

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

## Phase 2 subtitle semantics

```python
from pathlib import Path
from kurina.source_fusion.ass import read_ass
from kurina.source_fusion.semantics import Role, analyse

episode = analyse(read_ass(Path("english.ass"), language="en"),
                  read_ass(Path("french.ass"), language="fr"))
sources = episode.evidence_sources(Role.SPECIAL)
reviews = [m for track in episode.tracks for m in track.moments if m.review]
```

Supply already aligned tracks from the same episode with consistent language
codes. This standard-library API returns immutable evidence in memory.
It neither evaluates transplantability nor changes the scanner verdict.

## References

- [Specification](SPECIFICATION.md) explains how to distinguish episode identity,
  timeline compatibility and subtitle meaning.
- [Status](STATUS.md) separates validated results from experiments and open decisions.
- [Test matrix](TEST_MATRIX.md) traces the 0.1.8 behavioural baseline to
  earlier calibration runs and distinguishes historical results from the
  integrated synthetic checks. Original video pairs and complete reports are unavailable.
  The matrix separately records the recovered ASS checks.

Track selection in ordinary remuxing cannot establish donor timing or the
semantic role of individual subtitle events. Keep experiments isolated in
`kurina/source_fusion/` and `tests/source_fusion/`. Do not commit private
subtitle collections, media or user reports.
