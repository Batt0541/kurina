# Identity and content resolution audit

Baseline 5075db0568aa744096bc9f6380a175cfe5d014d6. The target and main
pointed to the same commit, also the common ancestor with feature/source-fusion.
The tracked tree was clean. The older branch exposes an existing private
local-fixtures directory as untracked. Baseline pytest and release checks
passed 204 tests each. CI repeats the release check on macOS with Python 3.12.

## Findings before implementation

- **3A**. Remux and Assessment route through media kind, filename identity,
  profile aliases and folder context. series_identity_from_filename stripped
  opening brackets before clean_series_identity_text could recognise a group.
  Both reported broken prefixes reproduced. Consensus rescanned up to 250
  files. TVDB search already uses aliases, similarity, year and margin.
  create_generated_profile and update_profile_metadata then establish the
  profile and cache. A cache failure can return the same unresolved result
  as a failed identity search.
- **3B**. discover_media_files and discovery_manifest_for_folder inventory
  paths, but _infer_batch_filename_grammar picks one numeric count and one
  template. The supplied 31 synthetic names produced zero accepted grammars
  here (largest template below 60%), versus 13 reported on the original
  release. Both paths lose minority cohorts. build_episode_batch_inference
  treats a root ordinal as absolute before considering explicit pairs.
  identify_episode independently parses explicit pairs first, so an incorrect
  summary alone does not establish an incorrect output file.
- **3C**. update_profile_metadata calls enforce_latin_episode_presentation_titles
  across every order. One unresolved translation raises before cache write.
  ensure_profile_cache also refreshes on any non-Latin row. This conflicts
  with claim-scoped evidence and ADR 0002. Keep strict validation for callers
  requesting complete translations, retain raw names, and move naming review
  to the selected plan. Preserve selected-order requirements for Remux.
- **3D–F, deferred**. tracks_from_json retains IETF fields, but classify_tracks
  groups by track_language before regional scoring and puts unselected
  subtitles and unsupported audio into drop_tracks. Missing preferred French
  and an unknown ASS therefore coexist. inferred_regional_bcp47 already knows
  several regions, but short labels are incomplete. audio_source_family_key
  rejects one-token names like SPA while SPA-LA can survive as two tokens.
  audio_source_family_stats skips missing keys and the consistency menu
  prioritises complete families. This explains a possible one-option menu
  without proving actual track metadata. Separate semantic disposition,
  regional ranking and all-candidate review before permitting scoped reuse.
- **3G, deferred**. title_db_from_tvdb_cache feeds identify_episode and
  render_output_path independently of season_name_for_output. No comparison
  removes redundant season text. Derive a separate presentation field only
  with corroborated season evidence.
- **3H, deferred**. assess_existing_library separates unidentified rows from
  episode_rows. assessment_post_actions and _prepare_assessment_remuxes
  narrow these again to actionable single-file plans. _unique_batch_expectations
  and write_batch_integrity_report can verify that reduced set without the
  original denominator. Retain the initial manifest through classification,
  Fix, track dispositions and terminal verification including authorised
  exclusions. Existing plan integrity alone cannot establish selection success.

The first milestone uses the existing Evidence, Confidence and Resolution
model. Application services interpret candidates and cohorts. Provider I/O,
prompts and execution stay outside domain logic. The remaining milestones
require separate review. No original media, live account or historical ZIP
was used to infer these runtime findings.
