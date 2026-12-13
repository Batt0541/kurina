# Explicit user policy outranks heuristics

Status: Accepted

## Context

Track availability varies between batches. A heuristic may favour a newly
discovered subtitle variant over the one the user selected.

## Decision

Apply explicit editorial choices and profile policy within their defined scope.
Use heuristics to inform unresolved choices. Never silently override a saved
preference.

## Consequences

When the preferred variant is missing, strict mode blocks fallback. Allow-
fallback mode may select a compatible alternative and must report the
substitution.

[Master Specification, §5](../MASTER_SPECIFICATION.md)
