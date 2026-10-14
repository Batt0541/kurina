# Kurina v0.8.2 — Discovery & Matching Pipeline

## Why this release exists

v0.8.1 moved Series-vs-Movie classification onto the Evidence / Confidence /
Resolution model, but the first implementation still interpreted filenames too
locally. The real-world Albator 84 release exposed the weakness:

```text
Albator 84/
  albator 84 E01 Multi VF VOSTFR V2.mkv
  albator 84 E02 Multi VF VOSTFR V2.mkv
  ...
  albator 84 E22 Multi VF VOSTFR V2.mkv
```

A per-file parser sees several numbers in every filename (`84`, `01`, `2`) and
cannot safely know which one is the episode number. A collection-first scanner
can see that `84` and `V2` never change while `E01 ... E22` changes exactly once
per file in a coherent sequence.

v0.8.2 therefore establishes a new rule:

> **Understand the collection before interpreting an individual file.**

## Stage 1 — Discovery

Every Remux / Assess selection now begins with one cheap filesystem-only pass.
Kurina recursively inventories supported media paths and filename structure
before it opens an MKV container or chooses a Series/Movie workflow.

The resulting `DiscoveryManifest` is a shared observation snapshot containing:

- selected root;
- discovered media paths;
- relative paths and filename stems;
- numeric spans observed in each filename;
- a repeated batch filename grammar when one can be inferred safely.

Discovery performs no `mkvmerge`, `ffprobe`, Terminal prompts or mutations.

## Stage 2 — Batch grammar inference

Kurina compares filenames as a population rather than independently.

For the Albator release it learns:

```text
albator 84 E{episode} Multi VF VOSTFR V2
```

The inference is based on facts such as:

- 22/22 files share the same release shape;
- numeric slot 1 (`84`) is invariant;
- numeric slot 2 varies from 01 to 22;
- numeric slot 3 (`V2`) is invariant;
- the changing values are unique and contiguous;
- the changing slot is consistently preceded by `E`.

Changing year/resolution dimensions are explicitly rejected as episode-ordinal
candidates so a film collection does not become a Series merely because years or
resolutions differ.

## Stage 3 — Media Kind

Media Kind consumes the Discovery Manifest rather than reparsing filenames with
its own private grammar.

A coherent repeated episode-ordinal grammar is strong Series evidence. A single
ordinary feature file remains strong Movie evidence. A heterogeneous multi-file
folder without a coherent episodic grammar remains reviewable rather than being
forced into either type.

For the real Albator grammar, Media Kind resolves Series automatically before a
provider profile exists.

## Stage 4 — Provider matching

Once the local Series hypothesis is established, Kurina resolves the Series
identity as before. Stable provider identity remains separate from local naming
and presentation.

Provider metadata then feeds evidence back into episode mapping. For example:

```text
Local discovery:  22 inferred episode ordinals
Provider order:   22 regular episodes
```

is useful corroboration. Exact count agreement is never required for partial
batches; fewer local files can still be a valid subset.

## Stage 5 — Episode identity

The episode identity layer consumes the same Discovery Manifest.

With no structural Season folder:

```text
E01 -> absolute 1
E22 -> absolute 22
```

The provider episode map then converts those stable ordinals to the selected
library representation (for example S01E01 ... S01E22).

Inside a structural Season folder:

```text
Season 03/
  Show E01.mkv
```

means S03E01 rather than absolute Episode 1.

`E01`, `Ep01`, `Episode 01`, SxxEyy and 1x01 remain explicit grammar, but the
batch grammar lets Kurina handle release patterns it has never been explicitly
programmed to recognise.

## Red flags remain claim-scoped

A baseline interpretation is not accepted blindly. Provider contradictions can
block only the affected claim/file:

- inferred ordinal exceeds provider episode range;
- duplicate files claim the same episode identity;
- structural Season context maps to a provider episode that does not exist;
- embedded metadata explicitly names a different configured series.

Absence of redundant evidence is not itself a contradiction.

## Shared observation boundary

v0.8.2 removes another source of inconsistent reasoning: Media Kind and Episode
Identity now reuse the same Discovery Manifest (or a filtered view of the same
already-discovered paths after profile-aware extra filtering).

This prevents one layer from saying “Series” while another uses a different
filename grammar and says “unidentified”.

## What remains intentionally unchanged

This release does not rewrite the validated processing engine. Track selection,
mkvmerge command construction, output validation, batch integrity, source
immutability, NAS read-only policy, Recovery and presentation preferences retain
their established behaviour.

The protected processing functions remain source-identical to the uploaded
v0.8.1 baseline.

## Next migration targets

The Discovery Manifest is intended to become the shared input to more Kurina
reasoning over time. Track-role inference, provider matching explanations and
Assessment issue grouping still contain specialised logic that can progressively
move onto the common Evidence / Resolution vocabulary without a ground-up rewrite.
