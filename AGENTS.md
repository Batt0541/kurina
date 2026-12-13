# Working on Kurina

## Sources of truth, in priority order

1. `Docs/MASTER_SPECIFICATION.md` defines intended product behaviour and principles.
2. Accepted records in `Docs/adr/*.md` explain architectural decisions and rationale.
3. `tests/` provides executable regression evidence.
4. Source code shows the current implementation.
5. `Changelogs/` and GitHub Releases document release history.
6. Git tags identify immutable released versions.

Never silently choose between contradictory sources. Cite both, explain the
impact and flag the decision needed before changing the disputed behaviour.

## Changes and validation

- Preserve validated behaviour unless the task explicitly changes it. Add
  regression tests for every behavioural change.
- Protect remux command construction, output validation and plan execution.
  Review the guards in `tests/test_v05.py`. Never refresh hashes just to pass CI.
- Run `bash scripts/release.sh --check` from the repository root before
  submitting behavioural changes. Report failures and any checks skipped.

## Safety and policy

- Source media is immutable. Write new local outputs and treat NAS sources
  as read-only by default.
- Explicit user editorial policy outranks heuristics and provider suggestions.
- When blocking an operation, explain why and what would allow it to proceed.
- Never commit credentials, user reports, personal paths, caches, MKV media
  or private subtitle collections.
- Never rewrite published Git history or move or delete published tags.
