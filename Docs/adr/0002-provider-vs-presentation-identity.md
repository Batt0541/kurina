# Separate provider identity from presentation

Status: Accepted

## Context

A provider title can contain a year that distinguishes two series or use a
language the user does not want in the library.

## Decision

Preserve raw titles and stable provider IDs for matching, caches and episode
ordering. Resolve identity before applying Kurina’s presentation policy to
filenames, folders and reports.

## Consequences

For example, the year in Sugar (2024) remains available for matching while the
library name becomes Sugar. Provider refreshes must preserve confirmed naming
choices.

[Master Specification, §4](../MASTER_SPECIFICATION.md)
