# Verify batch integrity by episode identity

Status: Accepted

## Context

A successful remux of one episode says nothing about a missing sibling. Even
matching file counts can conceal duplicate identities.

## Decision

Resolve blockers before execution. Record a terminal state for every expected
item. Report batch success only when validated outputs and already-compliant
items account for the expected identities.

## Consequences

Blocked, failed, unresolved and skipped items remain visible in the summary. A
partial batch must preserve existing siblings and cannot claim success while
expected identities are missing.

[Master Specification, §11](../MASTER_SPECIFICATION.md)
