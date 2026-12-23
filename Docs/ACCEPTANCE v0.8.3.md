# Kurina v0.8.3 — native macOS acceptance

**Final release.** Automated validation passed 384 tests. Native macOS acceptance passed on the frozen implementation `8a433abd9ba4844fcdf9c2cf64c8ee64071f66e8`.

| Native evidence | Result |
|---|---|
| Omega | 97 selected, resolved, planned, processed and verified. Zero unresolved, review, blocked, deferred or failed. Selection coverage, identity, translation, track policy and output validation passed. |
| Provider boundary | 51 → S09E51 and 52 → S10E01 |
| Lost Canvas | 26 selected, resolved, processed and verified |
| RC6 naming | Passed with structural context in season folders and clean episode filenames |

**Deferred to v0.8.4.** Clarify managed-series totals versus current processing-batch counts after remux. An assessment of 123 managed episodes can accompany a batch ledger of 26/26. The ledger determines batch success.

The following procedures are retained for reproduction. They do not imply a native run of every automated scenario.

## RC6 naming check only

RC5 native acceptance recorded 97 Omega episodes selected, resolved, translated, processed and verified. Keep that evidence. The full collection checks below are historical reference for this naming retest.

1. Use isolated local copies of four identified episodes with the same cache and titled season folders. Keep the originals untouched. No full batch remux is needed.
2. Confirm unchanged episode codes and folder labels. Expect these filenames.

   - `Saint Seiya s09e01 - Seiya Saves My Life! Legendary Saint Fighter's Resurrection!.mkv`
   - `Saint Seiya s10e01 - A New Cloth! Fly, New Pegasus!.mkv`
   - `Saint Seiya s07e01 - Promise.mkv`
   - `Saint Seiya s04e02 - Lamentation Triad.mkv`

3. Assess each redundant variant separately. Expect NEEDS NORMALISATION and the canonical filename above. Reassess the canonical copies with otherwise compliant tracks. Require COMPLIANT and a clean managed naming audit. Record any discrepancy.

## Run Kurina

1. Unzip the candidate into a new local folder. Keep v0.8.2 separate.
   Use your normal Kurina Python and MKVToolNix setup. Record macOS version,
   active profile, provider order, regional preferences and any remembered
   decisions. Settings and report storage can be shared across builds.
2. Open **RUN_KURINA.command**. Confirm **KURINA v0.8.3**. Test one
   collection per session. Use the original source folder, a downloaded
   batch scope and a fresh, separate local destination for each collection.
   Keep the source read-only. Do not approve in-place renames or overwrite
   earlier results. If the planned destination already contains files, stop.
3. Assess first, then use normal Remux on the same selection. Save any ASK
   prompts, decisions and warnings. Stop before processing if identities,
   planned omissions or paths are unsafe. Save the original assessment before
   any reassessment. Keep the final integrity report and processing log.
   Save Terminal scrollback with Command-S per run. Redact secrets before sharing.
4. Check the original denominator even if using Assessment Fix. A smaller
   successful queue cannot certify omitted files. Record failures as observed.

## Collection checks

**Saint Seiya — Hades.** Select the parent of Season 4 - Hades Chapter - Sanctuary
(13), Season 5 - Hades Chapter - Inferno (12) and Season 6 - Hades Chapter -
Elysion (6). Require 31 selected, 31 identities and 31 accounted for, with
13/13, 12/12 and 6/6 verified for a clean run. Inspect every audio and
subtitle disposition. Insufficient language evidence must prompt review.
Confirm verified French/full ASS only for compatible cohort or season matches.
Check retained ASS, fonts and other attachments. Expect
`Season 4 - Hades Chapter - Sanctuary/Saint Seiya s04e02 - Lamentation Triad.mkv`
without a repeated season label.

**Cyberpunk: Edgerunners.** Expect Cyberpunk Edgerunners without [Judas],
automatic provider matching when supported and S02E01–S02E10 even without
season folders. Check all Spanish alternatives and the configured Spain
preference. If SPA is evidenced as es-ES and SPA-LA as es-419, expect automatic
Spain selection. Generic SPA must prompt a choice. Record the intended source
ID per file and the disposition of each alternative. Require 10/10 and verify
the intended audio payload below.

**THE GHOST IN THE SHELL.** Expect the exact series name without [Ironclad]
and S01E01–S01E10. An untranslated unselected Special may warn but must not
block 10/10. If a selected title is missing, keep its identity and require
naming review only there. Record that partial result. Mark any provider case
not encountered as unobserved.

## Collect local evidence

In Terminal type `cd `, drag in the unzipped RC folder and press Return.
Use a new evidence folder outside the repository. Replace each quoted path
with the actual collection root. Finder drag-and-drop also supplies paths.
Run each comparison only after outputs exist.

```bash
E=$(mktemp -d "$HOME/Desktop/Kurina-v0.8.3.XXXXXX")
open "$E"
python3 -m scripts.v083_acceptance ass "/source/Hades" "/output/Hades" > "$E/Hades.json"
python3 -m scripts.v083_acceptance audio "/source/Cyberpunk" "/output/Cyberpunk" > "$E/Cyberpunk.json"
python3 -m scripts.v083_acceptance inventory "/source/Ghost" "/output/Ghost" > "$E/Ghost.json"
open "$HOME/Library/Application Support/Kurina/Reports"
```

