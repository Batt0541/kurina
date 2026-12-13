# Source media is immutable

Status: Accepted

## Context

Normalisation and remuxing can change tracks, names and container metadata. In-
place changes would destroy the original evidence needed to retry or verify the
work.

## Decision

Leave source media untouched. Write new files to the local output destination
and treat network storage as read-only by default.

## Consequences

Kurina can validate and retry outputs without altering the source. It needs
local space for the new files and never writes them back to a NAS automatically.

[Master Specification, §2](../MASTER_SPECIFICATION.md)
