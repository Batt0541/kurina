# Source Fusion

Source Fusion is an **approved Kurina capability**. It combines the preferred
video from a Base release with complementary audio and subtitles from Donors.
Integration is opt-in and **EXPERIMENTAL / ISOLATED** on `feature/source-fusion`.
Validated main and the protected remux pipeline remain independent.

The [Master Specification](../MASTER_SPECIFICATION.md) governs this work,
especially §§5, 12, 15–17 and Appendix C. It records validated read-only
prototypes. This branch contains package and test scaffolding only. There is
no active fusion command or validated write path. Source media is immutable.

- [Specification](SPECIFICATION.md) explains how to distinguish episode identity,
  timeline compatibility and subtitle meaning.
- [Status](STATUS.md) separates validated results from experiments and open decisions.
- [Test matrix](TEST_MATRIX.md) records fixture outcomes and promotion gates.

Track selection in ordinary remuxing cannot establish donor timing or the
semantic role of individual subtitle events. Keep experiments isolated in
`kurina/source_fusion/` and `tests/source_fusion/`. Do not commit private
subtitle collections, media or user reports.
