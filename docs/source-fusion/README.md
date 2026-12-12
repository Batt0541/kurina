# Source Fusion

**Experimental, inactive.** This area reserves space for subtitle research.
There is no command, configuration switch or automatic processing. Future
experiments must require explicit invocation and leave original media intact.

## What exists on main at b765ff6

[Kurina’s architecture](../../Docs/ARCHITECTURE.md) and its assessment reports
credit Source Fusion for report presentation. No subtitle fusion prototype,
research bundle or reference output was available for this review.

The [compatibility runtime](../../kurina/engine/runtime.py) works at track level.

1. `subtitle_role_evidence` scores forced versus full subtitles. For example,
   a track name containing “signs” or “karaoke” contributes forced evidence.
   This tells us little about any individual line in a mixed track.
2. `review_subtitle_source_variants` and saved policies help resolve competing
   tracks. The [EpisodePlan](../../kurina/domain/media.py) associates roles
   with selected tracks.
3. `build_mkvmerge_command` selects track IDs and sets metadata. `process_plan`
   and `validate_output` handle processing and verification. None of these
   steps establishes which source has the best text or timing for a given cue.

## Proposed experiment boundary

Keep research in `kurina/source_fusion/` and fixtures and tests in
`tests/source_fusion/`. The remux engine, adapters and normal CLI must remain
independent of this package. Start with standalone subtitle inputs and separate
candidate outputs. Do not write to episode plans, profiles or the media library.

## Gaps to investigate

| Goal | Question for the prototypes |
| --- | --- |
| Analyse multiple sources | Which formats are supported, and how are events traced to their original track and cue? |
| Identify semantic roles | How are primary and secondary dialogue, signs, special dialogue and attack names distinguished when they overlap? |
| Recognise songs | How are opening lyrics, opening translations, ending lyrics and ending translations distinguished from each other and from dialogue? |
| Combine strengths | Can one track supply text while another supplies timing or typography? How are split lines, drift, duplicates and ambiguous matches handled? |
| Preserve timing and styling | Which timestamps, layers, positioning, inline overrides and karaoke timing must survive export? How are differences measured? |
| Canonicalise output | Which KRN.* styles already exist, and how are conflicting source definitions mapped without losing appearance? |

## Before implementing behaviour

Inventory supplied research, entry points, dependencies, example inputs and
expected outputs. Trace one representative scene through each prototype.
Record observed role names, style mappings, conflict rules and failure cases
here. Compare those findings with the questions above before choosing APIs or
style names. Capture representative examples as regression fixtures with
permission to redistribute them. Keep the existing remux suite passing.
