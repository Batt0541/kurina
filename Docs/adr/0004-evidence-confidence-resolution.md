# Resolve evidence and contradictions explicitly

Status: Accepted

## Context

Filename, collection and provider evidence can disagree. A single score can
conceal a contradiction that makes an automatic choice unsafe.

## Decision

Start with a baseline hypothesis. Retain supporting and contradictory evidence,
assess risk and confidence, and record a resolution with an explicit action.

## Consequences

AUTO proceeds on sufficient evidence. ASK requests a user decision when
ambiguity remains. BLOCK stops an unsafe operation and explains the specific
conflict and what must change.

[Master Specification, §3](../MASTER_SPECIFICATION.md)
