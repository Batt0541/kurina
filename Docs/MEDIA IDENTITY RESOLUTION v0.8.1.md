# Kurina v0.8.1 — Media Identity Resolution

## Principle

> **Classification must emerge from evidence; classification must not decide what evidence Kurina is allowed to inspect.**

Before v0.8.1 the top-level workflow used a narrow episodic detector before the
v0.8 reasoning layer ran. If the detector did not see `S01E01`, `Season 1`,
`Episode 01` or `Ep 01`, a new/unconfigured selection could be routed to Movie
mode. That made the decision circular: entering Movie mode then caused numeric
TVDB IDs to be interpreted as Movie IDs.

v0.8.1 moves Media Kind (Series vs Movie) onto the same deterministic inference
vocabulary introduced in v0.8.0.

```text
LOCAL OBSERVATIONS
     ↓
SERIES / MOVIE HYPOTHESES
     ↓
SUPPORT + CONTRADICTIONS
     ↓
AUTO / ASK / BLOCK
     ↓
PROVIDER IDENTITY RESOLUTION
```

## Local baselines

Strong Series evidence includes explicit episode grammar, structural Season
folders, repeated numeric-only filenames, repeated numbered-release grammar and
a high-confidence known Series profile.

A single ordinary media file with no episodic structure is a strong Movie
baseline. A multi-file folder with no coherent episode grammar is intentionally
reviewable because it may be a movie collection or an unusual series release.

The inference is local and read-only. It does not inspect unrelated siblings.

## Arcadia acceptance case

A source such as:

```text
Arcadia of My Youth - Endless Orbit SSX/
  01.mkv
  02.mkv
  ...
  22.mkv
```

should resolve Media Kind = Series before TheTVDB identity resolution runs.
Kurina can then search Series metadata or accept the user's Series ID 79765.

Likewise release names such as:

```text
Arcadia of My Youth - Endless Orbit SSX - 01 [1080p].mkv
Arcadia of My Youth - Endless Orbit SSX - 02 [1080p].mkv
```

provide repeated numbered-release evidence even though the legacy router would
not have seen SxxEyy grammar.

## Entity-aware TVDB IDs

A TVDB integer is not a complete identity by itself. The stable identity is:

```text
(provider = TheTVDB, entity type = Series, ID = 79765)
```

not merely `79765`.

When the user enters a numeric ID, Kurina checks both relevant namespaces. If
only one exists it can be confirmed directly. If both exist, Kurina requires an
explicit Series/Movie choice and does not default to whichever workflow was
active.

If a Series identity is confirmed while the current path happened to be Movie
mode, the folder is rerouted through Series understanding rather than treating
the same number as a Movie ID.

## Provider alias convergence

Exact provider title/alias equality remains the strongest automatic Series
match. v0.8.1 also permits one unique, strongly supported result when the local
folder title is covered across multiple aliases on the same TVDB record.

This is useful when naming ecosystems differ without changing identity. For
example, a record can expose `Endless Orbit SSX` plus `Arcadia of My Youth:
Infinite Course SSX`, while the user's folder uses `Arcadia of My Youth: Endless
Orbit SSX`.

This is not arbitrary fuzzy matching: the candidate must have strong combined
token/similarity support and a clear margin over alternatives.

## Failure UX

A Series hypothesis that cannot be confirmed no longer means Kurina simply
stops or silently flips to Movie. It states that Series identity remains
unresolved and offers a deliberate re-evaluation as Movie media.

The reverse path is also supported through entity-aware manual IDs.

## Migration boundary

v0.8.1 migrates **Media Kind / provider entity routing**. Episode identity
remains the v0.8.0 migrated slice. Track role/selection and assessment issue
modelling remain later extraction targets.

The protected MKVToolNix execution/validation core is unchanged.
