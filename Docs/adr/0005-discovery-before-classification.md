# Discover the collection before classifying files

Status: Accepted

## Context

A number in one filename could identify a series or an episode. Repetition and
variation across the collection help distinguish those roles.

## Decision

Inventory the selected collection once in a Discovery Manifest. Infer shared
filename grammar and reuse that evidence for media classification and episode
matching, with provider corroboration where available.

## Consequences

Downstream stages share one interpretation. In the Albator 84 E01–E22 fixture,
84 stays part of the title while the changing episode marker identifies each
episode.

[Master Specification, §4](../MASTER_SPECIFICATION.md)
