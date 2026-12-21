# Kurina

Kurina is a macOS-first media preparation and remuxing tool focused on understanding episodic media, preserving source media, resolving metadata and track choices, and producing canonical library-ready MKV output.

The current development line is **v0.8.x**, where Kurina is moving from accumulated filename/track heuristics toward an evidence-driven discovery, identity, confidence and resolution architecture.

## Current release

**v0.8.2 — Discovery & Matching Pipeline**

The v0.8.2 line adds collection-first discovery: Kurina inventories the selected folder, learns repeated filename grammar across the batch, resolves media kind and provider identity, maps episode identity from shared observations, and only then performs deeper stream analysis and remux planning.

## Core principles

- Source media is immutable.
- Network/NAS media is read-only by default.
- Identity, presentation name, provider metadata and user preference are separate concepts.
- Kurina should form a reasonable baseline, look for contradictory evidence, then **AUTO / ASK / BLOCK** according to confidence and consequence.
- Ambiguity must be explained rather than silently guessed.
- A selected episode may be blocked, but it may never silently disappear from an operation.
- `REMUX SUCCESSFUL` requires closed-loop verification of expected versus actual output.

## Getting started

Start with [`READ ME FIRST.txt`](READ%20ME%20FIRST.txt) and [`PROFILE GUIDE.txt`](PROFILE%20GUIDE.txt).

Kurina currently expects a macOS environment and uses external media tooling such as MKVToolNix. Some deeper inspection/recovery paths can additionally use FFmpeg/ffprobe. TheTVDB credentials are requested interactively and are not stored in this repository.

## Repository history

Every exact source snapshot available from the project conversation has been imported as a chronological Git commit and annotated tag:

`v0.6.2.1` → `v0.8.2`

The original ZIP packages are intentionally **not committed to Git history**; they are kept as GitHub Release assets by the publishing workflow. See [`Docs/RELEASE ARCHIVE.md`](Docs/RELEASE%20ARCHIVE.md).

Kurina's retained changelogs reach back to **v0.3.2**. Full source ZIP snapshots for versions before v0.6.2.1 were not available in the current project workspace, so those earlier versions are documented rather than reconstructed and falsely presented as originals.

## Architecture

See:

- [`Docs/ARCHITECTURE.md`](Docs/ARCHITECTURE.md)
- [`Docs/FOUNDATION AUDIT v0.7.0.md`](Docs/FOUNDATION%20AUDIT%20v0.7.0.md)
- [`Docs/INFERENCE AUDIT v0.8.0.md`](Docs/INFERENCE%20AUDIT%20v0.8.0.md)
- [`Docs/MEDIA IDENTITY RESOLUTION v0.8.1.md`](Docs/MEDIA%20IDENTITY%20RESOLUTION%20v0.8.1.md)
- [`Docs/DISCOVERY AND MATCHING v0.8.2.md`](Docs/DISCOVERY%20AND%20MATCHING%20v0.8.2.md)

## Tests

The latest packaged v0.8.2 build records **204 automated tests** passing. Historical release-specific validation files are retained under `Docs/`.

## Licence

No open-source licence has been selected for Kurina yet. A `LICENSE` file should be added before treating the repository as an open-source distribution.

### v0.8.3 development status

Identity resolution phases 3A–3C are checkpointed. Multiple season and release
groups can contribute episode identities. Missing provider titles are reported
for the affected selections. See the [audit](Docs/IDENTITY_AUDIT_v0.8.3.md)
and [test matrix](Docs/TEST%20PLAN.md). Semantic track review
(3D–3F) is checkpointed. Presentation and selection integrity (3G–3H)
are under review. A titled season folder can carry a repeated season prefix
without changing episode identity. Final integrity checks the original
selection, including files outside Assessment Fix. Unknown streams require
a decision even when every queued operation succeeded.