The helper scans separate MKV trees recursively. Use only this run's files.
Check source/output counts (31, 10, 10) and investigate extras, skipped
symlinks or missing files. An error or empty JSON means incomplete evidence.
Use the same MKVToolNix installation for both sides. Ensure mkvmerge and
mkvextract are on PATH and temporary space is available for the largest
extracted track. The helper extracts one track at a time into a temporary
directory removed on normal exit or handled failure. It never uploads files.

- For each retained ASS, require a SHA-256 match to the correct output
  episode and track under `matches`. Both sides use ordinary mkvextract ASS
  export, comparing the same representation including event timing. Investigate
  unequal exports before attributing loss. Preserve mismatch evidence.
- Audio mode hashes all audio with mkvextract --fullraw (including codec
  private data). Check the intended Spanish source against the installed ID.
  Unselected alternatives need not match. Multiple identical payloads cannot
  prove which copy was used. A hash alone does not establish language or sync.
- Require `same_attachment_inventory` for the relevant matches. Compare names,
  MIME types, sizes and multiplicities. This does not certify font bytes or
  rendering. Spot-check playback, subtitle timing and audio on the Mac.

## Return one evidence ZIP

In the open evidence folder add per-series subfolders with the saved Terminal
logs, Assessment HTML, Processing log, final integrity report and Technical
diagnostics from the matching run under Reports. Include the three JSON files,
a short note with RC version, candidate ZIP checksum, environment and decisions,
and any failure messages. Review paths, credentials and private metadata.
Exclude all media, extracted tracks, fonts, caches and databases. In Finder
choose Compress on the evidence folder and return only that ZIP for review.

## RC2 retest on macOS

Use separate clean destinations for the two Hades releases and each decision
path. Keep the RC1 archive and reports separate.

1. Repeat the 31-file Yomi check above. For the Chapter release, select the
   Hades parent containing Sanctuary, Inferno and Elysium. Record the single
   mapping preview when the global order competes. Confirm only if 001, 014
   and 026 start S04, S05 and S06 respectively. Check the final 13/12/6
   distribution. If labels are unavailable, expect review. Stop on any
   unconfirmed Season 1 mapping.
2. On two French subtitle candidates, choose Keep all in Assessment, then
   Remux. Repeat from a fresh Assessment with the choice deferred to Remux.
   Expect one decision per matching set, both tracks retained, and compliant
   output reassessment. Check both payloads and attachment inventory. Launch
   a separate Remux starting at S01E01 to check independent baseline review.
3. Check invalid scope input (2) reprompts before a valid E/S/C/B response.
   Check Subtitle and Audio labels. Repeat the regional Spanish and provider
   checks above. Record any missing, extra or changed candidates.
4. Save the final integrity report and session verdict for each run. Include
   a cancelled run. Compare selection, identity, track policy and output
   validation with the action history. Return the evidence ZIP described
   above without the database, private media or credentials.

## Native episode order retest

1. Assess the original six-season Saint Seiya release together. Record the selected provider order, season lengths and episode IDs. Confirm 15 + 16 + 10 + 32 + 25 + 16 = 114 source files.
2. Inspect the batch preview against actual provider titles and boundaries. Check S04E32 at 73, S05E01 at 74, S06E01 at 99, S06E02 at 100 and S06E16 at 114. Decline once and verify no writes. Stop on any ambiguity.
3. Reassess, approve only a correct proposal and use Remux in the same session. Expect no repeated numbering question. Check all 114 canonical destinations, original coordinates, track policy, output validation and unchanged sources. Record the numbering and execution results separately.
4. Repeat with a partial season and with exact provider numbering. Verify unresolved offsets prevent writes and literal numbering needs no translation. Repeat DBGT, Yomi, Hades Chapter and Cyberpunk controls.

## Native scoped numbering retest

Use separate fresh destinations and preserve the original media. Record the chosen order, cached season names, counts and IDs. Test the original release folders and existing canonical-folder copies independently.

1. Assess Omega. Check for one collection preview with 97 selected, 97 mapped and zero unresolved. Verify positions 1, 51, 52 and 97 against S09E01, S09E51, S10E01 and S10E46 in the expected catalogue. Reject any proposal starting at the parent series premiere. Verify actual titles before approval.
2. Assess Lost Canvas. Confirm both groups start at 01 and map to S07 and S08 with 13 each. The canonical folders should require no translation. Check all 26 identities.
3. Check a second-group subset and a missing ordinal. Verify that 53 remains S10E02. Stop on unclear scope, conflicting titles or an incorrect destination. Preserve the review reason and provider labels.
4. After confirming a correct mapping, check the same-session Remux handoff, final selection denominator, track decisions, output validation and source immutability. Repeat the earlier release and collection controls. Synthetic tests cannot establish native acceptance.

## RC5 provider window reference

Use the original cache with weak season labels. Record the selected series, provider order, regular season lengths and candidate ranges. Assess the original Omega release folders and existing Season 09/10 copies independently. Inspect PROVIDER WINDOW SEARCH and check the actual titles at positions 1, 51, 52 and 97. Expect one proposal covering 97/97 and no whole-series fallback. If alternatives tie, preserve the report and stop before writing.

Approve only a verified range. Confirm the same-session Remux handoff reuses the decision, then verify all 97 outputs against the original selection, track policy and source immutability. Repeat the Lost Canvas reset and earlier release controls only for a full regression run.
