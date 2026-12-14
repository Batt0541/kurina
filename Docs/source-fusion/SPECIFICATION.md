# Source Fusion specification

This summary of the [Master Specification](../MASTER_SPECIFICATION.md)
§§5 and 12 and Appendix C describes intended behaviour. The [status](STATUS.md)
defines the limits of existing validation.

## Pair episodes before comparing timelines

Reuse collection discovery and episode resolution to match a Base with one
or more Donors. Preserve identity evidence separately from presentation names.
The Base supplies the authoritative video timeline. Each Donor supplies
candidate tracks and its video serves as the Bridge to the Base.

A correct episode match permits comparison only. Compare perceptual video
fingerprints across the beginning, middle and end, sampling near scene changes.
FPS and duration alone cannot establish compatibility. Video evidence cannot
guarantee lip sync for every dub.

## Evaluate each Donor independently

| Timeline evidence | Eligibility for a future write experiment |
|---|---|
| MATCH | Compatible within accepted tolerance. No timing correction needed. |
| OFFSET | High-confidence constant shift may permit deterministic timestamp delay. |
| DRIFT | Stable linear divergence may permit deterministic timestamp scaling at high confidence with residuals within tolerance. |
| CUT DIFFERENCE | Structural cuts or inserts remain REVIEW. Block automatic import of affected audio and subtitles. Piecewise alignment is diagnostic only. |
| INCOMPATIBLE | Reject import for a different edit, wrong episode or insufficient evidence. |

Show identity confidence, timeline verdict, evidence, correction and proposed
track map per episode and Donor. Explain failed gates and display **NOT SAFE
FOR AUTO-FUSION**. Never trust donor timestamps before establishing the timeline.

## Preserve editorial choices and subtitle meaning

Prefer equivalent good Base tracks. Apply explicit user policy before heuristics,
including language, original-language protection, roles and default/forced flags.
A track flag cannot determine the meaning of every event. Use cross-language
evidence to recognise complementary roles while preserving authored timing and styling.

| Canonical semantic target | Meaning |
|---|---|
| `KRN.Dialogue.Primary` | Main dialogue |
| `KRN.Dialogue.Secondary` | Secondary dialogue. Concurrency is a relationship between events. |
| `KRN.Dialogue.Special` | Special speech such as named attacks, techniques or spells |
| `KRN.Extra` | Signs, labels, effects and other meaningful extras |
| `KRN.OP.Romaji`, `KRN.OP.Kanji`, `KRN.OP.Translation` | Opening lyrics and translations |
| `KRN.ED.Romaji`, `KRN.ED.Kanji`, `KRN.ED.Translation` | Ending lyrics and translations |

The `KRN.*` namespace defines meaning. Prove lossless ASS canonicalisation
before applying any universal visual style.

## Plan before writing

Record each track’s origin, transformation and evidence. Read directly from
Donor containers where possible. Keep originals immutable and NAS sources
read-only by default. The [first write experiment](TEST_MATRIX.md) is limited
to one episode. Batch execution requires separate acceptance.

For a future batch, preflight all episodes. Skip and report a missing Base.
A missing Donor may leave a safe Base INCOMPLETE. Reuse decisions only for
matching signatures and timing evidence. Resolve blockers before execution
and reconcile every expected identity before reporting success.
