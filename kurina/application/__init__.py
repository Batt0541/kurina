"""Application-level orchestration that is independent from Terminal and binaries."""

from .contracts import ContractIssue, validate_series_profile_contract

from .series import (
    clean_series_identity_text,
    collect_path_identity_hints,
    folder_identity_hint,
    is_generic_series_context,
    is_season_folder,
    series_identity_key,
    trusted_identity_titles,
)

__all__ = [
    "ContractIssue",
    "validate_series_profile_contract",
    "clean_series_identity_text",
    "collect_path_identity_hints",
    "folder_identity_hint",
    "is_generic_series_context",
    "is_season_folder",
    "series_identity_key",
    "trusted_identity_titles",
    "MediaKind",
    "MediaKindInference",
    "build_media_kind_inference",
    "build_discovery_manifest",
    "explicit_episode_marker_count",
]

from .episode_identity import (
    EpisodeBatchInference, EpisodeMapping, NumberingInterpretation,
    build_episode_batch_inference, embedded_series_conflict, known_series_alias_map,
    numeric_episode_number, parse_season_number, season_context_for_path,
)

from .media_identity import MediaKind, MediaKindInference, build_media_kind_inference

from .discovery import build_discovery_manifest, explicit_episode_marker_count
