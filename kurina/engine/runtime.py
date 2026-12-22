#!/usr/bin/env python3
"""Kurina v0.8.3-rc1

Conservative MKV normaliser for macOS + MKVToolNix.

Design goals:
- Never overwrite source files.
- Recursively discover MKVs regardless of source folder nesting.
- Rebuild an independent clean output structure from a series profile.
- Inspect tracks instead of assuming fixed track IDs.
- READY / INCOMPLETE / PROCESSED / DONE / REVIEW states; safe INCOMPLETE files can be remuxed while critical/ambiguous files remain REVIEW.
- Automatically detect the most likely series profile from the selected folder, with a manual fallback when confidence is low.
- Treat mounted SMB/network libraries as read-only media sources by default; remux output is kept locally in Downloads.
- Maintain a processing manifest so validated outputs can be recognised on future runs.
- Keep auditing as an internal capability rather than a top-level user task.
- Assess existing local/NAS libraries against TheTVDB with completeness, quality-control and normalisation verdicts.
- Keep one preferred track per desired language and remove all other audio/subtitle tracks.
- Preserve video/audio/subtitle streams without re-encoding, plus attachments and chapters.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import getpass
import hashlib
import html as html_lib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from kurina.application.contracts import validate_series_profile_contract
from kurina.application.decisions import Decision
from kurina.application.discovery import build_discovery_manifest as _app_build_discovery_manifest
from kurina.application.episode_identity import (
    EpisodeBatchInference,
    collection_folder,
    absolute_to_season_episode as _app_absolute_to_season_episode,
    build_episode_batch_inference as _app_build_episode_batch_inference,
    embedded_series_conflict as _app_embedded_series_conflict,
    explicit_season_from_path as _app_explicit_season_from_path,
    known_series_alias_map as _app_known_series_alias_map,
    parse_explicit_absolute as _app_parse_explicit_absolute,
    parse_explicit_season_episode as _app_parse_explicit_season_episode,
)
from kurina.application.media_identity import (
    MediaKind,
    MediaKindInference,
    build_media_kind_inference as _app_build_media_kind_inference,
)
from kurina.application.integrity import Selection, reconcile, regional_equivalents, track_account
from kurina.application.presentation import episode_presentation
from kurina.application import track_identity as semantic
from kurina.application.provider_scope import corroborates_selection, index_order, presentation_title
from kurina.application.series import (
    explicit_pairs, filename_hint, filename_consensus,
    clean_series_identity_text as _app_clean_series_identity_text,
    collect_path_identity_hints as _app_collect_path_identity_hints,
    folder_identity_hint as _app_folder_identity_hint,
    is_generic_series_context as _app_is_generic_series_context,
    series_identity_key as _app_series_identity_key,
)
from kurina.domain.discovery import DiscoveryManifest
from kurina.domain.identity import EvidenceKind, SeriesIdentityHint
from kurina.domain.inference import ResolutionAction, RiskSeverity
from kurina.domain.media import EpisodeIdentity, EpisodePlan, ExpectedEpisode, TitleDB, Track
from kurina.domain.batch import (
    RunOutcome,
    BatchExpectation,
    EpisodeTerminalState,
    expectations_from_plans,
    missing_expectations,
)
from kurina.domain.presentation import (
    JapaneseNamePreference,
    choose_series_presentation,
)
from kurina.domain.safety import MutationKind, MutationRequest, SafetyViolation, assert_managed_mutation
from kurina.domain.text import (
    canonical_series_library_name as _domain_canonical_series_library_name,
    is_latin_presentation_text as _domain_is_latin_presentation_text,
    normalise_text as _domain_normalise_text,
    portable_filename_component as _domain_portable_filename_component,
)
from kurina.storage.settings import (
    DEFAULT_FILENAME_PATTERN as _STORAGE_DEFAULT_FILENAME_PATTERN,
    kurina_output_base as _storage_kurina_output_base,
    load_user_settings as _storage_load_user_settings,
    save_user_settings as _storage_save_user_settings,
    settings_dir as _storage_settings_dir,
    settings_path as _storage_settings_path,
)

from kurina.domain.recovery import (
    RecoveryDecision,
    RecoveryEvidence,
    RecoveryIdentity,
    looks_like_opaque_episode_name,
    manifest_mangled_name_evidence,
    manifest_size_evidence,
    resolve_recovery_evidence,
)

APP_NAME = "Kurina"
APP_VERSION = "0.8.3-rc1"
LEGACY_APP_NAME = "Media Automator"

MKVMERGE_CANDIDATES = [
    "/Applications/MKVToolNix.app/Contents/MacOS/mkvmerge",
    "/Applications/MKVToolNix-80.0.app/Contents/MacOS/mkvmerge",
    "/Applications/MKVToolNix-63.0.0.app/Contents/MacOS/mkvmerge",
]

MKVEXTRACT_CANDIDATES = [
    "/Applications/MKVToolNix.app/Contents/MacOS/mkvextract",
    "/Applications/MKVToolNix-80.0.app/Contents/MacOS/mkvextract",
    "/Applications/MKVToolNix-63.0.0.app/Contents/MacOS/mkvextract",
]

_SUBTITLE_EVENT_CACHE: Dict[Tuple[str, int, int, int], Optional[int]] = {}
_DISCOVERY_MANIFEST_CACHE: Dict[Path, DiscoveryManifest] = {}

# Canonical two-letter language codes used internally.
LANG_ALIASES = {
    "ja": "ja", "jpn": "ja", "japanese": "ja", "日本語": "ja",
    "en": "en", "eng": "en", "english": "en",
    "fr": "fr", "fre": "fr", "fra": "fr", "french": "fr", "français": "fr", "francais": "fr",
    "es": "es", "spa": "es", "spanish": "es", "español": "es", "espanol": "es",
    "it": "it", "ita": "it", "italian": "it", "italiano": "it",
    "pt": "pt", "por": "pt", "portuguese": "pt", "português": "pt", "portugues": "pt",
}

LANG_DISPLAY = {
    "ja": "日本語",
    "en": "English",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
    "pt": "Português",
}

LANG_MKV = {
    "ja": "jpn",
    "en": "eng",
    "fr": "fre",
    "es": "spa",
    "it": "ita",
    "pt": "por",
}

# Kurina filenames are deliberately portable across macOS, SMB/Samba,
# Synology and Windows-style libraries. Samba treats these characters as
# illegal NTFS name characters and may expose the file through an opaque 8.3
# hash alias (for example NDSGHB~H.MKV) instead of the intended long name.
SMB_DASH_FILENAME_CHARS = re.compile(r'[:/\\|]+')
SMB_REMOVE_FILENAME_CHARS = re.compile(r'[<>"*]+')
SMB_CONTROL_CHARS = re.compile(r'[\x00-\x1f]')
WINDOWS_RESERVED_COMPONENTS = {
    "CON", "PRN", "AUX", "NUL", "LOCK$",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

TVDB_API_BASE = "https://api4.thetvdb.com/v4"
KEYCHAIN_SERVICE = "Media Automator TheTVDB"
SPACE_RE = re.compile(r"\s+")
MANIFEST_FILENAME = ".media_automator_manifest.json"
VERSIONS_DIRNAME = "_Versions"
SUPPORTED_MEDIA_EXTENSIONS = {".mkv", ".mp4", ".m4v", ".mov", ".webm", ".avi", ".mpg", ".mpeg", ".ts", ".m2ts"}
MANIFEST_SCHEMA = 2
INCOMPLETE_FINDER_TAG = "Kurina — Incomplete"
LEGACY_INCOMPLETE_FINDER_TAG = "Media Automator — Incomplete"
INCOMPLETE_FINDER_COLOR = 1  # Finder grey

DEFAULT_IGNORED_MEDIA_FOLDERS = {
    "featurettes",
    "extras",
    "extra",
    "bonus",
    "bonus features",
    "bonus feature",
    "behind the scenes",
    "interviews",
    "interview",
    "trailers",
    "trailer",
    "promos",
    "promo",
    "deleted scenes",
    "deleted scene",
}



# ---------- text helpers ----------

def normalise_text(value: Optional[str]) -> str:
    return _domain_normalise_text(value)


def is_supported_media_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_MEDIA_EXTENSIONS


def discover_media_files(folder: Path, limit: Optional[int] = None) -> List[Path]:
    result: List[Path] = []
    try:
        for root_raw, _dirs, files in os.walk(folder):
            root = Path(root_raw)
            for name in files:
                path = root / name
                if path.suffix.lower() in SUPPORTED_MEDIA_EXTENSIONS:
                    result.append(path)
                    if limit is not None and len(result) >= limit:
                        return sorted(result)
    except OSError:
        pass
    return sorted(result)


def folder_looks_episodic(folder: Path) -> bool:
    for path in discover_media_files(folder, limit=120):
        sample = f"{path.parent.name} {path.stem}"
        if re.search(r"(?i)\bs\d{1,2}e\d{1,3}\b|\bseason[ ._-]*\d+\b|\b(?:episode|ep)[ ._-]*\d{1,4}\b", sample):
            return True
    return False



def _discovery_root_key(folder: Path) -> Path:
    try:
        return folder.resolve()
    except OSError:
        return folder


def discovery_manifest_for_folder(folder: Path, files: Optional[List[Path]] = None) -> DiscoveryManifest:
    """Return the collection-first filesystem snapshot for one selected root.

    The first pass walks names/paths only; it never opens media containers.  Later
    stages reuse those exact observations (or a filtered subset of them) instead
    of inventing their own filename grammar.
    """
    key = _discovery_root_key(folder)
    if files is None:
        cached = _DISCOVERY_MANIFEST_CACHE.get(key)
        if cached is not None:
            return cached
        discovered = discover_media_files(folder)
        manifest = _app_build_discovery_manifest(selected_root=folder, files=discovered)
        _DISCOVERY_MANIFEST_CACHE[key] = manifest
        return manifest

    requested = list(files)
    cached = _DISCOVERY_MANIFEST_CACHE.get(key)
    if cached is not None:
        cached_keys = {_discovery_root_key(path) for path in cached.files}
        requested_keys = {_discovery_root_key(path) for path in requested}
        if cached_keys == requested_keys:
            return cached
    # Profile-aware scanning may filter extras after the initial discovery pass.
    # Rebuild the grammar from the already selected file paths without another
    # filesystem walk or deep media inspection.
    return _app_build_discovery_manifest(selected_root=folder, files=requested)


def print_discovery_manifest(manifest: DiscoveryManifest) -> None:
    print("\nDISCOVERY")
    print(f"  Media files: {manifest.media_file_count}")
    if manifest.grammars:
        print(f"  Grammar coverage: {manifest.grammar_coverage}/{manifest.media_file_count}")
    for grammar in manifest.grammars:
        print(f"  Batch grammar: {grammar.common_template}")
        values = sorted(set(grammar.episode_numbers.values()))
        if values:
            print(
                f"  Episode ordinal candidates: {grammar.covered_files}/{grammar.total_files} "
                f"· range {values[0]}–{values[-1]} · {grammar.unique_numbers} distinct"
            )
        for reason in grammar.reasons[:3]:
            print(f"  ✓ {reason}")
    if not manifest.grammars:
        print("  No repeated episode-ordinal grammar was inferred from filenames.")


def build_media_kind_inference_for_folder(script_dir: Path, folder: Path) -> MediaKindInference:
    """Observe the entire selection before deciding which workflow may inspect it."""
    manifest = discovery_manifest_for_folder(folder)
    files = manifest.files
    preview, preview_confidence, _ranking = detect_profile_for_folder(script_dir, folder)
    known_kind = media_kind(preview) if preview is not None and preview_confidence >= 0.90 else None
    return _app_build_media_kind_inference(
        files=files,
        selected_root=folder,
        known_kind=known_kind,
        known_confidence=preview_confidence,
        discovery_manifest=manifest,
    )


def print_media_kind_inference(inference: MediaKindInference) -> None:
    resolution = inference.resolution
    if resolution.hypothesis is None:
        print("\nMEDIA IDENTITY")
        print("  Kurina could not form a media-type baseline.")
        for flag in resolution.flags:
            print(f"  ⚠ {flag.message}")
            if flag.remedy:
                print(f"    Remedy: {flag.remedy}")
        return
    kind = str(resolution.hypothesis.value or "unknown").title()
    print("\nMEDIA IDENTITY")
    print(f"  Baseline:   {kind}")
    print(f"  Confidence: {resolution.confidence.value}")
    print(f"  Action:     {resolution.action.value}")
    for evidence in resolution.evidence:
        if evidence.supports and evidence.weight >= 50:
            print(f"  ✓ {evidence.message}")
    for evidence in resolution.evidence:
        if not evidence.supports:
            print(f"  ⚠ {evidence.message}")
    for flag in resolution.flags:
        print(f"  ⚠ {flag.message}")
        if flag.remedy:
            print(f"    Remedy: {flag.remedy}")


def resolve_media_kind_for_folder(script_dir: Path, folder: Path) -> Optional[MediaKind]:
    """Resolve Series vs Movie only after the collection-first discovery pass."""
    _DISCOVERY_MANIFEST_CACHE.pop(_discovery_root_key(folder), None)
    manifest = discovery_manifest_for_folder(folder)
    print_discovery_manifest(manifest)
    inference = build_media_kind_inference_for_folder(script_dir, folder)
    print_media_kind_inference(inference)
    kind = inference.kind
    if inference.resolution.action is ResolutionAction.AUTO and kind is not None:
        return kind
    if inference.resolution.action is ResolutionAction.BLOCK:
        return None

    print("\nKurina needs one media-type decision before continuing.")
    print("  1 — TV / episodic series")
    print("  2 — Movie / feature media")
    print("  0 — Cancel")
    raw = input("Choose: ").strip()
    if raw == "1":
        return MediaKind.SERIES
    if raw == "2":
        return MediaKind.MOVIE
    print("Cancelled. Nothing was changed.")
    return None


def portable_filename_component(value: str, *, fallback: str = "") -> str:
    return _domain_portable_filename_component(value, fallback=fallback)


def clean_filename_title(title: str) -> str:
    return portable_filename_component(title)


def canonical_bcp47(value: str) -> str:
    value = (value or "").strip().replace("_", "-")
    if not value:
        return ""
    parts = value.split("-")
    if not parts:
        return ""
    base_raw = normalise_text(parts[0])
    base = LANG_ALIASES.get(base_raw, base_raw)
    rest = [p for p in parts[1:] if p]
    if not rest:
        return base
    return "-".join([base] + rest)


def canonical_language_value(value: str) -> str:
    n = normalise_text(value)
    if not n:
        return ""
    base = n.replace("_", "-").split("-")[0]
    return LANG_ALIASES.get(base, "")


def dedupe_tracks(tracks: Iterable[Track]) -> List[Track]:
    seen = set()
    result = []
    for track in tracks:
        if track.id not in seen:
            seen.add(track.id)
            result.append(track)
    return result


# ---------- profile / titles ----------

def load_profile(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    required = ["profile_name", "show_name", "original_language", "episode_detection", "output", "audio", "subtitles"]
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError(f"Profile {path.name} is missing: {', '.join(missing)}")
    original = canonical_language_value(str(data["original_language"]))
    if original not in LANG_DISPLAY:
        raise ValueError(f"Unsupported original_language: {data['original_language']!r}")
    data["original_language"] = original
    data["_path"] = str(path)
    return data


def media_kind(profile: dict) -> str:
    return str(profile.get("media_kind") or profile.get("metadata", {}).get("media_kind") or "series").strip().lower()


def _genre_names(value: Any) -> List[str]:
    result: List[str] = []
    for item in value if isinstance(value, list) else []:
        name = str(item.get("name") or item.get("title") or "").strip() if isinstance(item, dict) else str(item or "").strip()
        if name and normalise_text(name) not in {normalise_text(x) for x in result}:
            result.append(name)
    return result


def effective_original_language(profile: dict) -> str:
    try:
        cache = metadata_cache_path(Path("."), profile)
        if cache and cache.exists():
            data = json.loads(cache.read_text(encoding="utf-8"))
            entity = data.get("series") or data.get("movie") or {}
            if isinstance(entity, dict):
                raw = entity.get("originalLanguage") or entity.get("original_language")
                if isinstance(raw, dict):
                    raw = raw.get("id") or raw.get("code") or raw.get("name")
                detected = canonical_language_value(str(raw or ""))
                if detected:
                    return detected
    except Exception:
        pass
    return canonical_language_value(str(profile.get("original_language") or ""))


def media_policy_name(profile: dict) -> str:
    explicit = str(profile.get("media_policy") or "").strip().lower()
    if explicit in {"anime", "general"}:
        return explicit
    if not bool(profile.get("metadata", {}).get("generated")):
        return "anime"
    try:
        cache = metadata_cache_path(Path("."), profile)
        if cache and cache.exists():
            data = json.loads(cache.read_text(encoding="utf-8"))
            entity = data.get("series") or data.get("movie") or {}
            genres = _genre_names(entity.get("genres", [])) if isinstance(entity, dict) else []
            if genres:
                return "anime" if any(normalise_text(x) == "anime" for x in genres) else "general"
    except Exception:
        pass
    return "anime" if effective_original_language(profile) == "ja" else "general"


def apply_media_policy(profile: dict) -> dict:
    policy = media_policy_name(profile)
    copy = dict(profile)
    copy["media_policy"] = policy
    if policy == "anime":
        return copy
    original = effective_original_language(profile) or "en"
    copy["original_language"] = original
    supported = ["ja", "en", "fr", "es", "it", "pt"]
    order = [original] + [x for x in supported if x != original]
    audio = dict(profile.get("audio", {}))
    audio.update({"order": order, "required": [original], "preferred": [], "hold_if_missing": [], "optional": [x for x in order if x != original]})
    copy["audio"] = audio
    subs = dict(profile.get("subtitles", {}))
    full = list(dict.fromkeys([canonical_language_value(str(x)) for x in subs.get("full_order", [])] + supported))
    full = [x for x in full if x]
    subs.update({"full_order": full, "required_full": [], "preferred_full": [], "hold_if_missing_full": [], "optional_full": full})
    subs["forced_order"] = list(dict.fromkeys([canonical_language_value(str(x)) for x in subs.get("forced_order", [])] + full))
    copy["subtitles"] = subs
    return copy


def media_policy_summary(profile: dict) -> dict:
    policy = media_policy_name(profile)
    original = effective_original_language(profile) or str(profile.get("original_language") or "")
    return {"name": "Anime" if policy == "anime" else "General", "original_language": original, "original_display": LANG_DISPLAY.get(original, original or "Unknown"), "subtitles": "Preferred / role-aware" if policy == "anime" else "Optional — retained when present"}


def app_support_root() -> Path:
    return Path.home() / "Library" / "Application Support" / APP_NAME


def legacy_app_support_root() -> Path:
    return Path.home() / "Library" / "Application Support" / LEGACY_APP_NAME


def generated_profile_dir() -> Path:
    return app_support_root() / "Profiles"


def generated_metadata_dir() -> Path:
    return app_support_root() / "Metadata Cache"


def library_state_dir() -> Path:
    return app_support_root() / "Library State"


def settings_dir() -> Path:
    return _storage_settings_dir()


DEFAULT_FILENAME_PATTERN = _STORAGE_DEFAULT_FILENAME_PATTERN


def reports_dir() -> Path:
    return app_support_root() / "Reports"


def settings_path() -> Path:
    return _storage_settings_path()


def load_user_settings() -> dict:
    return _storage_load_user_settings()


def save_user_settings(data: dict) -> None:
    _storage_save_user_settings(data)


def japanese_series_name_preference(profile: Optional[dict] = None) -> JapaneseNamePreference:
    """Resolve presentation policy without confusing it with metadata identity.

    A per-series decision, when present, outranks the global preference.  The
    global default remains English-first for backwards-compatible library
    stability; users who prefer anime romaji can switch it once in Settings.
    """
    if profile:
        try:
            sid = _series_id_from_profile(profile)
            if sid is not None:
                from kurina.storage import default_database
                saved = default_database().get_user_decision(int(sid), "series_name_preference")
                if isinstance(saved, dict):
                    return JapaneseNamePreference.parse(saved.get("value"))
                if saved:
                    return JapaneseNamePreference.parse(saved)
        except Exception:
            pass
    return JapaneseNamePreference.parse(load_user_settings().get("japanese_series_name_preference"))


def kurina_output_base() -> Path:
    return _storage_kurina_output_base()


def safe_series_folder_name(value: str) -> str:
    return portable_filename_component(value, fallback="Series") or "Series"


def selected_scope_season(folder: Path) -> Optional[int]:
    name = folder.name.strip()
    m = re.search(r"(?i)^season[\s._-]*0*(\d{1,2})(?:\b|\s|[-_])", name)
    if not m:
        m = re.fullmatch(r"(?i)s0*(\d{1,2})", name)
    return int(m.group(1)) if m else None


# Terminal colour is enhancement only; symbols/text always carry meaning too.
def _ansi(text: str, code: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{code}m{text}\033[0m"


def green(text: str) -> str:
    return _ansi(text, "32")


def orange(text: str) -> str:
    return _ansi(text, "38;5;208")


def red(text: str) -> str:
    return _ansi(text, "31")


def cyan(text: str) -> str:
    return _ansi(text, "36")


def qc_label(status: str) -> str:
    if status == "PASS":
        return green("✓ PASS")
    if status == "CRITICAL":
        return red("⚠ CRITICAL")
    return orange("◐ NEEDS WORK")




def _copy_tree_missing(source: Path, destination: Path) -> int:
    """Copy files that do not already exist; never remove or overwrite legacy data."""
    if not source.exists():
        return 0
    copied = 0
    for src in source.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(source)
        dst = destination / rel
        if dst.exists():
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
        except OSError:
            # Migration is convenience only; inability to copy one cache must not
            # prevent Kurina from launching.
            continue
    return copied


def initialise_persistent_storage(script_dir: Path) -> List[str]:
    """Create Kurina's persistent data home and non-destructively import old data."""
    messages: List[str] = []
    for directory in [generated_profile_dir(), generated_metadata_dir(), library_state_dir(), settings_dir(), reports_dir()]:
        directory.mkdir(parents=True, exist_ok=True)
    try:
        kurina_output_base().mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        messages.append(f"Configured Kurina Output is currently unavailable ({exc}); choose another local folder in Settings before Remux")

    legacy = legacy_app_support_root()
    if legacy.exists():
        copied = 0
        for folder in ["Profiles", "Metadata Cache", "Library State", "Settings"]:
            copied += _copy_tree_missing(legacy / folder, app_support_root() / folder)
        if copied:
            messages.append(f"Migrated {copied} persistent item(s) from {legacy} (legacy data kept intact)")

    copied_caches = 0
    search_parents: List[Path] = []
    for parent in [script_dir.parent, Path.home() / "Downloads"]:
        if parent not in search_parents:
            search_parents.append(parent)
    seen_builds = set()
    for parent in search_parents:
        try:
            siblings = list(parent.iterdir())
        except OSError:
            siblings = []
        for sibling in siblings:
            if not sibling.is_dir():
                continue
            try:
                resolved = sibling.resolve()
            except OSError:
                resolved = sibling
            if resolved == script_dir.resolve() or str(resolved) in seen_builds:
                continue
            name = sibling.name.lower()
            if not (name.startswith("media automator v") or name.startswith("kurina v")):
                continue
            seen_builds.add(str(resolved))
            copied_caches += _copy_tree_missing(sibling / "Metadata Cache", generated_metadata_dir())
    if copied_caches:
        messages.append(f"Imported {copied_caches} TVDB cache file(s) from older build folder(s)")

    # v0.4.4 introduces series-first report folders. Move only Kurina-generated
    # flat legacy report files into one clearly labelled archive so the Reports
    # root stays scannable. No media/library files are involved.
    legacy_reports = reports_dir() / "Legacy Reports"
    moved_reports = 0
    try:
        flat_reports = [p for p in reports_dir().iterdir() if p.is_file()]
    except OSError:
        flat_reports = []
    for old in flat_reports:
        try:
            legacy_reports.mkdir(parents=True, exist_ok=True)
            target = legacy_reports / old.name
            if target.exists():
                stem, suffix = old.stem, old.suffix
                target = legacy_reports / f"{stem} — legacy {moved_reports+1}{suffix}"
            old.replace(target)
            moved_reports += 1
        except OSError:
            continue
    if moved_reports:
        messages.append(f"Organised {moved_reports} older flat report file(s) under Reports/Legacy Reports")
    return messages



def canonical_series_library_name(value: str) -> str:
    return _domain_canonical_series_library_name(value)


def display_series_name(profile: dict) -> str:
    value = str(profile.get("library_name") or profile.get("show_name") or profile.get("profile_name") or "Series")
    kind = str(profile.get("media_kind") or profile.get("metadata", {}).get("media_kind") or "series").strip().lower()
    if kind == "series":
        return canonical_series_library_name(value)
    return value


def safe_report_series_name(profile: dict) -> str:
    return portable_filename_component(display_series_name(profile), fallback="Series") or "Series"


def profile_contract_errors(profile: dict) -> List[str]:
    return [issue.message for issue in validate_series_profile_contract(profile)]


def require_valid_series_profile(profile: dict) -> bool:
    problems = profile_contract_errors(profile)
    if not problems:
        return True
    print(red("\n⚠ SERIES IDENTITY/PRESENTATION CONTRACT FAILED"))
    for problem in problems:
        print(red(f"  ⚠ {problem}"))
    print("Kurina stopped before planning or mutating media. Provider identity and library presentation must be internally consistent.")
    return False


def discover_profiles(script_dir: Path) -> List[Path]:
    # Built-in profiles ship with the current build. TVDB-discovered profiles
    # live in Application Support so they survive replacing/upgrading the app folder.
    paths: List[Path] = []
    for profile_dir in [script_dir / "profiles", generated_profile_dir()]:
        if not profile_dir.exists():
            continue
        paths.extend(
            p for p in profile_dir.glob("*.json")
            if not p.name.lower().startswith("template")
        )
    # Prefer built-in profiles if the same file/name is somehow duplicated.
    seen = set()
    result: List[Path] = []
    for path in paths:
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            result.append(path)
    return sorted(result, key=lambda p: (p.parent == generated_profile_dir(), p.name.lower()))


def load_available_profiles(script_dir: Path) -> List[Tuple[Path, dict]]:
    loaded: List[Tuple[Path, dict]] = []
    for path in discover_profiles(script_dir):
        try:
            loaded.append((path, load_profile(path)))
        except Exception as exc:
            print(f"WARNING: Could not load profile {path.name}: {exc}")
    return loaded


def profile_detection_aliases(profile: dict) -> List[str]:
    aliases: List[str] = []
    for value in [profile.get("profile_name"), profile.get("show_name")]:
        if value:
            aliases.append(str(value))
    aliases.extend(str(x) for x in profile.get("episode_detection", {}).get("show_tokens", []) if str(x).strip())
    aliases.extend(str(x) for x in profile.get("detection_aliases", []) if str(x).strip())
    # IMPORTANT: season/release aliases are episode-mapping evidence, not series
    # identity evidence. A generic token such as "Season 2" must never make a
    # completely unrelated configured profile win series detection.
    # Longest aliases first and remove normalised duplicates.
    dedup: Dict[str, str] = {}
    for alias in aliases:
        norm = normalise_text(re.sub(r"[^\w]+", " ", alias))
        if norm:
            dedup.setdefault(norm, alias)
    return sorted(dedup.values(), key=lambda x: len(normalise_text(x)), reverse=True)






def _series_identity_key(value: str) -> str:
    return _app_series_identity_key(value)


def _clean_series_identity_text(value: str) -> Tuple[str, str]:
    return _app_clean_series_identity_text(value)


def series_identity_from_filename(path: Path) -> Optional[SeriesIdentityHint]:
    return filename_hint(path)


def infer_series_identity_from_media(folder: Path) -> Optional[SeriesIdentityHint]:
    return filename_consensus(folder, discovery_manifest_for_folder(folder).files)


def _folder_identity_hint(folder: Path) -> Optional[SeriesIdentityHint]:
    return _app_folder_identity_hint(folder)


def series_folder_identity_candidates(folder: Path, max_levels: int = 6) -> List[SeriesIdentityHint]:
    return _app_collect_path_identity_hints(folder, max_levels=max_levels)


def profile_for_series_identity_hint(script_dir: Path, hint: SeriesIdentityHint) -> Optional[dict]:
    wanted = _series_identity_key(hint.title)
    matches: List[dict] = []
    for _path, profile in load_available_profiles(script_dir):
        aliases = profile_detection_aliases(profile)
        if any(_series_identity_key(alias) == wanted for alias in aliases):
            matches.append(profile)
    return matches[0] if len(matches) == 1 else None


def _is_latin_presentation_text(value: str) -> bool:
    return _domain_is_latin_presentation_text(value)


def _translation_named_values(value: Any, preferred_language: str = "eng") -> List[str]:
    """Extract names from TVDB translation shapes, with the preferred language first.

    This broad helper is retained for metadata/search compatibility. It is *not*
    sufficient to establish a library-facing anime title because any Latin-script
    localisation (Slovak, French, etc.) would otherwise look like "romaji".
    """
    preferred = {preferred_language.casefold(), "en", "eng", "english"}
    ranked: List[Tuple[int, str]] = []

    def add(candidate: Any, language: str = "", rank: int = 5) -> None:
        if isinstance(candidate, dict):
            candidate = (candidate.get("name") or candidate.get("nameTranslated")
                         or candidate.get("name_translated") or candidate.get("title"))
        text = str(candidate or "").strip()
        if not text:
            return
        lang = str(language or "").strip().casefold()
        ranked.append((0 if lang in preferred else rank, text))

    if isinstance(value, dict):
        lang = value.get("language") or value.get("lang") or value.get("languageCode") or value.get("iso639_3") or ""
        direct = value.get("name") or value.get("nameTranslated") or value.get("name_translated") or value.get("title")
        if direct:
            add(direct, str(lang), 3)
        for key, item in value.items():
            if key in {"language", "lang", "languageCode", "iso639_3", "name", "nameTranslated", "name_translated", "title"}:
                continue
            add(item, str(key), 4)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                lang = item.get("language") or item.get("lang") or item.get("languageCode") or item.get("iso639_3") or ""
                add(item, str(lang), 3)
            elif item:
                add(item, "", 6)
    elif value:
        add(value, "", 6)

    result: List[str] = []
    seen = set()
    for _rank, text in sorted(ranked, key=lambda row: row[0]):
        key = unicodedata.normalize("NFC", text).casefold()
        if key not in seen:
            seen.add(key)
            result.append(text)
    return result


def _translation_language_keys(language: str) -> set[str]:
    lang = str(language or "").strip().casefold().replace("_", "-")
    if lang in {"eng", "en", "english"} or lang.startswith("en-"):
        return {"eng", "en", "english", "en-us", "en-gb", "en-ca", "en-au"}
    if lang in {"jpn", "ja", "japanese"} or lang.startswith("ja-"):
        return {"jpn", "ja", "japanese", "ja-jp"}
    return {lang} if lang else set()


def _translation_named_values_strict(value: Any, language: str) -> List[str]:
    """Return only translation values explicitly tagged as ``language``.

    The v0.6.2.6 bug came from treating *any* Latin-script localisation as a
    valid romaji fallback. This helper deliberately ignores untagged strings and
    translations in other languages.
    """
    allowed = _translation_language_keys(language)
    result: List[str] = []
    seen: set[str] = set()

    def add(candidate: Any) -> None:
        if isinstance(candidate, dict):
            candidate = (candidate.get("name") or candidate.get("nameTranslated")
                         or candidate.get("name_translated") or candidate.get("title"))
        text = str(candidate or "").strip()
        if not text:
            return
        key = unicodedata.normalize("NFC", text).casefold()
        if key not in seen:
            seen.add(key)
            result.append(text)

    def walk(item: Any) -> None:
        if isinstance(item, list):
            for child in item:
                walk(child)
            return
        if not isinstance(item, dict):
            return

        lang = str(item.get("language") or item.get("lang") or item.get("languageCode") or item.get("iso639_3") or "").strip().casefold().replace("_", "-")
        direct = item.get("name") or item.get("nameTranslated") or item.get("name_translated") or item.get("title")
        if lang in allowed and direct:
            add(direct)

        for key, child in item.items():
            norm_key = str(key).strip().casefold().replace("_", "-")
            if norm_key in allowed:
                add(child)
            elif key in {"translations", "nameTranslations", "name_translations"}:
                walk(child)

    walk(value)
    return result


def _language_specific_translation_title(payload: Any, language: str) -> str:
    """Parse a language-specific TVDB endpoint without accepting a wrong locale."""
    data = payload.get("data", payload) if isinstance(payload, dict) else payload
    allowed = _translation_language_keys(language)
    candidates: List[str] = []
    if isinstance(data, dict):
        response_lang = str(data.get("language") or data.get("lang") or data.get("languageCode") or data.get("iso639_3") or "").strip().casefold().replace("_", "-")
        # A language-specific endpoint may omit a language field. If it supplies
        # one, however, it must agree with the requested locale.
        if response_lang and response_lang not in allowed:
            return ""
        for key in ("name", "nameTranslated", "name_translated", "title"):
            value = str(data.get(key) or "").strip()
            if value:
                candidates.append(value)
        candidates.extend(_translation_named_values_strict(data.get("translations"), language))
        candidates.extend(_translation_named_values_strict(data.get("nameTranslations"), language))
    elif isinstance(data, list):
        candidates.extend(_translation_named_values_strict(data, language))
    elif data:
        # The endpoint itself establishes the language for a bare scalar payload.
        candidates.append(str(data).strip())
    return next((x for x in candidates if _is_latin_presentation_text(x)), "")


def _series_original_language(search_result: dict) -> str:
    raw = str(search_result.get("primary_language") or search_result.get("originalLanguage") or "")
    return canonical_language_value(raw)


def select_series_presentation(search_result: dict, fallback_hint: str = "",
                               preference: Optional[JapaneseNamePreference] = None):
    """Return a provenance-carrying library presentation selection.

    The caller supplies only language-labelled provider translations and the
    local identity hint that actually led to this provider record. Arbitrary
    Latin aliases are intentionally not eligible as Japanese romaji.
    """
    original = _series_original_language(search_result)
    pref = preference or japanese_series_name_preference()

    english_candidates: List[str] = []
    for key in ("english_name", "englishName"):
        value = str(search_result.get(key) or "").strip()
        if value:
            english_candidates.append(value)
    english_candidates.extend(_translation_named_values_strict(search_result.get("translations"), "eng"))

    trusted_hints: List[str] = []
    if fallback_hint.strip():
        trusted_hints.append(fallback_hint.strip())

    japanese_romaji: List[str] = []
    if original == "ja":
        japanese_romaji.extend(_translation_named_values_strict(search_result.get("translations"), "jpn"))
        # A Japanese provider record may itself expose a Latin canonical name.
        # This is eligible only because the record's original language is known.
        for key in ("name", "title"):
            value = str(search_result.get(key) or "").strip()
            if value and _is_latin_presentation_text(value):
                japanese_romaji.append(value)

    provider_candidates = [
        str(search_result.get(key) or "").strip()
        for key in ("name_translated", "nameTranslated", "name", "title")
        if str(search_result.get(key) or "").strip()
    ]
    return choose_series_presentation(
        original_language=original,
        english_candidates=english_candidates,
        trusted_identity_hints=trusted_hints,
        japanese_romaji_candidates=japanese_romaji,
        provider_candidates=provider_candidates,
        japanese_preference=pref,
    )


def preferred_series_presentation_name(search_result: dict, fallback_hint: str = "") -> str:
    selected = select_series_presentation(search_result, fallback_hint=fallback_hint)
    return selected.value if selected else ""


def _persist_generated_series_presentation(profile: dict, name: str, source: str, discovery_alias: str = "",
                                           preference: Optional[JapaneseNamePreference] = None) -> dict:
    clean = canonical_series_library_name(name)
    if not clean:
        return profile
    output = dict(profile.get("output", {}))
    output.pop("folder_name", None)
    output["location"] = "central"
    metadata = dict(profile.get("metadata", {}))
    pref = preference or japanese_series_name_preference(profile)
    metadata["presentation_policy"] = "language-provenance"
    metadata["presentation_policy_version"] = 3
    metadata["presentation_name_source"] = source
    metadata["presentation_preference"] = pref.value
    if discovery_alias.strip():
        metadata["discovery_alias"] = discovery_alias.strip()
    presentation = dict(profile.get("series_presentation", {}))
    presentation.update({
        "name": clean,
        "source": source,
        "preference": pref.value,
    })
    if discovery_alias.strip():
        presentation["discovery_alias"] = discovery_alias.strip()
    return _persist_profile_updates(profile, {
        "library_name": clean,
        "show_name": clean,
        "output": output,
        "metadata": metadata,
        "series_presentation": presentation,
    })


def ensure_latin_generated_profile_name(profile: dict, fallback_hint: str = "") -> dict:
    """Repair generated profile presentation without confusing localisation with romaji."""
    metadata = profile.get("metadata", {})
    if not bool(metadata.get("generated")):
        return profile
    current = str(profile.get("library_name") or profile.get("show_name") or profile.get("profile_name") or "").strip()
    original = canonical_language_value(str(profile.get("original_language") or ""))

    # v0.6.2.7 treats pre-policy Japanese Latin names as untrusted because
    # v0.6.2.6 could have selected an arbitrary localisation such as Slovak.
    source = str(metadata.get("presentation_name_source") or "").strip()
    trusted_sources = {"tvdb:eng", "identity-hint", "tvdb:jpn-romaji", "provider:jpn-romaji", "user-choice"}
    if original == "ja" and source in trusted_sources and _is_latin_presentation_text(current):
        return profile

    if original == "ja":
        hint = fallback_hint.strip() or str(metadata.get("discovery_alias") or "").strip()
        if hint and _is_latin_presentation_text(hint):
            return _persist_generated_series_presentation(profile, hint, "identity-hint", hint)
        # Never scan arbitrary Latin aliases here: their language provenance was
        # not persisted by older builds, so they cannot be distinguished from
        # Slovak/French/etc. A caller with TVDB access can promote to English.
        return profile

    if _is_latin_presentation_text(current):
        return profile
    hint = fallback_hint.strip() or str(metadata.get("discovery_alias") or "").strip()
    if hint and _is_latin_presentation_text(hint):
        return _persist_generated_series_presentation(profile, hint, "identity-hint", hint)
    return profile


def fetch_tvdb_series_presentation_title(token: str, series_id: int, language: str = "eng") -> str:
    """Fetch an explicitly requested provider translation for library presentation."""
    languages = (language, "en") if language != "en" else (language,)
    for lang in languages:
        try:
            response = tvdb_http(f"/series/{int(series_id)}/translations/{urllib.parse.quote(lang, safe='')}", token=token)
        except Exception:
            continue
        title = _language_specific_translation_title(response, lang)
        if title:
            return canonical_series_library_name(title)
    return ""



def _saved_series_presentation_choice(profile: dict) -> Optional[dict]:
    """Return an explicit per-series library-name choice, if the user made one."""
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return None
        from kurina.storage import default_database
        value = default_database().get_user_decision(int(sid), "series_presentation_choice")
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def _presentation_path_alternatives(profile: dict, input_root: Optional[Path], english_name: str) -> List[Tuple[str, str]]:
    """Return local Latin presentation candidates from the selected path.

    These are *choices* for the user, not automatic identity evidence.  A path
    component is therefore safe to surface even when an older generated profile
    did not persist that alias.  Near-duplicates of the English title (for example
    ``Attack on Titans`` vs ``Attack on Titan``) are suppressed so a meaningful
    alternate such as ``Shingeki no Kyojin`` is not hidden by release-folder noise.
    """
    if input_root is None:
        return []
    english_key = normalise_text(english_name)
    rows: List[Tuple[str, str, int, float]] = []
    for hint in series_folder_identity_candidates(input_root):
        candidate = canonical_series_library_name(hint.title)
        if not candidate or not _is_latin_presentation_text(candidate):
            continue
        key = normalise_text(candidate)
        if not key or key == english_key:
            continue
        similarity = difflib.SequenceMatcher(None, key, english_key).ratio() if english_key else 0.0
        # Minor spelling/plural/release variations of the English title are not a
        # useful second presentation choice.  Keep genuinely distinct local names.
        if similarity >= 0.84:
            continue
        rows.append((candidate, str(hint.path or input_root), int(hint.ancestor_distance), similarity))

    # Legacy discovery evidence is useful when the selected folder itself has
    # changed since the profile was generated.
    metadata = profile.get("metadata", {}) if isinstance(profile.get("metadata"), dict) else {}
    discovery = str(metadata.get("discovery_alias") or profile.get("series_presentation", {}).get("discovery_alias") or "").strip()
    if discovery and _is_latin_presentation_text(discovery):
        candidate = canonical_series_library_name(discovery)
        key = normalise_text(candidate)
        similarity = difflib.SequenceMatcher(None, key, english_key).ratio() if english_key else 0.0
        if key and key != english_key and similarity < 0.84:
            rows.append((candidate, "saved discovery alias", 99, similarity))

    seen = set()
    result: List[Tuple[str, str]] = []
    # Prefer the most distinctive title, then the closest path component.
    for candidate, source, distance, similarity in sorted(rows, key=lambda row: (row[3], row[2], row[0].casefold())):
        key = normalise_text(candidate)
        if key in seen:
            continue
        seen.add(key)
        result.append((candidate, source))
    return result


def maybe_prompt_japanese_series_presentation(profile: dict, input_root: Optional[Path] = None) -> bool:
    """Ask once for the library-facing title of a Japanese series.

    v0.7.1 relied too heavily on aliases already persisted in a generated profile.
    Real profiles created by earlier builds can legitimately lack the local Romaji
    alias that resolved them, which made the prompt silently disappear.  This
    integration boundary now uses the *current selected path* as presentation
    choices while keeping provider identity unchanged.
    """
    if canonical_language_value(str(profile.get("original_language") or "")) != "ja":
        return True
    if _saved_series_presentation_choice(profile):
        return True
    settings = load_user_settings()
    if not bool(settings.get("japanese_series_name_prompt", True)):
        return True

    metadata = profile.get("metadata", {}) if isinstance(profile.get("metadata"), dict) else {}
    current = str(profile.get("library_name") or profile.get("show_name") or "").strip()
    current_source = str(metadata.get("presentation_name_source") or "").strip()

    english = current if current_source == "tvdb:eng" and _is_latin_presentation_text(current) else ""
    token: Optional[str] = None
    if not english:
        try:
            token = get_tvdb_token()
            sid = _series_id_from_profile(profile)
            if sid is not None:
                english = fetch_tvdb_series_presentation_title(token, int(sid), "eng")
        except Exception:
            english = ""
    # A bundled profile can already have a trusted English display name even when
    # it does not carry the generated-profile provenance fields.
    if not english and _is_latin_presentation_text(current):
        english = current
    if not english or not _is_latin_presentation_text(english):
        return True

    english_name = canonical_series_library_name(english)
    local_choices = _presentation_path_alternatives(profile, input_root, english_name)
    if not local_choices:
        return True

    # Keep the prompt compact: offer the strongest distinct local title plus the
    # explicit English title.  Additional path components remain identity evidence,
    # not a menu of every release-folder spelling.
    local_name, local_source = local_choices[0]
    if normalise_text(local_name) == normalise_text(english_name):
        return True

    print("\n" + "=" * 74)
    print(" JAPANESE SERIES — LIBRARY NAME")
    print("=" * 74)
    print("Kurina found two trusted presentation choices for the same series identity.")
    print("This changes only the library-facing name; TheTVDB identity stays unchanged.")
    print(f"  1 — {local_name}   (title from your selected folder path)")
    print(f"  2 — {english_name}   (English title)")
    default_pref = JapaneseNamePreference.parse(settings.get("japanese_series_name_preference"))
    default_number = "1" if default_pref is JapaneseNamePreference.ROMAJI_THEN_ENGLISH else "2"
    raw = input(f"Choose [Return = {default_number}]: ").strip()
    choice = raw or default_number
    if choice not in {"1", "2"}:
        print("Cancelled. Kurina will keep the current presentation for now.")
        return True

    selected_name = local_name if choice == "1" else english_name
    preference = (JapaneseNamePreference.ROMAJI_THEN_ENGLISH if choice == "1"
                  else JapaneseNamePreference.ENGLISH_THEN_ROMAJI)
    try:
        sid = _series_id_from_profile(profile)
        if sid is not None:
            from kurina.storage import default_database
            db = default_database()
            db.set_user_decision(int(sid), "series_presentation_choice", {
                "name": selected_name,
                "source": "user-choice",
                "label": "selected-path title" if choice == "1" else "English title",
                "evidence": local_source if choice == "1" else "tvdb:eng",
            })
            db.set_user_decision(int(sid), "series_name_preference", {"value": preference.value})
    except Exception:
        pass
    _persist_generated_series_presentation(profile, selected_name, "user-choice", local_name, preference)
    print(green(f"✓ Remembered {selected_name} as this series' library name."))
    return True

def _tvdb_series_result_year(item: dict) -> str:
    raw = str(item.get("year") or item.get("first_air_time") or item.get("firstAired") or "")
    m = re.search(r"(?:19|20)\d{2}", raw)
    return m.group(0) if m else ""


def _tvdb_series_result_titles(item: dict) -> List[str]:
    values = [str(item.get("name") or ""), str(item.get("title") or "")]
    for key in ("name_translated", "nameTranslated"):
        if str(item.get(key) or "").strip():
            values.append(str(item.get(key)))
    aliases = item.get("aliases") or []
    for alias in ([aliases] if isinstance(aliases, str) else aliases):
        name = alias.get("name") if isinstance(alias, dict) else alias
        if isinstance(name, str) and name.strip():
            values.append(name)
    values.extend(_translation_named_values(item.get("translations"), "eng"))
    return [v for v in values if v.strip()]


def _tvdb_series_identity_score(item: dict, hint: SeriesIdentityHint) -> float:
    """Score a provider series against local identity evidence across all aliases.

    Some TVDB records split a user's familiar title across aliases. For example,
    one alias may contain ``Arcadia of My Youth`` while another contains
    ``Endless Orbit SSX``. Exact-string-only matching throws away that combined
    provider evidence, so v0.8.1 compares both individual-title similarity and
    token coverage across the complete alias set.
    """
    wanted = _series_identity_key(hint.title)
    if not wanted:
        return 0.0
    wanted_tokens = set(wanted.split())
    title_keys = [_series_identity_key(name) for name in _tvdb_series_result_titles(item)]
    title_keys = [key for key in title_keys if key]
    if not title_keys:
        return 0.0
    if wanted in title_keys:
        score = 1.0
    else:
        union_tokens = set().union(*(set(key.split()) for key in title_keys))
        coverage = (len(wanted_tokens & union_tokens) / len(wanted_tokens)) if wanted_tokens else 0.0
        best_similarity = max(difflib.SequenceMatcher(None, wanted, key).ratio() for key in title_keys)
        score = (coverage * 0.60) + (best_similarity * 0.40)
    if hint.year:
        result_year = _tvdb_series_result_year(item)
        if result_year and result_year != hint.year:
            score -= 0.30
        elif result_year == hint.year:
            score += 0.05
    return max(0.0, min(1.05, score))


def choose_tvdb_series_from_identity(results: List[dict], hint: SeriesIdentityHint,
                                     *, files: Iterable[Path] = ()) -> Optional[dict]:
    """Choose a unique provider identity from exact or strongly convergent evidence."""
    wanted = _series_identity_key(hint.title)
    if not wanted:
        return None
    results = [item for item in results if str(item.get("_entity_type") or item.get("type")
                                              or "series").casefold() == "series"]
    exact: List[dict] = []
    for item in results:
        if not any(_series_identity_key(name) == wanted for name in _tvdb_series_result_titles(item)):
            continue
        if hint.year:
            result_year = _tvdb_series_result_year(item)
            if result_year and result_year != hint.year:
                continue
        exact.append(item)
    if len(exact) == 1:
        # Preserve the historical result object shape for exact identity matches.
        # Composite/fuzzy evidence below annotates a copy because callers may
        # want to explain why a non-exact match was accepted.
        return exact[0]

    if exact:
        return None  # Equal names need disambiguation even if one has richer metadata.
    pairs = {pair for path in files for pair in explicit_pairs(path.stem)}
    ranked: List[Tuple[float, dict]] = []
    for item in results:
        score = _tvdb_series_identity_score(item, hint)
        if score > 0:
            ranked.append((score, item))
    ranked.sort(key=lambda row: row[0], reverse=True)
    if not ranked:
        return None
    top_score, top = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    # Strong, unique composite evidence can auto-resolve without demanding an
    # exact spelling. The margin prevents fuzzy provider noise from winning.
    if top_score >= 0.84 and (top_score - second >= 0.08 or len(ranked) == 1):
        selected = dict(top)
        if corroborates_selection(top, pairs):
            selected["_identity_corroborated_pairs"] = len(pairs)
        selected["_identity_match_score"] = round(top_score, 3)
        selected["_identity_match_mode"] = "combined provider title/alias evidence"
        return selected
    return None


def resolve_series_from_folder_path_context(
    script_dir: Path,
    folder: Path,
    *,
    require_selected_order: bool,
) -> Tuple[Optional[dict], List[SeriesIdentityHint]]:
    """Resolve series identity by walking folder labels upward, nearest first.

    Example: ``S01E01.mkv`` -> ``Saison 1`` (not an identity) ->
    ``Attack on Titan`` (identity). Parent folders are *never* recursively scanned
    for media, so a sibling ``Bleach`` directory cannot contaminate this result.
    """
    hints = series_folder_identity_candidates(folder)
    if not hints:
        return None, []

    print("\nFolder path identity evidence (nearest first): " + " → ".join(h.title for h in hints))

    # First use exact aliases from already-known profiles. This is local, fast and
    # deterministic. Importantly, only the folder labels are compared.
    for hint in hints:
        profile = profile_for_series_identity_hint(script_dir, hint)
        if profile is None:
            continue
        if not ensure_profile_cache(script_dir, profile, require_selected_order=require_selected_order, presentation_hint=hint.title):
            return None, hints
        print(f"Detected series: {display_series_name(profile)} (folder path: {hint.title})")
        return profile, hints

    # No local profile matched. Try each meaningful folder name against TheTVDB
    # in path order. Only a unique exact title/alias match is accepted silently.
    # Fuzzy/provider-ranked results still require the normal interactive search.
    try:
        token = get_tvdb_token()
    except Exception as exc:
        print(f"ERROR signing in to TheTVDB: {exc}")
        return None, hints

    for hint in hints:
        try:
            results = tvdb_search_series(token, hint.title, limit=50)
        except Exception:
            continue
        selected = choose_tvdb_series_from_identity(results, hint, files=discovery_manifest_for_folder(folder).files)
        if selected is None:
            continue
        name = str(selected.get("name") or selected.get("title") or hint.title)
        year = _tvdb_series_result_year(selected)
        suffix = f" ({year})" if year and year not in name else ""
        print(f"✓ TheTVDB identity: {name}{suffix} — matched folder alias {hint.title!r} — TVDB {selected['_series_id']}")
        # Folder aliases are discovery evidence. Use the provider's canonical show
        # name for a newly generated library profile rather than a season/release
        # folder spelling or localised alias. All provider aliases are persisted.
        profile = create_generated_profile(script_dir, selected, library_name=hint.title)
        if profile is None:
            return None, hints
        try:
            update_profile_metadata(script_dir, profile, token)
        except Exception as exc:
            print(f"ERROR caching TheTVDB metadata: {exc}")
            return None, hints
        if not ensure_profile_cache(
            script_dir, profile, token=token, require_selected_order=require_selected_order, presentation_hint=hint.title
        ):
            return None, hints
        return profile, hints

    return None, hints


def detect_profile_for_folder(script_dir: Path, folder: Path) -> Tuple[Optional[dict], float, List[Tuple[str, float]]]:
    """Score profiles from folder/file names only. No MKV is modified or opened.

    Returns (winner, confidence, ranking). Confidence is deliberately conservative:
    a weak/ambiguous result falls back to a user choice rather than guessing.
    """
    loaded = load_available_profiles(script_dir)
    if not loaded:
        return None, 0.0, []
    media_files = discover_media_files(folder, limit=250)
    samples = [folder.name] + [str(path.relative_to(folder)) for path in media_files]
    normalised_samples = [normalise_text(re.sub(r"[^\w]+", " ", sample)) for sample in samples]
    scores: List[Tuple[dict, float, int]] = []
    for _path, profile in loaded:
        aliases = profile_detection_aliases(profile)
        score = 0.0
        hits = 0
        for idx, sample in enumerate(normalised_samples):
            best = 0
            for alias in aliases:
                a = normalise_text(re.sub(r"[^\w]+", " ", alias))
                if a and re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", sample):
                    best = max(best, len(a) ** 2)
            if best:
                hits += 1
                score += best * (4 if idx == 0 else 1)
        scores.append((profile, score, hits))
    scores.sort(key=lambda row: row[1], reverse=True)
    ranking = [(row[0]["profile_name"], row[1]) for row in scores if row[1] > 0]
    if not scores or scores[0][1] <= 0:
        return None, 0.0, ranking
    top_profile, top_score, top_hits = scores[0]
    second_score = scores[1][1] if len(scores) > 1 else 0.0
    ratio = top_score / second_score if second_score > 0 else 99.0
    # 1.30 handles names such as Dragon Ball Z vs Dragon Ball, while still
    # refusing genuinely close matches. Folder-only matches are accepted only
    # when reasonably specific.
    confident = top_score >= 36 and ratio >= 1.30 and top_hits >= 1
    if not confident:
        return top_profile, min(0.89, ratio / 2.0), ranking
    confidence = min(0.99, 0.90 + min(0.09, (ratio - 1.30) * 0.08))
    return top_profile, confidence, ranking


def choose_profile_for_folder(script_dir: Path, folder: Path) -> Optional[dict]:
    detected, confidence, ranking = detect_profile_for_folder(script_dir, folder)
    if detected is not None and confidence >= 0.90:
        print(f"\nDetected series: {detected['profile_name']} (high confidence)")
        return detected
    if detected is not None:
        print(f"\nPossible series: {detected['profile_name']} (confidence too low to choose silently)")
        if ranking:
            print("Top profile matches: " + ", ".join(name for name, _ in ranking[:3]))
        confirm = input(f"Use {detected['profile_name']}? [Y/n]: ").strip().lower()
        if confirm in {"", "y", "yes"}:
            return detected
    print("\nKurina could not identify the series confidently. Choose a profile manually.")
    return choose_profile(script_dir)


def choose_profile(script_dir: Path) -> Optional[dict]:
    loaded = load_available_profiles(script_dir)
    if not loaded:
        print("ERROR: No usable profiles were found in the profiles folder.")
        return None
    if not loaded:
        return None
    if len(loaded) == 1:
        p, profile = loaded[0]
        print(f"Profile: {profile['profile_name']} ({p.name})")
        return profile

    print("\nChoose a series profile:")
    for idx, (p, profile) in enumerate(loaded, start=1):
        print(f"  {idx} — {profile['profile_name']} ({p.name})")
    raw = input("\nEnter profile number: ").strip()
    try:
        index = int(raw) - 1
        if 0 <= index < len(loaded):
            return loaded[index][1]
    except ValueError:
        pass
    print("Invalid selection. Nothing was changed.")
    return None


def _episode_field(item: dict, *names: str, default=None):
    for name in names:
        if name in item and item[name] is not None:
            return item[name]
    return default


def title_db_from_tvdb_cache(cache_path: Path, order_key: str = "official") -> TitleDB:
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    orders = data.get("orders", {}) if isinstance(data, dict) else {}
    selected = orders.get(order_key, [])
    if not isinstance(selected, list) or not selected:
        selected = orders.get("official", [])
        order_key = "official"
    absolute = orders.get("absolute", [])
    result = index_order(selected, absolute, f"TheTVDB cache: {cache_path.name} · {order_key}")
    result.cache_path = cache_path
    result.order = order_key
    names = data.get("season_names") or {}
    labels = names.get(order_key) if isinstance(names, dict) else None
    if isinstance(labels, dict):
        result.season_names.update({int(k): v for k, v in labels.items()
                                    if str(k).isdecimal() and isinstance(v, str)})
    for key, rows in orders.items():
        if key in {order_key, "absolute"} or not isinstance(rows, list):
            continue
        alternate = index_order(rows, [], key)
        if not alternate.identity_conflicts:
            result.other_orders[key] = tuple(eid for pair, eid in sorted(alternate.episode_ids.items()) if pair[0])
    # Compare complete absolute sequences by stable ID, never by assuming
    # their ordinal numbers are season-relative provider coordinates.
    if result.by_absolute and not result.conflicting_absolutes:
        absolute_ids = [result.episode_ids[row[:2]] for _, row in sorted(result.by_absolute.items()) if row[0]]
        result.other_orders["absolute"] = tuple(absolute_ids)
    return result


def load_titles(script_dir: Path, profile: dict) -> TitleDB:
    metadata = profile.get("metadata", {})
    cache_path = metadata_cache_path(script_dir, profile)
    if cache_path and cache_path.exists():
        try:
            cached = title_db_from_tvdb_cache(cache_path, resolved_episode_order(profile))
            if cached.by_season_episode:
                return cached
        except Exception as exc:
            print(f"WARNING: Could not load TVDB cache {cache_path.name}: {exc}")

    result = TitleDB(source="local CSV")
    titles_cfg = profile.get("titles", {})
    relative = str(titles_cfg.get("csv") or "").strip()
    if not relative:
        return result
    csv_path = (script_dir / relative).resolve()
    if not csv_path.exists():
        raise ValueError(f"Title database not found: {csv_path}")
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        if not {"season", "episode", "title"}.issubset(fields):
            raise ValueError(f"{csv_path.name} must contain season, episode, title (absolute is optional)")
        for row in reader:
            if not (row.get("season") or "").strip() or not (row.get("episode") or "").strip():
                continue
            season = int(row["season"])
            episode = int(row["episode"])
            title = (row.get("title") or "").strip()
            result.by_season_episode[(season, episode)] = title
            if (row.get("absolute") or "").strip():
                absolute = int(row["absolute"])
                result.by_absolute[absolute] = (season, episode, title)
    return result


# ---------- MKVToolNix ----------

def find_mkvmerge() -> Optional[str]:
    from_path = shutil.which("mkvmerge")
    if from_path:
        return from_path
    for candidate in MKVMERGE_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def find_mkvextract() -> Optional[str]:
    from_path = shutil.which("mkvextract")
    if from_path:
        return from_path
    for candidate in MKVEXTRACT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def subtitle_event_count(source: Path, track_id: int) -> Optional[int]:
    """Return subtitle packet/timestamp count without modifying the source.

    This is a secondary signal only. Kurina first trusts Matroska flags and clear
    semantic track names; event density is used when those signals cannot
    distinguish a likely signs/forced track from a full-dialogue track.
    """
    try:
        st = source.stat()
        key = (str(source.resolve()), int(track_id), int(st.st_size), int(st.st_mtime_ns))
    except OSError:
        return None
    if key in _SUBTITLE_EVENT_CACHE:
        return _SUBTITLE_EVENT_CACHE[key]
    mkvextract = find_mkvextract()
    if not mkvextract:
        _SUBTITLE_EVENT_CACHE[key] = None
        return None
    count: Optional[int] = None
    try:
        with tempfile.TemporaryDirectory(prefix="kurina-subtitles-") as td:
            out = Path(td) / f"track-{track_id}-timestamps.txt"
            proc = subprocess.run(
                [mkvextract, str(source), "timestamps_v2", f"{int(track_id)}:{out}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, timeout=90,
            )
            if proc.returncode == 0 and out.exists():
                lines = [line for line in out.read_text(encoding="utf-8", errors="replace").splitlines()
                         if line.strip() and not line.lstrip().startswith("#")]
                count = len(lines)
    except Exception:
        count = None
    _SUBTITLE_EVENT_CACHE[key] = count
    return count


def subtitle_role_evidence(track: Track, profile: dict) -> Tuple[int, int, List[str]]:
    """Return (forced_score, full_score, evidence) for subtitle-role inference."""
    text = track.text
    forced_score = 0
    full_score = 0
    evidence: List[str] = []
    if track.forced:
        forced_score += 120
        evidence.append("Matroska Forced flag")
    # Common anime/release terminology. Word boundaries avoid accidental matches
    # such as 'designs'.
    if re.search(r"\bforced\b|\bforeign(?: parts?)?\b|\bsigns?\b|\bsongs?\b|\bkaraoke\b", text):
        forced_score += 85
        evidence.append("track name suggests signs/forced content")
    configured = [normalise_text(str(k)) for k in profile.get("forced_keywords", []) if str(k).strip()]
    if any(k and k in text for k in configured):
        forced_score += 45
        if "profile forced-keyword rule" not in evidence:
            evidence.append("profile forced-keyword rule")
    if re.search(r"\bfull subs?\b|\bfull subtitles?\b|\bfull dialogue\b|\bdialogue\b", text):
        full_score += 90
        evidence.append("track name suggests full subtitles")
    if track.hearing_impaired or re.search(r"\bsdh\b|closed captions|\bcc\b", text):
        full_score += 65
        evidence.append("SDH/CC metadata suggests full subtitles")
    if track.default:
        # Default is weak supporting evidence only; it must never override clear
        # signs/forced semantics.
        full_score += 8
    return forced_score, full_score, evidence


def split_subtitle_role_candidates(tracks: List[Track], plan: EpisodePlan, profile: dict, lang: str) -> Tuple[List[Track], List[Track]]:
    """Split same-language subtitles into likely forced/signs and full tracks.

    Evidence order: explicit flags -> semantic track names -> event density.
    Ambiguous leftovers remain full candidates so the existing conservative tie
    logic can still stop and ask rather than silently discarding tracks.
    """
    usable = [t for t in tracks if not t.commentary]
    forced: List[Track] = []
    full: List[Track] = []
    unknown: List[Track] = []
    evidence_by_id: Dict[int, List[str]] = {}
    for track in usable:
        fscore, uscore, evidence = subtitle_role_evidence(track, profile)
        evidence_by_id[track.id] = evidence
        if track.forced or (fscore >= 70 and fscore >= uscore + 25):
            forced.append(track)
        elif uscore >= 70 and uscore >= fscore + 25:
            full.append(track)
        else:
            unknown.append(track)

    # When names/flags are inconclusive, a very sparse subtitle track beside a
    # much denser one is strong evidence for signs/forced vs full dialogue.
    if len(unknown) >= 2 and not forced and not full:
        counts = [(subtitle_event_count(plan.source, t.id), t) for t in unknown]
        valid = [(c, t) for c, t in counts if isinstance(c, int) and c > 0]
        if len(valid) >= 2:
            valid.sort(key=lambda x: x[0])
            low_count, low = valid[0]
            high_count, high = valid[-1]
            if high_count >= max(40, low_count * 3) and low_count <= int(high_count * 0.40):
                forced.append(low)
                full.append(high)
                for stream, role in ((low, "forced"), (high, "full")):
                    plan.track_identities[stream.id] = _describe_track(
                        stream, plan, profile, role, f"event density {low_count}/{high_count}")
                unknown = [t for t in unknown if t.id not in {low.id, high.id}]
                plan.info.append(
                    f"Kurina inferred {low.name or 'track '+str(low.id)} as signs/forced and "
                    f"{high.name or 'track '+str(high.id)} as full {LANG_DISPLAY.get(lang, lang)} subtitles "
                    f"from subtitle-event density ({low_count} vs {high_count} events)"
                )

    for track in forced:
        evidence = evidence_by_id.get(track.id, [])
        if evidence:
            plan.info.append(
                f"Kurina classified {track.name or 'track '+str(track.id)} as {LANG_DISPLAY.get(lang, lang)} signs/forced "
                f"({'; '.join(evidence)})"
            )
    for track in full:
        evidence = evidence_by_id.get(track.id, [])
        if evidence:
            plan.info.append(
                f"Kurina classified {track.name or 'track '+str(track.id)} as full {LANG_DISPLAY.get(lang, lang)} subtitles "
                f"({'; '.join(evidence)})"
            )

    # Unknown tracks are conservatively treated as possible full subtitles unless
    # a clear role decision already excludes them. This preserves REVIEW behavior
    # when the evidence is genuinely weak.
    full.extend(unknown)
    return dedupe_tracks(forced), dedupe_tracks(full)


def identify_mkv(mkvmerge: str, path: Path) -> dict:
    proc = subprocess.run(
        [mkvmerge, "-J", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"mkvmerge returned {proc.returncode}")
    return json.loads(proc.stdout)


def tracks_from_json(data: dict) -> List[Track]:
    tracks: List[Track] = []
    for item in data.get("tracks", []):
        p = item.get("properties", {})
        channels = p.get("audio_channels")
        try:
            channels = int(channels) if channels is not None else None
        except (TypeError, ValueError):
            channels = None
        entries = p.get("num_index_entries")
        try:
            entries = int(entries) if entries is not None else None
        except (TypeError, ValueError):
            entries = None
        name = str(p.get("track_name") or "")
        n = normalise_text(name)
        commentary = bool(p.get("commentary", False)) or "commentary" in n
        hearing = bool(p.get("hearing_impaired", False)) or bool(re.search(r"\bsdh\b|hearing impaired|closed captions|\bcc\b", n))
        visual = bool(p.get("visual_impaired", False)) or bool(re.search(r"audio description|descriptive audio|described audio|\bad\b", n))
        tracks.append(
            Track(
                id=int(item["id"]),
                type=item.get("type", ""),
                language=str(p.get("language") or ""),
                language_ietf=str(p.get("language_ietf") or ""),
                name=name,
                default=bool(p.get("default_track", False)),
                forced=bool(p.get("forced_track", False)),
                commentary=commentary,
                hearing_impaired=hearing,
                visual_impaired=visual,
                codec=str(item.get("codec") or p.get("codec_id") or ""),
                channels=channels,
                num_index_entries=entries,
                raw=item,
            )
        )
    return tracks


def track_language(track: Track) -> str:
    return semantic.language_claim(track, LANG_ALIASES)[0]


def track_bcp47(track: Track) -> str:
    if track.language_ietf:
        return canonical_bcp47(track.language_ietf)
    lang = track_language(track)
    return lang


# ---------- v0.8 evidence / resolution boundary ----------

def build_episode_identity_inference(
    script_dir: Path,
    selected_root: Path,
    files: List[Path],
    profile: dict,
    titles: TitleDB,
) -> EpisodeBatchInference:
    """Build one batch-scoped episode inference before per-file planning.

    This is intentionally read-only.  It gives the planner a structural baseline
    (for example numeric-only filenames) plus contradiction flags; the protected
    remux engine remains downstream and unchanged.
    """
    try:
        profiles = [candidate for _path, candidate in load_available_profiles(script_dir)]
        aliases = _app_known_series_alias_map(profiles, profile)
    except Exception:
        aliases = {}
    discovery_manifest = discovery_manifest_for_folder(selected_root, files=files)
    names = {}
    if any(collection_folder(path, selected_root) and not explicit_pairs(path.stem) for path in files):
        names = {s: season_name_for_output(profile, s) for s in {s for s, _ in titles.by_season_episode} if s}
    return _app_build_episode_batch_inference(
        season_names=names,
        files=files,
        selected_root=selected_root,
        profile=profile,
        titles=titles,
        other_series_aliases=aliases,
        discovery_manifest=discovery_manifest,
    )


def confirm_episode_mapping(inference, previous=None):
    decision = inference.translation if inference else None
    if decision:
        if decision.state != "pending":
            return
        saved = previous.translation if previous else None
        if decision.matches(saved):
            accepted = True
        else:
            print("\n".join(decision.preview_lines()))
            accepted = input("Use this provider mapping for this batch? [y/N] ").strip().lower() in {"y", "yes"}
        decision.state = "confirmed" if accepted else "declined"
        for path in decision.coordinates:
            resolution = inference.mapping_for(path).resolution
            if accepted and resolution.action is ResolutionAction.ASK:
                resolution.action = ResolutionAction.AUTO
                resolution.reason = "Release order confirmed for this selection"
            elif not accepted:
                resolution.reason = "Translation declined. Review the selected provider order."
        if accepted:
            inference.batch_resolution.action = ResolutionAction.AUTO
        return
    if not inference or not inference.preview or inference.preview_answered:
        return
    inference.preview_answered = True
    print("EPISODE MAPPING REVIEW")
    print(inference.batch_resolution.reason)
    seen = set()
    for path, ((s, e), (a, b)) in inference.preview.items():
        if s not in seen:
            print(f"{path.relative_to(inference.selected_root)} → S{s:02}E{e:02} (absolute alternative S{a:02}E{b:02})")
            seen.add(s)
    if input("Confirm suggested collection mapping for this batch? [y/N] ").strip().lower() not in {"y", "yes"}:
        return
    for mapping in inference.mappings.values():
        if mapping.interpretation.value == "collection-local" and mapping.resolution.action is ResolutionAction.ASK:
            mapping.resolution.action = ResolutionAction.AUTO
            mapping.resolution.reason = "Collection mapping confirmed by user"
    inference.batch_resolution.action = ResolutionAction.AUTO


def print_episode_identity_inference(inference: Optional[EpisodeBatchInference]) -> None:
    if inference is None or not inference.applies:
        return
    print("\n" + "-" * 74)
    print("EPISODE IDENTITY — BASELINE + RED FLAGS")
    print("-" * 74)
    for line in inference.summary_lines():
        print(line)
    if inference.batch_resolution and inference.batch_resolution.hypothesis:
        for evidence in inference.batch_resolution.evidence:
            prefix = "✓" if evidence.supports else "⚠"
            print(f"  {prefix} {evidence.message}")
    if inference.blocked_count or inference.ask_count:
        print("Kurina will explain the affected file(s) during pre-flight instead of silently guessing.")
    print("-" * 74)


def episode_identity_inference_report_lines(inference: Optional[EpisodeBatchInference]) -> List[str]:
    if inference is None or not inference.applies:
        return []
    lines = ["IDENTITY INFERENCE", "────────────────────────────────────────"]
    lines.extend(inference.summary_lines())
    if inference.translation:
        lines.extend(inference.translation.diagnostics())
    if inference.batch_resolution and inference.batch_resolution.hypothesis:
        lines.append("  Supporting evidence:")
        for evidence in inference.batch_resolution.evidence:
            prefix = "✓" if evidence.supports else "⚠"
            lines.append(f"    {prefix} {evidence.message}")
    lines.append("")
    return lines


# ---------- episode identification ----------

def source_folder_season(path: Path) -> Optional[int]:
    """Compatibility wrapper over the v0.8 structural season parser."""
    return _app_explicit_season_from_path(path)


def absolute_to_season_episode(absolute: int, counts: List[int]) -> Tuple[int, int]:
    return _app_absolute_to_season_episode(absolute, counts)


def extract_absolute_episode(filename: str, profile: dict) -> Optional[int]:
    cfg = profile["episode_detection"]
    max_ep = int(cfg.get("max_absolute_episode") or sum(cfg.get("season_counts", [])) or 9999)
    return _app_parse_explicit_absolute(filename, cfg.get("show_tokens", []), max_ep)


def extract_season_episode(filename: str, folder_season: Optional[int]) -> Optional[Tuple[int, int]]:
    return _app_parse_explicit_season_episode(filename, folder_season)


def _alias_match_text(source: Path) -> str:
    # Release aliases should survive punctuation-heavy scene naming such as
    # BLEACH.Thousand-Year.Blood.War.S02E01. Normalise separators to spaces.
    raw = str(source).lower()
    raw = unicodedata.normalize("NFKD", raw)
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", raw).strip()


def apply_season_alias(source: Path, pair: Optional[Tuple[int, int]], profile: dict, plan: EpisodePlan) -> Optional[Tuple[int, int]]:
    if pair is None:
        return None
    source_season, source_episode = pair
    haystack = _alias_match_text(source)
    for rule in profile.get("season_alias_rules", []):
        needles = [re.sub(r"[^a-z0-9]+", " ", str(x).lower()).strip() for x in rule.get("match_any", [])]
        if needles and not any(n and n in haystack for n in needles):
            continue
        mapping = rule.get("source_to_target", {}).get(str(source_season))
        if not mapping:
            continue
        target_season = int(mapping["season"])
        episode_offset = int(mapping.get("episode_offset", 0))
        target_episode = source_episode + episode_offset
        name = str(rule.get("name") or "release alias")
        plan.info.append(
            f"Release season alias ({name}): S{source_season:02d}E{source_episode:02d} → "
            f"S{target_season:02d}E{target_episode:02d}"
        )
        return target_season, target_episode
    return pair


def _apply_episode_inference_mapping(
    source: Path,
    plan: EpisodePlan,
    episode_inference: Optional[EpisodeBatchInference],
) -> bool:
    """Apply the shared episode claim or surface its scoped contradictions."""
    if episode_inference is None:
        return False
    mapping = episode_inference.mapping_for(source)
    if mapping is None:
        return False
    plan.identity_resolution = mapping.resolution
    plan.risk_flags.extend(mapping.resolution.flags)
    if mapping.resolution.action is not ResolutionAction.AUTO:
        if mapping.resolution.flags:
            contradictions = [e.message for e in mapping.resolution.evidence if not e.supports]
            detail = f" — {contradictions[0]}" if contradictions else ""
            for flag in mapping.resolution.flags:
                remedy = f" Remedy: {flag.remedy}" if flag.remedy else ""
                plan.reviews.append(f"{flag.message}{detail}.{remedy}".strip())
        else:
            plan.reviews.append(
                f"Episode identity inference requires review: {mapping.resolution.reason or mapping.resolution.confidence.value}"
            )
        return False
    identity = mapping.identity
    if identity.season is None or identity.episode is None:
        plan.reviews.append("Episode identity inference could not produce a season/episode mapping")
        return False
    plan.identity.absolute = identity.absolute
    plan.identity.season = identity.season
    plan.identity.episode = identity.episode
    plan.identity.title = identity.title
    plan.info.append(
        f"Episode identity inferred from batch structure: {source.name} → "
        f"S{identity.season:02d}E{identity.episode:02d}"
        + (f" (absolute {identity.absolute})" if identity.absolute is not None else "")
        + f" · confidence {mapping.resolution.confidence.value}"
    )
    return True


def _apply_embedded_series_red_flag(
    plan: EpisodePlan,
    profile: dict,
    episode_inference: Optional[EpisodeBatchInference],
) -> None:
    if episode_inference is None or not episode_inference.other_series_aliases:
        return
    data = plan.source_json or {}
    title = str(data.get("container", {}).get("properties", {}).get("title") or "").strip()
    if not title:
        return
    flag = _app_embedded_series_conflict(
        container_title=title,
        current_profile=profile,
        other_aliases=episode_inference.other_series_aliases,
    )
    if flag is None:
        return
    plan.risk_flags.append(flag)
    remedy = f" Remedy: {flag.remedy}" if flag.remedy else ""
    plan.reviews.append(f"{flag.message}.{remedy}".strip())


def identify_episode(source: Path, profile: dict, titles: TitleDB, plan: EpisodePlan, episode_inference: Optional[EpisodeBatchInference] = None) -> None:
    cfg = profile["episode_detection"]
    mode = str(cfg.get("mode") or "season_episode").strip().lower()
    plan.source_season = source_folder_season(source)

    # Plex-style SxxEyy is normally strong evidence, but some releases restart their
    # own season numbering (e.g. Bleach: Thousand-Year Blood War). A profile-level
    # alias can translate the release numbering into the library/TVDB numbering.
    raw_pair = extract_season_episode(source.name, plan.source_season)
    plex_pair = apply_season_alias(source, raw_pair, profile, plan)
    alias_used = raw_pair is not None and plex_pair is not None and raw_pair != plex_pair

    mapping = episode_inference.mapping_for(source) if episode_inference else None
    translation = episode_inference.translation if episode_inference else None
    if translation and source in translation.sources and not alias_used:
        if not translation.confirmed:
            plan.numbering_issue = f"Numbering translation {translation.state}: {translation.reason}"
            plan.reviews.append(plan.numbering_issue)
            return
        plan.coordinate = translation.coordinates[source]
        if (titles.order != plan.coordinate.order or
                titles.episode_ids.get(plan.coordinate.canonical) != plan.coordinate.provider_id):
            plan.numbering_issue = "Provider episode changed. Reassess the numbering scheme."
            plan.reviews.append(plan.numbering_issue)
            return
        plan.info.append(plan.coordinate.describe())
    if len(set(explicit_pairs(source.stem))) > 1:
        plan.reviews.append("Conflicting explicit episode identifiers. Verify the source numbering.")
        return
    if mapping and not alias_used and mapping.resolution.action is not ResolutionAction.AUTO:
        _apply_episode_inference_mapping(source, plan, episode_inference)
        return
    if mapping and not alias_used and mapping.identity.season is not None:
        # Apply the same structural evidence before weaker profile show-token guesses.
        _apply_episode_inference_mapping(source, plan, episode_inference)
        plex_pair = (mapping.identity.season, mapping.identity.episode)
    if mode == "absolute" and plex_pair is not None:
        plan.identity.season, plan.identity.episode = plex_pair
        plan.identity.title = titles.by_season_episode.get(plex_pair, "")
        for absolute, row in titles.by_absolute.items():
            if row[:2] == plex_pair:
                plan.identity.absolute = absolute
                break
    elif mode == "absolute":
        absolute = extract_absolute_episode(source.name, profile)
        if absolute is None:
            if not _apply_episode_inference_mapping(source, plan, episode_inference):
                if not plan.reviews:
                    plan.reviews.append("Could not determine absolute episode number from filename or batch context")
                return
            absolute = plan.identity.absolute
            # Batch inference already supplied the selected-order identity/title.
            if plan.identity.season is not None and plan.identity.episode is not None:
                pass
            else:
                plan.reviews.append("Batch inference supplied no season/episode representation")
                return
        else:
            plan.identity.absolute = absolute

        if plan.identity.season is not None and plan.identity.episode is not None:
            title_row = None
        else:
            title_row = titles.by_absolute.get(absolute) if absolute is not None else None

        if title_row:
            season, episode, title = title_row
            plan.identity.season, plan.identity.episode, plan.identity.title = season, episode, title
        elif plan.identity.season is None or plan.identity.episode is None:
            counts = [int(x) for x in cfg.get("season_counts", [])]
            if not counts:
                plan.metadata_issues.append(f"No cached absolute mapping is available for episode {absolute}")
                return
            try:
                season, episode = absolute_to_season_episode(absolute, counts)
            except ValueError as exc:
                plan.reviews.append(str(exc))
                return
            plan.identity.season, plan.identity.episode = season, episode
            plan.identity.title = titles.by_season_episode.get((season, episode), "")

    elif mode in {"season_episode", "auto"}:
        pair = plex_pair
        if pair is None and mode == "auto":
            absolute = extract_absolute_episode(source.name, profile)
            if absolute is not None:
                plan.identity.absolute = absolute
                title_row = titles.by_absolute.get(absolute)
                if title_row:
                    pair = title_row[:2]
                    plan.identity.title = title_row[2]
                elif cfg.get("season_counts"):
                    try:
                        pair = absolute_to_season_episode(absolute, [int(x) for x in cfg["season_counts"]])
                    except ValueError as exc:
                        plan.reviews.append(str(exc))
                        return
        if pair is None:
            if _apply_episode_inference_mapping(source, plan, episode_inference):
                pair = (int(plan.identity.season), int(plan.identity.episode))
            else:
                if not plan.reviews:
                    plan.reviews.append("Could not determine season/episode from filename, folders, or batch context")
                return
        plan.identity.season, plan.identity.episode = pair
        if not plan.identity.title:
            plan.identity.title = titles.by_season_episode.get(pair, "")
        if plan.identity.absolute is None:
            for absolute, row in titles.by_absolute.items():
                if row[:2] == pair:
                    plan.identity.absolute = absolute
                    break
    else:
        plan.reviews.append(f"Unsupported episode_detection mode: {mode}")
        return

    if (
        not alias_used
        and plan.coordinate is None
        and plan.source_season is not None
        and plan.identity.season is not None
        and plan.source_season != plan.identity.season
    ):
        if plan.identity.absolute is not None and not explicit_pairs(source.stem):
            # Absolute-numbered anime releases often use release/arc "Season"
            # folders that do not match TheTVDB's official season boundaries.
            # The verified absolute -> official mapping is authoritative here.
            plan.info.append(
                f"Release folder says Season {plan.source_season:02d}; absolute episode mapping places it in the selected episode order Season {plan.identity.season:02d}"
            )
        else:
            plan.reviews.append(
                f"Source folder suggests Season {plan.source_season:02d}, but episode identity maps to Season {plan.identity.season:02d} in the selected episode order"
            )

    pair = plan.identity.season, plan.identity.episode
    if pair in titles.provider_issues:
        plan.metadata_issues.append(
            f"S{pair[0]:02d}E{pair[1]:02d}: {titles.provider_issues[pair]}. "
            "Review this episode's metadata or refresh its provider order."
        )
    elif profile.get("titles", {}).get("required", False) and not plan.identity.title:
        if plan.identity.absolute is not None:
            plan.metadata_issues.append(f"Absolute episode {plan.identity.absolute} is missing from the title database/cache")
        else:
            plan.metadata_issues.append(
                f"S{plan.identity.season:02d}E{plan.identity.episode:02d} is missing from the title database/cache"
            )


def _meaningful_season_name(value: object, season_number: int) -> str:
    name = str(value or "").strip()
    if not name:
        return ""
    folded = normalise_text(name)
    generic = {
        "unknown", "season", f"season {season_number}", f"season {season_number:02d}",
        str(season_number), str(season_number).zfill(2),
    }
    if folded in generic:
        return ""
    return name


def season_name_for_output(profile: dict, season_number: int) -> str:
    """Return the selected TVDB order's human season name when cached.

    New caches store a dedicated season_names map.  Older v0.5 caches may
    already contain TVDB's translated ``seasonName`` on episode rows, so Kurina
    can benefit without requiring a destructive migration or mandatory refresh.
    """
    try:
        cache_path = metadata_cache_path(Path("."), profile)
        if not cache_path or not cache_path.exists():
            return ""
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        order_key = resolved_episode_order(profile, data)
        names = data.get("season_names", {}) if isinstance(data, dict) else {}
        order_names = names.get(order_key, {}) if isinstance(names, dict) else {}
        if isinstance(order_names, dict):
            value = order_names.get(str(int(season_number)), order_names.get(int(season_number)))
            meaningful = _meaningful_season_name(value, season_number)
            if meaningful:
                return meaningful
        rows = data.get("orders", {}).get(order_key, []) if isinstance(data, dict) else []
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                try:
                    row_season = int(_episode_field(row, "seasonNumber", "season", default=-1) or -1)
                except (TypeError, ValueError):
                    continue
                if row_season != int(season_number):
                    continue
                for field_name in ("seasonName", "season_name", "_kurina_season_name"):
                    meaningful = _meaningful_season_name(row.get(field_name), season_number)
                    if meaningful:
                        return meaningful
    except Exception:
        pass
    return ""


def _season_number_from_folder_name(name: str) -> Optional[int]:
    """Read the season number from a managed season-folder name.

    Both the legacy ``Season 08`` form and the v0.5.4
    ``Season 8 - <TVDB name>`` form are recognised.
    """
    match = re.match(r"^season\s+0*(\d+)(?:\s*-.*)?$", normalise_text(name))
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def season_folder_for_output(output_root: Path, profile: dict, season_number: int, *, season_title=None) -> str:
    """Return a stable additive destination folder for one TVDB season.

    Once Kurina has created/used a season container, later partial batches reuse
    that same container instead of creating a second representation because
    metadata naming changed between runs.  No existing folder is renamed or
    replaced here.
    """
    output_cfg = profile["output"]
    show = portable_filename_component(display_series_name(profile), fallback="Series")
    if season_title is None:
        season_title = season_name_for_output(profile, int(season_number))
    season_name = portable_filename_component(season_title)
    if season_name:
        desired = f"Season {int(season_number)} - {season_name}"
    else:
        desired = str(output_cfg.get("season_folder_pattern") or "Season {season:02d}").format(
            season=season_number, episode=0, show=show, title=""
        )

    desired_path = output_root / desired
    if desired_path.exists() and desired_path.is_dir():
        return desired

    # If one managed folder for this season already exists, preserve continuity
    # and add the new batch to it.  This also bridges pre-v0.5.4 ``Season 08``
    # folders to later TVDB-named batches without destructive migration.
    candidates: List[Path] = []
    if output_root.exists():
        try:
            for child in output_root.iterdir():
                if not child.is_dir() or child.name == VERSIONS_DIRNAME:
                    continue
                if _season_number_from_folder_name(child.name) == int(season_number):
                    candidates.append(child)
        except OSError:
            candidates = []
    if len(candidates) == 1:
        existing_name = candidates[0].name
        # Preserve continuity only when the existing container is itself
        # portable. Reusing an old season name containing SMB/Windows-illegal
        # characters would recreate the exact class of NAS mangling this
        # boundary is designed to prevent.
        if portable_filename_component(existing_name, fallback=desired) == existing_name:
            return existing_name

    return desired


def render_output_path(output_root: Path, profile: dict, identity: EpisodeIdentity) -> Optional[Path]:
    if identity.season is None or identity.episode is None:
        return None
    show = portable_filename_component(display_series_name(profile), fallback="Series")
    season_title = season_name_for_output(profile, identity.season)
    season_folder = season_folder_for_output(output_root, profile, identity.season, season_title=season_title)
    if season_folder != f"Season {identity.season} - {portable_filename_component(season_title)}":
        # A pre-existing generic folder may lack the context a shorter title needs.
        season_title = ""
    pattern = str(load_user_settings().get("filename_pattern") or DEFAULT_FILENAME_PATTERN)
    title = episode_presentation(season_title, identity.title or "").filename_title
    if not title:
        pattern = pattern.replace(" - {title}", "").replace("{title}", "")
    filename = pattern.format(
        show=show, season=identity.season, episode=identity.episode,
        absolute=identity.absolute or 0, title=title
    )
    if not filename.lower().endswith(".mkv"):
        filename += ".mkv"
    # Sanitize the final rendered stem as a second boundary. This protects
    # custom filename patterns as well as metadata fields: no user pattern can
    # accidentally re-introduce an SMB/Windows-reserved character after the
    # show/title components were cleaned.
    rendered_stem = filename[:-4] if filename.lower().endswith(".mkv") else filename
    rendered_stem = portable_filename_component(
        rendered_stem,
        fallback=f"{show} s{int(identity.season):02d}e{int(identity.episode):02d}",
    )
    filename = rendered_stem + ".mkv"
    filename = SPACE_RE.sub(" ", filename).strip()
    return output_root / season_folder / filename



# ---------- track selection ----------

def inferred_regional_bcp47(track: Track, lang: str) -> Tuple[str, str]:
    """Infer a regional language tag from a human track name.

    This is deliberately a secondary signal. An explicit regional IETF tag such
    as ``es-419`` or ``pt-BR`` remains authoritative. The inference exists for
    common releases that tag multiple regional variants only as ``es`` / ``pt``
    while spelling the region out in the track name.
    """
    text = track.text
    if not text:
        return "", ""

    regions = {r for base, r in semantic.title_regions(text) if base == lang}
    if len(regions) == 1:
        return f"{lang}-{next(iter(regions))}", "track name indicates region"
    return "", ""


def effective_regional_bcp47(track: Track, lang: str) -> Tuple[str, str]:
    """Return the best regional tag plus a short evidence description."""
    explicit = track_bcp47(track)
    explicit_lower = explicit.lower()
    # A real region/script subtag outranks name inference.
    if explicit_lower and "-" in explicit_lower and explicit_lower.split("-")[0] == lang:
        return explicit, "explicit IETF language tag"
    inferred, evidence = inferred_regional_bcp47(track, lang)
    if inferred:
        return inferred, evidence
    return explicit, "base language tag" if explicit else ""


def regional_score(track: Track, lang: str, profile: dict) -> int:
    prefs = [canonical_bcp47(str(x)).lower() for x in profile.get("regional_preferences", {}).get(lang, [])]
    if not prefs:
        return 0
    tag, _evidence = effective_regional_bcp47(track, lang)
    tag = tag.lower()
    if not tag:
        return 0
    try:
        idx = prefs.index(tag)
        return (len(prefs) - idx) * 100
    except ValueError:
        # Same base language but an unlisted region is still usable, just not preferred.
        if tag.split("-")[0] == lang:
            return 10
    return 0


def name_rule_score(track: Track, lang: str, profile: dict) -> int:
    score = 0
    for rule in profile.get("subtitle_name_rules", {}).get(lang, []):
        needle = normalise_text(str(rule.get("contains") or ""))
        if needle and needle in track.text:
            score += int(rule.get("score") or 0)
    return score


def looks_forced_sub(track: Track, profile: dict) -> bool:
    forced_score, full_score, _evidence = subtitle_role_evidence(track, profile)
    return forced_score >= 70 and forced_score >= full_score + 25


def audio_score(track: Track, lang: str, profile: dict) -> int:
    score = regional_score(track, lang, profile)
    if track.default:
        score += int(profile.get("scoring", {}).get("source_default_audio_bonus", 35))
    # Metadata describing special-purpose tracks is a strong negative signal.
    if track.commentary:
        score -= 10000
    if track.visual_impaired:
        score -= 10000
    return score


def subtitle_score(track: Track, lang: str, profile: dict, forced: bool) -> int:
    score = regional_score(track, lang, profile) + name_rule_score(track, lang, profile)
    if track.default:
        score += int(profile.get("scoring", {}).get("source_default_subtitle_bonus", 40 if not forced else 15))
    if track.commentary:
        score -= 10000
    if track.hearing_impaired:
        score -= 60
    if forced and track.forced:
        score += 20  # real Matroska Forced flag is stronger evidence than naming alone
    if not forced and "full subtitle" in track.text:
        score += 20
    return score


def choose_unique_best(candidates: List[Track], score_func, label: str, plan: EpisodePlan, *, force_review: bool = False) -> Optional[Track]:
    if not candidates:
        return None
    scored = sorted(((score_func(t), t) for t in candidates), key=lambda x: (x[0], -x[1].id), reverse=True)
    top_score = scored[0][0]
    winners = [t for score, t in scored if score == top_score]
    # A full-series restart is a deliberate policy reset point. When the batch
    # includes the canonical first episode, Kurina revalidates *ranked* source
    # choices instead of silently reusing historical scoring/profile bias. Clear
    # semantic classifications (e.g. commentary vs normal, signs vs dialogue) are
    # still applied before candidates reach this function.
    review_candidates = candidates if force_review and len(candidates) > 1 else winners
    if len(review_candidates) != 1:
        winners = [track for _, track in scored]  # ranking never limits a review
        # Track names are often duplicated in enthusiast releases. Include the
        # technical identity already exposed by MKVToolNix so assessment reports
        # do not present two visually identical choices.
        details = ", ".join(
            f"track {t.id} {t.name!r} [{t.language_ietf or t.language or 'und'}; {_track_static_summary(t)}]"
            for t in winners
        )
        message = f"Ambiguous {label}: {details}"
        plan.reviews.append(message)
        plan.ambiguities.append({
            "label": label,
            "candidate_ids": [t.id for t in winners],
            "message": message,
        })
        return None
    return winners[0]


def _describe_track(track, plan, profile, hint="", reason=""):
    evidence = []
    if track.type == "audio":
        family = audio_source_family_key(track)
    else:
        family = subtitle_source_family_key(track)
        forced, full, evidence = subtitle_role_evidence(track, profile)
        if not hint:
            if forced >= 70 and forced >= full + 25:
                hint = "forced"
            elif full >= 70 and full >= forced + 25:
                hint = "full"
    if reason:
        evidence.append(reason)
    return semantic.describe(track, LANG_ALIASES, family, plan.source, hint, evidence)


def _rank_tracks(candidates, profile, plan, role, label, score, refresh):
    if not candidates:
        return None
    lang = role.split(":")[1]
    prefs = [canonical_bcp47(tag) for tag in profile.get("regional_preferences", {}).get(lang, [])]
    identities = [plan.track_identities[t.id] for t in candidates]
    if not refresh and len(candidates) > 1:
        saved = (_load_saved_audio_source_preference(profile, role) if role.startswith("audio:")
                 else _load_role_source_preference(profile, role))
        index = semantic.remembered_index(saved, identities)
        if index is not None:
            for other in candidates:
                if other != candidates[index]:
                    plan.excluded_ids.add(other.id)
                    plan.exclusion_reasons[other.id] = f"remembered user choice of {candidates[index].id}"
            plan.info.append(f"Remembered semantic choice for {label}")
            return candidates[index]
    choice = semantic.regional_choice(identities, prefs)
    if not refresh and isinstance(choice, Track) and regional_equivalents(identities):
        for alternate in candidates:
            if alternate != choice:
                plan.superseded_by[alternate.id] = choice.id
                plan.exclusion_reasons[alternate.id] = f"preferred regional equivalent {choice.id} for {role}"
        plan.info.append(f"Preferred regional variant for {label}: {choice.name or choice.language_ietf}")
        return choice
    if len(identities) == 1 and identities[0].role == "sdh":
        plan.info.append(f"Accessibility subtitle available for {label}. Confirm use as full dialogue.")
        # An accessibility variant requires confirmation before substitution.
        return None
    # A numerical bonus alone cannot authorise omission of a different source.
    return choose_unique_best(candidates, score, label, plan, force_review=len(candidates) > 1)


def _account_tracks(plan, profile):
    """Only resolved policy exclusions may enter the remux omission list."""
    selected = {t.id for t in plan.roles.values()}
    pending = {i for a in plan.ambiguities for i in a["candidate_ids"]}
    for key, claim in plan.track_identities.items():
        t = claim.track
        if key in selected or key in pending:
            continue
        config = profile["audio" if t.type == "audio" else "subtitles"]
        reason = ""
        if claim.language and not claim.conflict and claim.role != "unknown":
            if claim.role == "commentary" and config.get("exclude_commentary") is True:
                reason = "profile excludes commentary"
            elif key in plan.exclusion_reasons:
                reason = plan.exclusion_reasons[key]
        if not reason:
            evidence = ", ".join(claim.evidence) or "insufficient metadata"
            msg = (f"Unresolved {t.type} track {key} ({t.codec}, {t.name or 'unnamed'}): "
                   f"{evidence}. Confirm language and role or explicitly exclude this track.")
            plan.reviews.append(msg)
            plan.ambiguities.append(dict(label=f"unresolved {t.type}", candidate_ids=[key],
                                         message=msg, unresolved=True))
        else:
            plan.exclusion_reasons[key] = reason
            plan.drop_tracks.append(t)
            plan.info.append(f"Profile excludes {t.type} track {key} ({claim.language}, {claim.role})")


def classify_tracks(data: dict, profile: dict, plan: EpisodePlan, *, review_ranked_choices: bool = False) -> None:
    tracks = tracks_from_json(data)
    videos = [t for t in tracks if t.type == "video"]
    plan.source_json = data
    plan.track_identities = {t.id: _describe_track(t, plan, profile) for t in tracks
                             if t.type in {"audio", "subtitles"}}
    usable = [i.track for i in plan.track_identities.values() if i.language and not i.conflict]
    audios = [t for t in usable if t.type == "audio"]
    subs = [t for t in usable if t.type == "subtitles"]

    if len(videos) != 1:
        plan.reviews.append(f"Expected exactly 1 video track; found {len(videos)}")
    else:
        plan.roles["video"] = videos[0]

    audio_cfg = profile["audio"]
    audio_order = [canonical_language_value(str(x)) for x in audio_cfg.get("order", [])]
    required_audio = {canonical_language_value(str(x)) for x in audio_cfg.get("required", [])}
    preferred_audio = {canonical_language_value(str(x)) for x in audio_cfg.get("preferred", audio_cfg.get("hold_if_missing", []))}
    desired_audio = [x for x in audio_order if x]

    for lang in desired_audio:
        matches = [t for t in audios if track_language(t) == lang]
        if not matches:
            if lang in required_audio:
                plan.reviews.append(f"Missing required {LANG_DISPLAY.get(lang, lang)} audio")
            elif lang in preferred_audio:
                plan.incomplete.append(f"Missing {LANG_DISPLAY.get(lang, lang)} audio")
            continue

        normal = [t for t in matches if not t.commentary and not t.visual_impaired]
        if not normal:
            if lang in required_audio or lang in preferred_audio:
                plan.reviews.append(
                    f"Only special-purpose {LANG_DISPLAY.get(lang, lang)} audio found (commentary/audio-description); refusing to use it as the main track"
                )
            else:
                plan.info.append(f"Ignoring optional special-purpose {LANG_DISPLAY.get(lang, lang)} audio")
            continue

        chosen = _rank_tracks(normal, profile, plan, f"audio:{lang}",
                              f"{LANG_DISPLAY.get(lang, lang)} audio",
                              lambda t: audio_score(t, lang, profile), review_ranked_choices)
        if chosen:
            plan.roles[f"audio:{lang}"] = chosen

    sub_cfg = profile["subtitles"]
    full_order = [canonical_language_value(str(x)) for x in sub_cfg.get("full_order", [])]
    forced_order = [canonical_language_value(str(x)) for x in sub_cfg.get("forced_order", [])]
    required_full = {canonical_language_value(str(x)) for x in sub_cfg.get("required_full", [])}
    preferred_full = {canonical_language_value(str(x)) for x in sub_cfg.get("preferred_full", sub_cfg.get("hold_if_missing_full", []))}
    desired_sub_langs = [x for x in dict.fromkeys(full_order + forced_order) if x]

    for lang in desired_sub_langs:
        lang_subs = [t for t in subs if track_language(t) == lang]
        forced_candidates, full_candidates = split_subtitle_role_candidates(lang_subs, plan, profile, lang)

        if lang in full_order:
            if not full_candidates:
                if lang in required_full:
                    plan.reviews.append(f"Missing required full {LANG_DISPLAY.get(lang, lang)} subtitle")
                elif lang in preferred_full:
                    plan.incomplete.append(f"Missing full {LANG_DISPLAY.get(lang, lang)} subtitle")
            else:
                role = f"sub_full:{lang}"
                ranked_full = full_candidates if review_ranked_choices else _apply_saved_subtitle_preference(full_candidates, profile, role, plan)
                chosen_full = _rank_tracks(ranked_full, profile, plan, role,
                                           f"full {LANG_DISPLAY.get(lang, lang)} subtitles",
                                           lambda t: subtitle_score(t, lang, profile, False),
                                           review_ranked_choices)
                if chosen_full:
                    plan.roles[role] = chosen_full

        if lang in forced_order and forced_candidates:
            role = f"sub_forced:{lang}"
            ranked_forced = forced_candidates if review_ranked_choices else _apply_saved_subtitle_preference(forced_candidates, profile, role, plan)
            chosen_forced = _rank_tracks(ranked_forced, profile, plan, role,
                                         f"forced/signs {LANG_DISPLAY.get(lang, lang)} subtitles",
                                         lambda t: subtitle_score(t, lang, profile, True),
                                         review_ranked_choices)
            if chosen_forced:
                plan.roles[role] = chosen_forced

    _account_tracks(plan, profile)


def role_order(plan: EpisodePlan, profile: dict) -> List[str]:
    order: List[str] = []

    def append_with_alts(base: str) -> None:
        if base in plan.roles:
            order.append(base)
        alts = [key for key in plan.roles if key.startswith(base + "#alt")]
        alts.sort(key=lambda key: int(re.search(r"#alt(\d+)$", key).group(1)) if re.search(r"#alt(\d+)$", key) else 999)
        order.extend(alts)

    append_with_alts("video")
    for lang in profile["audio"].get("order", []):
        append_with_alts(f"audio:{canonical_language_value(str(lang))}")
    for lang in profile["subtitles"].get("full_order", []):
        append_with_alts(f"sub_full:{canonical_language_value(str(lang))}")
    for lang in profile["subtitles"].get("forced_order", []):
        append_with_alts(f"sub_forced:{canonical_language_value(str(lang))}")
    return order



def target_metadata(role: str, profile: dict) -> Tuple[str, str, bool, bool]:
    alt_match = re.search(r"#alt(\d+)$", role)
    alt_number = int(alt_match.group(1)) if alt_match else 0
    base_role = re.sub(r"#alt\d+$", "", role)
    original = profile["original_language"]
    if base_role == "video":
        name = LANG_DISPLAY[original]
        return LANG_MKV[original], name, not alt_number, False
    kind, lang = base_role.split(":", 1)
    base_name = LANG_DISPLAY[lang]
    if kind == "audio":
        name = base_name if not alt_number else f"{base_name} [Alternate {alt_number}]"
        return LANG_MKV[lang], name, (lang == original and not alt_number), False
    if kind == "sub_full":
        name = base_name if not alt_number else f"{base_name} [Alternate {alt_number}]"
        return LANG_MKV[lang], name, False, False
    if kind == "sub_forced":
        name = f"{base_name} [Forced]" if not alt_number else f"{base_name} [Forced Alternate {alt_number}]"
        return LANG_MKV[lang], name, False, True
    raise ValueError(f"Unknown role: {role}")



def target_structure_problems(plan: EpisodePlan, profile: dict, require_filename: bool = True) -> List[str]:
    problems: List[str] = []
    if plan.output is None:
        problems.append("Could not determine expected output identity/path")
        return problems
    if require_filename and plan.source.name != plan.output.name:
        problems.append(f"Filename should be {plan.output.name}")
    if plan.metadata_issues:
        problems.extend(f"Metadata issue: {msg}" for msg in plan.metadata_issues)
    if plan.reviews:
        problems.extend(f"Identity/track review: {msg}" for msg in plan.reviews)

    tracks = tracks_from_json(plan.source_json or {})
    expected_roles = role_order(plan, profile)
    if len(tracks) != len(expected_roles):
        problems.append(f"Expected exactly {len(expected_roles)} target tracks; found {len(tracks)}")
        return problems
    for idx, role in enumerate(expected_roles):
        track = tracks[idx]
        lang_mkv, name, default, forced = target_metadata(role, profile)
        expected_type = "video" if role == "video" else "audio" if role.startswith("audio:") else "subtitles"
        if track.type != expected_type:
            problems.append(f"Track {idx}: expected {expected_type}, found {track.type}")
        if track_language(track) != canonical_language_value(lang_mkv):
            problems.append(f"Track {idx}: expected language {canonical_language_value(lang_mkv)}, found {track_language(track) or 'unknown'}")
        if unicodedata.normalize("NFC", track.name) != unicodedata.normalize("NFC", name):
            problems.append(f"Track {idx}: expected name {name!r}, found {track.name!r}")
        if track.default != default:
            problems.append(f"Track {idx}: default flag should be {default}, found {track.default}")
        if track.forced != forced:
            problems.append(f"Track {idx}: forced flag should be {forced}, found {track.forced}")

    title = (plan.source_json or {}).get("container", {}).get("properties", {}).get("title")
    if title:
        problems.append(f"Internal container title should be empty; found {title!r}")
    return problems


def source_matches_target_structure(plan: EpisodePlan, profile: dict) -> bool:
    """Conservative DONE detection for files already in our target naming/track format."""
    return not target_structure_problems(plan, profile, require_filename=True)


# ---------- planning / command / validation ----------

def source_is_hs(source: Path, profile: dict) -> bool:
    regex = str(profile.get("source_markers", {}).get("hs_regex") or "").strip()
    return bool(regex and re.search(regex, source.stem))


def output_folder_name(profile: dict) -> str:
    return str(profile["output"].get("folder_name") or f"{profile['show_name']} - FIXED")


def network_mount_for_path(path: Path) -> Optional[Tuple[str, str]]:
    """Return (mountpoint, fs_type) when path is on a network filesystem.

    On macOS mounted SMB shares are normally smbfs. A few other common network
    filesystem types are included so the safety rule is not SMB-specific.
    """
    if sys.platform != "darwin":
        return None
    try:
        proc = subprocess.run(["mount"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return None
    resolved = str(path.resolve())
    best: Optional[Tuple[str, str]] = None
    for line in proc.stdout.splitlines():
        m = re.search(r" on (.+?) \(([^, )]+)", line)
        if not m:
            continue
        mountpoint, fs_type = m.group(1), m.group(2).lower()
        if fs_type not in {"smbfs", "nfs", "webdav", "afpfs"}:
            continue
        if resolved == mountpoint or resolved.startswith(mountpoint.rstrip("/") + "/"):
            if best is None or len(mountpoint) > len(best[0]):
                best = (mountpoint, fs_type)
    return best


def resolve_output_root(input_root: Path, profile: dict) -> Path:
    """Return the single local Kurina workspace for this series.

    Kurina makes output location source-independent: Downloads,
    Vuze, external disks and mounted NAS folders all converge on the same
    local Kurina Output workspace. Network sources remain read-only.
    """
    base = kurina_output_base().expanduser()
    return base / safe_series_folder_name(display_series_name(profile))



def _macos_read_xattr(path: Path, attr: str) -> bytes:
    """Read an extended attribute through macOS' native xattr tool.

    Some Python distributions on macOS do not expose os.getxattr/os.setxattr,
    so Kurina deliberately avoids depending on those optional APIs.
    """
    xattr = shutil.which("xattr") or "/usr/bin/xattr"
    proc = subprocess.run(
        [xattr, "-px", attr, str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return b""
    hex_text = "".join(proc.stdout.split())
    try:
        return bytes.fromhex(hex_text)
    except ValueError:
        return b""


def _macos_write_xattr(path: Path, attr: str, data: bytes) -> None:
    xattr = shutil.which("xattr") or "/usr/bin/xattr"
    proc = subprocess.run(
        [xattr, "-wx", attr, data.hex(), str(path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    if proc.returncode != 0:
        raise OSError((proc.stderr or "xattr write failed").strip())


def _macos_remove_xattr(path: Path, attr: str) -> None:
    xattr = shutil.which("xattr") or "/usr/bin/xattr"
    subprocess.run(
        [xattr, "-d", attr, str(path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
    )


def set_incomplete_finder_tag(path: Path, incomplete: bool, log=None) -> bool:
    """Best-effort Finder tag. The manifest remains authoritative.

    Existing unrelated Finder tags are preserved. This intentionally operates on
    output files only. Finder tagging is cosmetic and can never make a successful
    remux fail. Network sources are never tagged by this function.
    """
    if sys.platform != "darwin":
        return False
    attr = "com.apple.metadata:_kMDItemUserTags"
    try:
        raw = _macos_read_xattr(path, attr)
        try:
            tags = plistlib.loads(raw) if raw else []
            if not isinstance(tags, list):
                tags = []
        except (ValueError, plistlib.InvalidFileException):
            tags = []

        # Remove Kurina's tag and the legacy Media Automator equivalent while
        # preserving all unrelated user/Finder tags exactly as they were.
        tags = [str(tag) for tag in tags if str(tag).split("\n", 1)[0] not in {INCOMPLETE_FINDER_TAG, LEGACY_INCOMPLETE_FINDER_TAG}]
        if incomplete:
            # Finder colour index 1 is grey.
            tags.append(f"{INCOMPLETE_FINDER_TAG}\n{INCOMPLETE_FINDER_COLOR}")

        if tags:
            _macos_write_xattr(path, attr, plistlib.dumps(tags, fmt=plistlib.FMT_BINARY))
        else:
            _macos_remove_xattr(path, attr)

        if log:
            if incomplete:
                log("  ◐ Finder tag applied: Kurina — Incomplete (grey)")
            else:
                log("  ✓ Kurina incomplete Finder tag cleared (if previously present)")
        return True
    except Exception as exc:
        # Finder tagging is a convenience only. A missing xattr tool, unsupported
        # filesystem, permissions issue, or platform quirk must never turn an
        # otherwise valid remux into a processing failure.
        if log:
            log(f"  ⚠ Could not update Finder tag (manifest still records status): {type(exc).__name__}: {exc}")
        return False


def episode_key(plan: EpisodePlan) -> str:
    if plan.identity.season is None or plan.identity.episode is None:
        return "UNKNOWN"
    return f"S{plan.identity.season:02d}E{plan.identity.episode:02d}"


def canonical_manifest_record(manifest: dict, plan: EpisodePlan) -> Optional[dict]:
    node = manifest.get("episodes", {}).get(episode_key(plan), {}) if isinstance(manifest, dict) else {}
    record = node.get("canonical") if isinstance(node, dict) else None
    return record if isinstance(record, dict) else None


def managed_output_identity_conflict(plan: EpisodePlan, manifest: dict) -> str:
    """Return a blocker when an existing canonical path belongs to another episode.

    SxxEyy is a representation, not stable identity.  For anime releases Kurina
    often has absolute identity as an independent bridge; if the same output path
    is already recorded for a different absolute episode, replacement is unsafe.
    """
    if not plan.output or not plan.output.exists():
        return ""
    record = canonical_manifest_record(manifest, plan)
    if not record:
        return ""

    old_abs = record.get("absolute")
    new_abs = plan.identity.absolute
    try:
        old_abs_i = int(old_abs) if old_abs is not None else None
    except (TypeError, ValueError):
        old_abs_i = None
    try:
        new_abs_i = int(new_abs) if new_abs is not None else None
    except (TypeError, ValueError):
        new_abs_i = None
    if old_abs_i is not None and new_abs_i is not None and old_abs_i != new_abs_i:
        return (
            f"Managed-output identity collision: {plan.output.name} is already recorded as "
            f"absolute episode {old_abs_i}, but this source maps to absolute episode {new_abs_i}. "
            "Kurina will not replace a different episode."
        )

    for field, current in (("season", plan.identity.season), ("episode", plan.identity.episode)):
        previous = record.get(field)
        if previous is None or current is None:
            continue
        try:
            if int(previous) != int(current):
                return (
                    f"Managed-output identity collision: existing manifest {field}={previous} "
                    f"does not match planned {field}={current}. Kurina will not replace it."
                )
        except (TypeError, ValueError):
            continue
    return ""


def source_signature(path: Path, source_json: Optional[dict] = None) -> dict:
    st = path.stat()
    segment_uid = ""
    if source_json:
        segment_uid = str(source_json.get("container", {}).get("properties", {}).get("segment_uid") or "")
    return {
        "path": str(path.resolve()),
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "segment_uid": segment_uid,
    }


def signatures_match(record: dict, plan: EpisodePlan) -> bool:
    try:
        sig = source_signature(plan.source, plan.source_json)
    except OSError:
        return False
    recorded_uid = str(record.get("source_segment_uid") or "")
    if recorded_uid and sig["segment_uid"]:
        # Matroska Segment UID is stable if the exact source MKV is merely moved.
        return recorded_uid == sig["segment_uid"]
    return (
        int(record.get("source_size", -1)) == sig["size"]
        and int(record.get("source_mtime_ns", -1)) == sig["mtime_ns"]
        and str(record.get("source_path") or "") == sig["path"]
    )


def manifest_path(output_root: Path) -> Path:
    return output_root / MANIFEST_FILENAME


def processing_state_dir() -> Path:
    return app_support_root() / "Processing State"


def persistent_manifest_path(profile: dict) -> Path:
    name = safe_series_folder_name(str(profile.get("profile_name") or profile.get("show_name") or "Series"))
    return processing_state_dir() / f"{name}.json"


def _persistent_manifest_path_from_manifest(manifest: dict) -> Path:
    name = safe_series_folder_name(str(manifest.get("profile_name") or manifest.get("show_name") or "Series"))
    return processing_state_dir() / f"{name}.json"


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def lightweight_file_fingerprint(path: Path, chunk_size: int = 131072) -> str:
    """Cheap persistent identity for a completed output file.

    Hashes small windows at the start, middle and end plus the file size. This
    is intentionally much cheaper than hashing an entire episode while still
    making future orphan recovery independent of the original source file.
    """
    try:
        size = int(path.stat().st_size)
        if size <= 0:
            return ""
        offsets = [0, max(0, size // 2 - chunk_size // 2), max(0, size - chunk_size)]
        digest = hashlib.sha256()
        digest.update(b"KURINA-FILE-FP1\0")
        digest.update(str(size).encode("ascii"))
        with path.open("rb") as fh:
            for offset in offsets:
                fh.seek(offset)
                digest.update(offset.to_bytes(8, "big", signed=False))
                digest.update(fh.read(chunk_size))
        return digest.hexdigest()
    except OSError:
        return ""


def blank_manifest(profile: dict) -> dict:
    return {
        "schema": MANIFEST_SCHEMA,
        "profile_name": profile.get("profile_name"),
        "show_name": profile.get("show_name"),
        "episodes": {},
    }


def load_manifest(output_root: Path, profile: dict) -> dict:
    # The central-workspace manifest remains authoritative when present. A
    # persistent Application Support mirror is the fallback so processing
    # provenance survives deletion/movement of Kurina Output.
    candidates = [manifest_path(output_root), persistent_manifest_path(profile)]
    for path in candidates:
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        schema = int(data.get("schema", 0) or 0)
        if schema not in {1, MANIFEST_SCHEMA}:
            continue
        if schema == 1:
            data["schema"] = MANIFEST_SCHEMA
        data.setdefault("episodes", {})
        return data
    return blank_manifest(profile)


def save_manifest(output_root: Path, manifest: dict) -> None:
    output_root.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(manifest_path(output_root), manifest)
    # Mirror every validated processing record outside the disposable output
    # workspace. Recovery can therefore identify an episode even after the user
    # moves the media to a NAS and deletes the original source/output folder.
    _atomic_write_json(_persistent_manifest_path_from_manifest(manifest), manifest)


def manifest_entries_for_episode(manifest: dict, key: str) -> List[dict]:
    node = manifest.get("episodes", {}).get(key, {})
    entries: List[dict] = []
    canonical = node.get("canonical")
    if isinstance(canonical, dict):
        entries.append(canonical)
    for item in node.get("history", []) if isinstance(node.get("history", []), list) else []:
        if isinstance(item, dict) and item.get("retained", False):
            entries.append(item)
    return entries


def make_processing_record(plan: EpisodePlan, output_path: Path, action: str, retained: bool = True) -> dict:
    sig = source_signature(plan.source, plan.source_json)
    try:
        output_size = int(output_path.stat().st_size)
    except OSError:
        output_size = -1
    selected_audio_sources = {}
    for role, track in plan.roles.items():
        if not role.startswith("audio:") or "#alt" in role:
            continue
        selected_audio_sources[role] = {
            "family": audio_source_family_display(track) if audio_source_family_key(track) else "",
            "variant": audio_source_variant_display(track),
            "source_track_name": track.name,
        }
    return {
        "processed_at": datetime.now().isoformat(timespec="seconds"),
        "app_version": APP_VERSION,
        "action": action,
        "retained": retained,
        "absolute": plan.identity.absolute,
        "season": plan.identity.season,
        "episode": plan.identity.episode,
        "title": plan.identity.title,
        "source_path": sig["path"],
        "source_size": sig["size"],
        "source_mtime_ns": sig["mtime_ns"],
        "source_segment_uid": sig["segment_uid"],
        "output_path": str(output_path.resolve()),
        "output_size": output_size,
        "output_fingerprint": lightweight_file_fingerprint(output_path),
        "validation": "passed",
        "quality_status": plan.quality_status.lower(),
        "missing_preferred": list(plan.incomplete),
        "selected_audio_sources": selected_audio_sources,
    }


def record_processing(manifest: dict, plan: EpisodePlan, output_path: Path, action: str) -> None:
    key = episode_key(plan)
    node = manifest.setdefault("episodes", {}).setdefault(key, {"canonical": None, "history": []})
    node.setdefault("history", [])
    new_record = make_processing_record(plan, output_path, action, retained=True)
    plan.processed_output = output_path
    new_record["observation_id"] = plan.observation_id
    if plan.coordinate:
        new_record["numbering"] = vars(plan.coordinate)
    new_record["track_dispositions"] = plan.track_dispositions
    new_record["authorisations"] = [vars(d) for d in plan.decisions]
    new_record["track_decisions"] = dict(plan.exclusion_reasons)
    new_record["retained_tracks"] = {role: t.id for role, t in plan.roles.items()}
    if action in {"created", "replaced"}:
        old = node.get("canonical")
        if isinstance(old, dict):
            old_event = dict(old)
            old_event["retained"] = False
            old_event["event"] = "replaced"
            old_event["replaced_at"] = datetime.now().isoformat(timespec="seconds")
            node["history"].append(old_event)
        node["canonical"] = new_record
    else:
        node["history"].append(new_record)


def version_output_path(output_root: Path, plan: EpisodePlan) -> Path:
    assert plan.output is not None
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    season_folder = plan.output.parent.name
    stem = plan.output.stem
    return output_root / VERSIONS_DIRNAME / season_folder / f"{stem} [{stamp}].mkv"


def mark_processed_outputs(mkvmerge: str, plans: List[EpisodePlan], profile: dict, manifest: dict) -> None:
    """Recognise prior exact-source outputs, but only central outputs satisfy the central-workspace model."""
    for plan in plans:
        if plan.status not in {"READY", "INCOMPLETE"} or plan.output is None:
            continue
        key = episode_key(plan)
        series_root = plan.output.parent.parent if plan.output.parent != plan.output else plan.output.parent
        for record in manifest_entries_for_episode(manifest, key):
            if not signatures_match(record, plan):
                continue
            candidate = Path(str(record.get("output_path") or ""))
            if not candidate.exists():
                continue
            try:
                ok, problems = validate_output(mkvmerge, plan, profile, candidate)
            except Exception as exc:
                ok, problems = False, [str(exc)]
            if ok:
                if path_is_inside(candidate, series_root):
                    plan.processed_output = candidate
                    when = str(record.get("processed_at") or "an earlier run")
                    plan.processed_reason = f"This exact source was processed and validated on {when}; central output still passes validation"
                    break
                plan.info.append(f"A validated legacy Kurina output exists outside the central workspace: {candidate}; this source will be centralised on the next batch")
                continue
            plan.warnings.append(
                "A prior processing record exists, but its retained output no longer passes current validation: "
                + "; ".join(problems[:3])
            )



def build_plan(
    source: Path,
    data: dict,
    profile: dict,
    titles: TitleDB,
    output_root: Path,
    *,
    review_ranked_choices: bool = False,
    episode_inference: Optional[EpisodeBatchInference] = None,
) -> EpisodePlan:
    plan = EpisodePlan(source=source, source_json=data)
    plan.hs = source_is_hs(source, profile)
    identify_episode(source, profile, titles, plan, episode_inference=episode_inference)
    _apply_embedded_series_red_flag(plan, profile, episode_inference)
    if plan.identity.season is not None and plan.identity.episode is not None:
        plan.output = render_output_path(output_root, profile, plan.identity)
    if plan.hs:
        plan.info.append("Source filename is marked HS (hors-série)")
    classify_tracks(data, profile, plan, review_ranked_choices=review_ranked_choices)
    if source_matches_target_structure(plan, profile):
        if plan.output is not None:
            try:
                already_central = source.resolve() == plan.output.resolve()
            except OSError:
                already_central = source == plan.output
            if already_central:
                plan.done_reason = "Already matches the target filename and track structure in Kurina Output"
            else:
                plan.copy_only = True
                plan.info.append("Source already meets Kurina's full standard; central copy can be made without remuxing")
        else:
            plan.done_reason = "Already matches the target filename and track structure"
    return plan



def mark_duplicate_outputs(plans: List[EpisodePlan]) -> None:
    """Resolve duplicate episode identities without letting an old library copy
    suppress a richer/raw source.

    A Plex-style SxxEyy filename is strong evidence that the file is an existing
    library copy even if its human-readable title differs from current metadata.
    We therefore mark that copy DONE (do not touch it), but leave raw sources in
    their own READY/INCOMPLETE/REVIEW state so they can still be rebuilt under the
    current profile rules.
    """
    by_output: Dict[str, List[EpisodePlan]] = {}
    for plan in plans:
        if plan.output:
            key = str(plan.output).casefold()
            by_output.setdefault(key, []).append(plan)

    for grouped in by_output.values():
        if len(grouped) <= 1:
            continue

        # Existing library copies are identified by SxxEyy identity, NOT by an
        # exact title/filename match. TVDB title wording may legitimately change.
        existing_copies: List[EpisodePlan] = []
        for p in grouped:
            pair = extract_season_episode(p.source.name, p.source_season)
            expected = (p.identity.season, p.identity.episode)
            if pair is not None and pair == expected and not p.reviews:
                existing_copies.append(p)

        if len(existing_copies) == 1:
            existing = existing_copies[0]
            if not existing.done_reason:
                existing.done_reason = (
                    "Existing Plex-named library copy detected by SxxEyy identity; "
                    "left untouched while raw sources are evaluated independently"
                )
                existing.incomplete.clear()
                existing.metadata_issues.clear()

            # Important: do NOT mark the raw counterpart DONE. It may contain
            # richer/original metadata that lets the current profile make a better
            # decision than an older manually-normalised copy.
            remaining = [p for p in grouped if p is not existing and p.status != "DONE"]
            if len(remaining) <= 1:
                continue
            names = ", ".join(p.source.name for p in remaining)
            for plan in remaining:
                plan.reviews.append(f"Multiple raw source files map to the same output episode: {names}")
            continue

        if len(existing_copies) > 1:
            names = ", ".join(p.source.name for p in existing_copies)
            for plan in existing_copies:
                plan.reviews.append(f"Multiple existing SxxEyy library copies map to the same episode: {names}")
            # Raw sources are still evaluated below, independently.

        remaining = [p for p in grouped if p not in existing_copies and p.status != "DONE"]
        if len(remaining) > 1:
            names = ", ".join(p.source.name for p in remaining)
            for plan in remaining:
                plan.reviews.append(f"Multiple raw source files map to the same output episode: {names}")


def build_mkvmerge_command(mkvmerge: str, plan: EpisodePlan, profile: dict, output_path: Path) -> List[str]:
    if plan.status not in {"READY", "INCOMPLETE", "PROCESSED"}:
        raise ValueError("Only READY, INCOMPLETE or explicitly reprocessed PROCESSED plans can be processed")
    ordered_roles = role_order(plan, profile)
    video_ids = [plan.roles[r].id for r in ordered_roles if r == "video"]
    audio_ids = [plan.roles[r].id for r in ordered_roles if r.startswith("audio:")]
    sub_ids = [plan.roles[r].id for r in ordered_roles if r.startswith("sub_")]

    args = [mkvmerge, "-o", str(output_path), "--title", ""]
    args += ["--video-tracks", ",".join(map(str, video_ids))] if video_ids else ["--no-video"]
    args += ["--audio-tracks", ",".join(map(str, audio_ids))] if audio_ids else ["--no-audio"]
    args += ["--subtitle-tracks", ",".join(map(str, sub_ids))] if sub_ids else ["--no-subtitles"]

    for role in ordered_roles:
        track = plan.roles[role]
        language, name, default, forced = target_metadata(role, profile)
        args += ["--language", f"{track.id}:{language}"]
        args += ["--track-name", f"{track.id}:{name}"]
        args += ["--default-track-flag", f"{track.id}:{'yes' if default else 'no'}"]
        args += ["--forced-display-flag", f"{track.id}:{'yes' if forced else 'no'}"]

    args += ["--track-order", ",".join(f"0:{plan.roles[r].id}" for r in ordered_roles)]
    args.append(str(plan.source))
    return args


def validate_output(mkvmerge: str, plan: EpisodePlan, profile: dict, output_path: Path) -> Tuple[bool, List[str]]:
    problems: List[str] = []
    out = identify_mkv(mkvmerge, output_path)
    out_tracks = tracks_from_json(out)
    expected_roles = role_order(plan, profile)

    if len(out_tracks) != len(expected_roles):
        problems.append(f"Expected {len(expected_roles)} tracks after remux; found {len(out_tracks)}")
    else:
        for idx, role in enumerate(expected_roles):
            track = out_tracks[idx]
            lang_mkv, name, default, forced = target_metadata(role, profile)
            expected_type = "video" if role == "video" else "audio" if role.startswith("audio:") else "subtitles"
            if track.type != expected_type:
                problems.append(f"Track {idx}: expected {expected_type}, found {track.type}")
            wanted_lang = canonical_language_value(lang_mkv)
            actual_lang = track_language(track)
            if actual_lang != wanted_lang:
                problems.append(f"Track {idx}: expected language {wanted_lang}, found {actual_lang or 'unknown'}")
            if unicodedata.normalize("NFC", track.name) != unicodedata.normalize("NFC", name):
                problems.append(f"Track {idx}: expected name {name!r}, found {track.name!r}")
            if track.default != default:
                problems.append(f"Track {idx}: default flag should be {default}, found {track.default}")
            if track.forced != forced:
                problems.append(f"Track {idx}: forced flag should be {forced}, found {track.forced}")

    title = out.get("container", {}).get("properties", {}).get("title")
    if title:
        problems.append(f"Internal container title was not removed: {title!r}")

    src = plan.source_json or {}
    if len(out.get("attachments", [])) != len(src.get("attachments", [])):
        problems.append(
            f"Attachment count changed ({len(src.get('attachments', []))} → {len(out.get('attachments', []))})"
        )
    if len(out.get("chapters", [])) != len(src.get("chapters", [])):
        problems.append(
            f"Chapter structure count changed ({len(src.get('chapters', []))} → {len(out.get('chapters', []))})"
        )
    return not problems, problems



def managed_output_snapshot(output_root: Path) -> set[str]:
    """Capture existing canonical MKV paths for additive-output preservation checks."""
    if not output_root.exists():
        return set()
    paths: set[str] = set()
    try:
        for candidate in output_root.rglob("*.mkv"):
            if VERSIONS_DIRNAME in candidate.parts:
                continue
            try:
                paths.add(str(candidate.resolve()))
            except OSError:
                paths.add(str(candidate))
    except OSError:
        pass
    return paths


def missing_preserved_outputs(before: set[str], targets: Iterable[Path]) -> List[str]:
    """Return pre-existing siblings that disappeared and were not explicit targets."""
    targeted: set[str] = set()
    for path in targets:
        try:
            targeted.add(str(path.resolve()))
        except OSError:
            targeted.add(str(path))
    missing = []
    for raw in sorted(before - targeted):
        if not Path(raw).exists():
            missing.append(raw)
    return missing


def assert_plan_destination_is_managed(plan: EpisodePlan, output_root: Path, conflict_action: str = "skip") -> None:
    """Second-line safety gate before entering the validated processing core."""
    if plan.output is None:
        raise SafetyViolation("Processing plan has no destination")
    destination = version_output_path(output_root, plan) if conflict_action == "keep_both" else plan.output
    assert_managed_mutation(MutationRequest(
        kind=MutationKind.REPLACE_MANAGED_OUTPUT if destination.exists() else MutationKind.CREATE_OUTPUT,
        source=plan.source, destination=destination, managed_root=output_root,
        network_destination=bool(network_mount_for_path(output_root)),
    ))


def copy_compliant_plan(mkvmerge: str, plan: EpisodePlan, profile: dict, log, *, output_root: Path,
                        manifest: dict, conflict_action: str = "skip") -> bool:
    """Centralise an already-compliant source without remuxing its MKV streams."""
    assert plan.output is not None
    destination = plan.output
    if conflict_action == "keep_both":
        destination = version_output_path(output_root, plan)
    existed_before = destination.exists()
    if existed_before and conflict_action == "skip":
        log(f"SKIP EXISTING: {destination}")
        return False
    assert_managed_mutation(MutationRequest(
        kind=MutationKind.COPY_TO_MANAGED_OUTPUT, source=plan.source, destination=destination,
        managed_root=output_root, network_destination=bool(network_mount_for_path(output_root)),
    ))
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.stem + ".PARTIAL.mkv")
    if temp.exists():
        temp.unlink()
    log(f"COPYING (already Kurina-compliant; no remux required): {episode_label(plan)} → {destination.name}")
    try:
        shutil.copy2(plan.source, temp)
        ok, problems = validate_output(mkvmerge, plan, profile, temp)
        if not ok:
            log("FAILED VALIDATION:")
            for problem in problems:
                log(f"  - {problem}")
            return False
        if destination.exists():
            temp.replace(destination)
        else:
            temp.rename(destination)
        action = "version" if conflict_action == "keep_both" else "replaced" if existed_before else "created"
        record_processing(manifest, plan, destination, action)
        save_manifest(output_root, manifest)
        set_incomplete_finder_tag(destination, bool(plan.incomplete), log)
        log(f"SUCCESS: {destination}")
        return True
    except Exception as exc:
        if temp.exists():
            temp.unlink()
        log(f"FAILED COPY: {type(exc).__name__}: {exc}")
        return False

def process_plan(
    mkvmerge: str,
    plan: EpisodePlan,
    profile: dict,
    log,
    *,
    output_root: Optional[Path] = None,
    manifest: Optional[dict] = None,
    conflict_action: str = "skip",
) -> bool:
    """Process one plan with an explicit existing-output policy.

    conflict_action:
      skip       — never touch an existing canonical output
      replace    — build + validate first, then atomically replace canonical output
      keep_both  — write a validated alternate beneath _Versions/
    """
    assert plan.output is not None
    if conflict_action not in {"skip", "replace", "keep_both"}:
        raise ValueError(f"Unknown conflict action: {conflict_action}")

    destination = plan.output
    if conflict_action == "keep_both":
        if output_root is None:
            raise ValueError("output_root is required for keep_both")
        destination = version_output_path(output_root, plan)

    existed_before = destination.exists()
    if existed_before and conflict_action == "skip":
        log(f"SKIP EXISTING: {destination}")
        return False

    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_output = destination.with_name(destination.stem + ".PARTIAL.mkv")
    if temp_output.exists():
        temp_output.unlink()

    args = build_mkvmerge_command(mkvmerge, plan, profile, temp_output)
    ident = episode_label(plan)
    action_text = "alternate version" if conflict_action == "keep_both" else "replacement" if existed_before else "new output"
    log(f"PROCESSING ({action_text}): {ident} → {destination.name}")
    proc = subprocess.run(args)
    if proc.returncode != 0:
        if temp_output.exists():
            temp_output.unlink()
        log(f"FAILED: mkvmerge returned {proc.returncode}")
        return False

    try:
        ok, problems = validate_output(mkvmerge, plan, profile, temp_output)
    except Exception as exc:
        ok, problems = False, [f"Validation error: {exc}"]

    if not ok:
        log("FAILED VALIDATION:")
        for problem in problems:
            log(f"  - {problem}")
        # Keep .PARTIAL for inspection; it is never mistaken for a final library file.
        return False

    if destination.exists():
        # Path.replace is atomic on the same filesystem. The old canonical output
        # is not touched until the new file has already passed validation.
        temp_output.replace(destination)
    else:
        temp_output.rename(destination)

    action = "version" if conflict_action == "keep_both" else "replaced" if existed_before else "created"
    if manifest is not None and output_root is not None:
        record_processing(manifest, plan, destination, action)
        save_manifest(output_root, manifest)

    set_incomplete_finder_tag(destination, bool(plan.incomplete), log)
    log(f"SUCCESS: {destination}")
    if action == "replaced":
        log("  ✓ Previous canonical output was replaced only after the new file passed validation")
    elif action == "version":
        log("  ✓ Existing canonical output was kept; alternate stored beneath _Versions")
    return True


# ---------- TheTVDB metadata + macOS Keychain ----------

def keychain_get(account: str) -> str:
    if sys.platform != "darwin" or not shutil.which("security"):
        return ""
    proc = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def keychain_set(account: str, value: str) -> None:
    if sys.platform != "darwin" or not shutil.which("security"):
        raise RuntimeError("macOS Keychain command 'security' is unavailable")
    proc = subprocess.run(
        ["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", account, "-w", value],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Could not save credential to macOS Keychain")


def tvdb_http(path: str, token: str = "", method: str = "GET", payload: Optional[dict] = None) -> dict:
    url = TVDB_API_BASE + path
    headers = {
        "Accept": "application/json",
        "User-Agent": f"Media-Automator/{APP_VERSION}",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"TheTVDB HTTP {exc.code}: {body or exc.reason}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach TheTVDB: {exc.reason}") from None


def tvdb_login(apikey: str, pin: str = "") -> str:
    body = {"apikey": apikey}
    if pin:
        body["pin"] = pin
    response = tvdb_http("/login", method="POST", payload=body)
    token = str(response.get("data", {}).get("token") or "").strip()
    if not token:
        raise RuntimeError("TheTVDB login succeeded but returned no bearer token")
    return token


def configure_tvdb_credentials(force: bool = False) -> Tuple[str, str]:
    apikey = "" if force else keychain_get("apikey")
    pin = "" if force else keychain_get("pin")
    if not apikey:
        print("\nTheTVDB API key is not configured on this Mac.")
        print("It will be stored in macOS Keychain — not in this script or its reports.")
        apikey = getpass.getpass("Paste your NEW TheTVDB API key: ").strip()
        if not apikey:
            raise RuntimeError("No API key entered")
        keychain_set("apikey", apikey)
        print("✓ API key saved to macOS Keychain")
    return apikey, pin


def get_tvdb_token() -> str:
    apikey, pin = configure_tvdb_credentials()
    try:
        return tvdb_login(apikey, pin)
    except RuntimeError as first_error:
        # User-supported TVDB keys require a subscriber PIN. Project/API keys do not.
        if not pin and "401" in str(first_error):
            answer = input("TheTVDB rejected the key alone. Do you have a subscriber PIN? [y/N]: ").strip().lower()
            if answer == "y":
                pin = getpass.getpass("Subscriber PIN: ").strip()
                if pin:
                    keychain_set("pin", pin)
                    return tvdb_login(apikey, pin)
        raise


def extract_tvdb_episodes(response: dict) -> List[dict]:
    data = response.get("data", {})
    if isinstance(data, dict):
        episodes = data.get("episodes", [])
        if isinstance(episodes, list):
            return episodes
    return []


def fetch_tvdb_order(token: str, series_id: int, season_type: str, language: str = "eng") -> List[dict]:
    """Fetch a complete TVDB episode ordering with cautious pagination.

    We prefer the translated endpoint for English titles and fall back to the
    unqualified endpoint if TVDB has no translated route for a particular show/order.
    """
    all_items: List[dict] = []
    seen_ids = set()
    translated_ok = True
    for page in range(0, 100):
        quoted_type = urllib.parse.quote(season_type, safe="")
        if translated_ok:
            path = f"/series/{series_id}/episodes/{quoted_type}/{urllib.parse.quote(language, safe='')}?page={page}"
            try:
                response = tvdb_http(path, token=token)
            except RuntimeError as exc:
                if page == 0 and ("HTTP 404" in str(exc) or "HTTP 400" in str(exc)):
                    translated_ok = False
                    path = f"/series/{series_id}/episodes/{quoted_type}?page={page}"
                    response = tvdb_http(path, token=token)
                else:
                    raise
        else:
            path = f"/series/{series_id}/episodes/{quoted_type}?page={page}"
            response = tvdb_http(path, token=token)

        episodes = extract_tvdb_episodes(response)
        if not episodes and translated_ok and page == 0:
            # Some TVDB records have historically returned 200 from the translated
            # route without an episode array. Retry the normal endpoint rather than
            # treating the series as empty.
            translated_ok = False
            path = f"/series/{series_id}/episodes/{quoted_type}?page={page}"
            response = tvdb_http(path, token=token)
            episodes = extract_tvdb_episodes(response)
        if not episodes:
            break
        new_count = 0
        for episode in episodes:
            try:
                eid = int(episode.get("id"))
            except (TypeError, ValueError):
                eid = None
            key = ((eid, str(episode.get("seasonNumber")), str(episode.get("number")))
                   if eid is not None else json.dumps(episode, sort_keys=True, default=str))
            if key in seen_ids:
                continue
            seen_ids.add(key)
            all_items.append(episode)
            new_count += 1
        if new_count == 0:
            break
    return all_items


def _season_type_record(item: dict) -> Optional[dict]:
    """Return a normalized TVDB SeasonType record from a season/type object.

    TVDB can expose more than one *named* flexible order whose low-level
    ``type`` is simply ``alternate``.  The human-facing name (for example
    ``Story Order`` or ``Streaming Order`` / ``Alternate Order 2``) is what
    distinguishes those orders.  Kurina therefore canonicalises known named
    flexible orders into stable internal keys instead of collapsing them into
    one ``alternate`` bucket.
    """
    if not isinstance(item, dict):
        return None
    type_obj = item.get("type") if isinstance(item.get("type"), dict) else item
    if not isinstance(type_obj, dict):
        return None
    source_key = str(type_obj.get("type") or "").strip()
    if not source_key:
        return None
    name = str(type_obj.get("name") or "").strip()
    alternate_name = str(type_obj.get("alternateName") or "").strip()
    key = source_key
    hint = f"{name} {alternate_name}".casefold()
    if source_key == "alternate":
        if "alternate order 2" in hint or "streaming order" in hint:
            key = "alttwo"
        elif "story order" in hint:
            key = "alternate"
    return {
        "id": type_obj.get("id"),
        "name": name,
        "type": key,
        "sourceType": source_key,
        "alternateName": alternate_name,
    }


def _series_seasons_by_type(series: dict) -> Tuple[Dict[str, List[dict]], List[dict]]:
    """Discover named TVDB season types from the series' season records.

    TheTVDB documents named/flexible orders on the season records themselves.
    This is more reliable than assuming every human-facing order can be fetched
    directly through /series/{id}/episodes/{season-type}.
    """
    grouped: Dict[str, List[dict]] = {}
    type_records: Dict[str, dict] = {}
    seasons = series.get("seasons", []) if isinstance(series, dict) else []
    if not isinstance(seasons, list):
        return grouped, []
    for season in seasons:
        if not isinstance(season, dict):
            continue
        record = _season_type_record(season)
        if not record:
            continue
        key = record["type"]
        type_records.setdefault(key, record)
        grouped.setdefault(key, []).append(season)
    for rows in grouped.values():
        rows.sort(key=lambda x: int(x.get("number") or 0))
    return grouped, list(type_records.values())


def fetch_tvdb_order_from_seasons(token: str, seasons: List[dict], language: str = "eng") -> List[dict]:
    """Build an episode order by reading each concrete TVDB season.

    This is the fallback for named flexible orders (for example a site's
    "Streaming Order") when the generic series-episodes endpoint does not expose
    that season-type key directly. Stable TVDB episode IDs are preserved.
    """
    result: List[dict] = []
    seen = set()
    for season in seasons:
        try:
            season_id = int(season.get("id"))
            season_number = int(season.get("number") or 0)
        except (TypeError, ValueError):
            continue
        if season_id <= 0 or season_number < 0:
            continue
        response = tvdb_http(f"/seasons/{season_id}/extended", token=token)
        data = response.get("data", {}) if isinstance(response, dict) else {}
        season_name = str(season.get("name") or data.get("name") or "").strip() if isinstance(data, dict) else str(season.get("name") or "").strip()
        try:
            translated = tvdb_http(f"/seasons/{season_id}/translations/{urllib.parse.quote(language, safe='')}", token=token)
            translated_data = translated.get("data", {}) if isinstance(translated, dict) else {}
            if isinstance(translated_data, dict):
                translated_name = str(translated_data.get("name") or translated_data.get("nameTranslated") or "").strip()
                if translated_name:
                    season_name = translated_name
        except Exception:
            pass
        episodes = data.get("episodes", []) if isinstance(data, dict) else []
        if not isinstance(episodes, list):
            continue
        for position, raw in enumerate(episodes, start=1):
            if not isinstance(raw, dict):
                continue
            row = dict(raw)
            try:
                eid = int(_episode_field(row, "id"))
            except (TypeError, ValueError):
                continue
            if eid in seen:
                continue
            seen.add(eid)
            # EpisodeBaseRecord season/number fields describe the series' default
            # order. For a named flexible season, the season membership + position
            # is the alternate SxxEyy representation. Stable TVDB episode ID remains
            # the identity used to bridge orders.
            row["_kurina_default_seasonNumber"] = _episode_field(row, "seasonNumber", "season", default=None)
            row["_kurina_default_number"] = _episode_field(row, "number", "episodeNumber", default=None)
            row["seasonNumber"] = season_number
            row["number"] = position
            if season_name:
                row["_kurina_season_name"] = season_name
            result.append(row)
    result.sort(key=lambda x: (
        int(_episode_field(x, "seasonNumber", "season", default=0) or 0),
        int(_episode_field(x, "number", "episodeNumber", default=0) or 0),
    ))
    return result


def _merge_season_type_records(*groups: List[dict]) -> List[dict]:
    merged: Dict[str, dict] = {}
    for group in groups:
        for item in group or []:
            record = _season_type_record(item)
            if not record:
                continue
            existing = merged.get(record["type"], {})
            # Prefer the richest named record.
            merged[record["type"]] = {
                "id": record.get("id") or existing.get("id"),
                "name": record.get("name") or existing.get("name") or "",
                "type": record["type"],
                "alternateName": record.get("alternateName") or existing.get("alternateName") or "",
            }
    return list(merged.values())


def metadata_cache_path(script_dir: Path, profile: dict) -> Optional[Path]:
    raw = str(profile.get("metadata", {}).get("cache_file") or "").strip()
    if not raw:
        return None
    # v0.4.2.2 centralises ALL TheTVDB caches in Application Support, including
    # built-in profiles. The basename remains stable across upgrades. Generated
    # profiles from older Media Automator builds may contain an absolute legacy
    # path; those are transparently redirected here after non-destructive migration.
    basename = Path(raw).expanduser().name
    if not basename:
        return None
    return (generated_metadata_dir() / basename).resolve()


def display_path_from_script(script_dir: Path, path: Path) -> str:
    try:
        return str(path.relative_to(script_dir))
    except ValueError:
        return str(path)


def _episode_translation_title(payload: Any, language: str = "eng") -> str:
    return _language_specific_translation_title(payload, language)


def fetch_tvdb_episode_presentation_title(token: str, episode_id: int, language: str = "eng") -> str:
    """Fetch an explicit English episode translation while retaining stable TVDB identity."""
    languages = (language, "en") if language != "en" else (language,)
    for lang in languages:
        try:
            response = tvdb_http(f"/episodes/{int(episode_id)}/translations/{urllib.parse.quote(lang, safe='')}", token=token)
        except Exception:
            continue
        title = _episode_translation_title(response, lang)
        if title:
            return title
    return ""


def enforce_latin_episode_presentation_titles(token: str, orders: Dict[str, List[dict]], language: str = "eng",
                                               *, warnings: Optional[List[str]] = None) -> None:
    """Resolve original-script TVDB episode names to English/Latin presentation titles."""
    rows_by_id: Dict[int, List[dict]] = {}
    official_rows = orders.get("official", []) if isinstance(orders.get("official", []), list) else []
    official_ids = {id(row) for row in official_rows if isinstance(row, dict)}
    for rows in orders.values():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                eid = int(_episode_field(row, "id"))
            except (TypeError, ValueError):
                continue
            if warnings is not None:
                row.setdefault("_kurina_provider_name", row.get("name"))
            rows_by_id.setdefault(eid, []).append(row)

    unresolved: List[Tuple[int, str]] = []
    for eid, rows in rows_by_id.items():
        ordered_rows = sorted(rows, key=lambda row: 0 if id(row) in official_ids else 1)
        title = ""
        for row in ordered_rows:
            current = str(_episode_field(row, "name", default="") or "").strip()
            if _is_latin_presentation_text(current):
                title = current
                break
            # Only explicitly English translations may satisfy the preferred
            # presentation policy. If English is absent, a Japanese-tagged Latin
            # value is acceptable as romaji. Other Latin localisations are not.
            for field in ("translations", "nameTranslations"):
                for candidate in _translation_named_values_strict(row.get(field), language):
                    if _is_latin_presentation_text(candidate):
                        title = candidate
                        break
                if not title:
                    for candidate in _translation_named_values_strict(row.get(field), "jpn"):
                        if _is_latin_presentation_text(candidate):
                            title = candidate
                            break
                if title:
                    break
            if title:
                break
        if not title:
            title = fetch_tvdb_episode_presentation_title(token, eid, language)
        if not title:
            original = str(_episode_field(ordered_rows[0], "name", default="") or "").strip() if ordered_rows else ""
            unresolved.append((eid, original))
            if warnings is not None:
                warnings.append(f"TVDB {eid}: presentation title unavailable")
                for row in rows:
                    row["name"] = ""
            continue
        for row in rows:
            row["name"] = title

    if unresolved and warnings is None:
        examples = ", ".join(f"TVDB {eid}: {title or '(untitled)'}" for eid, title in unresolved[:5])
        more = f" (+{len(unresolved)-5} more)" if len(unresolved) > 5 else ""
        raise RuntimeError(
            "TheTVDB did not provide an English or Latin-script/romaji presentation title for "
            f"{len(unresolved)} episode(s): {examples}{more}. Kurina stopped rather than write non-Latin filenames."
        )


def _order_rows_need_latin_refresh(rows: Any) -> bool:
    if not isinstance(rows, list):
        return False
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = str(_episode_field(row, "name", default="") or "").strip()
        if not title or not _is_latin_presentation_text(title):
            return True
    return False


def update_profile_metadata(script_dir: Path, profile: dict, token: str) -> Path:
    cfg = profile.get("metadata", {})
    if str(cfg.get("provider") or "").lower() != "thetvdb":
        raise RuntimeError(f"{profile['profile_name']} has no TheTVDB metadata configuration")
    series_id = int(cfg["series_id"])
    language = str(cfg.get("language") or "eng")

    print(f"\n{profile['profile_name']} — TVDB {series_id}")
    try:
        series_response = tvdb_http(f"/series/{series_id}/extended", token=token)
    except Exception:
        series_response = tvdb_http(f"/series/{series_id}", token=token)
    series = series_response.get("data", {}) if isinstance(series_response.get("data"), dict) else {}
    if bool(profile.get("metadata", {}).get("generated")):
        presentation_ok, _ = _ensure_generated_series_presentation(
            profile, token=token, fallback_hint=str(profile.get("metadata", {}).get("discovery_alias") or "")
        )
        if not presentation_ok:
            raise RuntimeError(
                "Kurina could not resolve a trusted library-facing series title without changing provider identity."
            )
    season_types_meta = series.get("seasonTypes", []) if isinstance(series, dict) else []
    if not isinstance(season_types_meta, list):
        season_types_meta = []
    seasons_by_type, season_record_types = _series_seasons_by_type(series)
    season_types_meta = _merge_season_type_records(season_types_meta, season_record_types)
    discovered_types = [str(item.get("type") or "").strip() for item in season_types_meta if isinstance(item, dict)]

    configured = [str(x) for x in (cfg.get("season_types") or [])]
    candidates: List[str] = []
    for key in [*configured, *discovered_types, "official", "dvd", "absolute", "alternate", "alttwo", "regional", "altdvd"]:
        if key and key not in candidates:
            candidates.append(key)

    orders: Dict[str, List[dict]] = {}
    for season_type in candidates:
        print(f"  Fetching {episode_order_label(profile, season_type, {'season_types': season_types_meta})}...", end="", flush=True)
        rows: List[dict] = []
        direct_error: Optional[Exception] = None
        try:
            rows = fetch_tvdb_order(token, series_id, season_type, language)
        except Exception as exc:
            direct_error = exc
        used_named_fallback = False
        if not rows and seasons_by_type.get(season_type):
            try:
                rows = fetch_tvdb_order_from_seasons(token, seasons_by_type[season_type], language)
                used_named_fallback = bool(rows)
            except Exception as exc:
                direct_error = direct_error or exc
                rows = []
        if rows:
            orders[season_type] = rows
            suffix = " (named-order fallback)" if used_named_fallback else ""
            print(f" {len(rows)} episodes{suffix}")
        elif season_type == "official" and resolved_episode_order(profile) == "official":
            print(" FAILED")
            if direct_error:
                raise direct_error
            raise RuntimeError("TheTVDB returned no normal/default episode data")
        elif direct_error:
            print(f" unavailable ({direct_error})")
        else:
            print(" unavailable")

    if not orders or ("official" not in orders and resolved_episode_order(profile) not in orders):
        raise RuntimeError("TheTVDB returned neither selected nor official episode data")

    # Presentation boundary: English first; Latin/romaji is acceptable.
    title_warnings: List[str] = []
    enforce_latin_episode_presentation_titles(token, orders, language, warnings=title_warnings)
    if title_warnings:
        print(f"WARNING: {len(title_warnings)} provider episode title(s) unavailable. "
              "Only affected selected episodes need naming review.")

    # Alternate/flexible season endpoints may return original-language titles.
    # Use the translated normal order as the canonical English title source while
    # preserving each alternate order's SxxEyy mapping and stable episode ID.
    title_source = {}
    for row in orders.get("official", []):
        try:
            title_source[int(_episode_field(row, "id"))] = row
        except (TypeError, ValueError):
            pass
    if title_source:
        for order_key, rows in orders.items():
            if order_key == "official":
                continue
            for row in rows:
                try:
                    canonical = title_source.get(int(_episode_field(row, "id")))
                except (TypeError, ValueError):
                    canonical = None
                if not canonical:
                    continue
                canonical_name = str(_episode_field(canonical, "name", default="") or "").strip()
                if canonical_name:
                    row["name"] = canonical_name
                canonical_aired = _episode_field(canonical, "aired", "firstAired", "airDate", "date", default=None)
                if canonical_aired and not _episode_field(row, "aired", "firstAired", "airDate", "date", default=None):
                    row["aired"] = canonical_aired

    season_names: Dict[str, Dict[str, str]] = {}
    for order_key, rows in orders.items():
        by_number: Dict[str, str] = {}
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                season_no = int(_episode_field(row, "seasonNumber", "season", default=-1) or -1)
            except (TypeError, ValueError):
                continue
            if season_no < 0:
                continue
            raw_name = _episode_field(row, "seasonName", "season_name", "_kurina_season_name", default="")
            meaningful = _meaningful_season_name(raw_name, season_no)
            if meaningful:
                by_number.setdefault(str(season_no), meaningful)
        if by_number:
            season_names[order_key] = by_number

    cache_path = metadata_cache_path(script_dir, profile)
    if cache_path is None:
        raise RuntimeError("Profile has no metadata cache_file")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    genre_names = _genre_names(series.get("genres", []) if isinstance(series, dict) else [])
    # A positive Anime genre is strong policy evidence. If TheTVDB omits genres
    # in a response, preserve Kurina's existing policy instead of silently
    # converting a previously known anime title to General.
    if genre_names:
        detected_policy = "anime" if any(normalise_text(x) == "anime" for x in genre_names) else "general"
    else:
        detected_policy = media_policy_name(profile)
    payload = {
        "schema_version": 5,
        "provider": "TheTVDB",
        "attribution": "Metadata provided by TheTVDB",
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "series_id": series_id,
        "profile_name": profile["profile_name"],
        "series": {
            "id": series.get("id", series_id),
            "name": series.get("name", profile["profile_name"]),
            "year": series.get("year"),
            "firstAired": series.get("firstAired"),
            "originalLanguage": series.get("originalLanguage"),
            "genres": genre_names,
            "mediaPolicy": detected_policy,
            "defaultSeasonType": series.get("defaultSeasonType"),
        },
        "season_types": season_types_meta,
        "season_names": season_names,
        "presentation_warnings": title_warnings,
        "orders": orders,
    }
    cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if bool(profile.get("metadata", {}).get("generated")):
        try:
            _persist_profile_updates(profile, {"media_kind": "series", "media_policy": detected_policy})
        except Exception:
            pass

    # Persist a stable episode-order map keyed by TVDB episode id.
    try:
        from kurina.storage.database import default_database
        db = default_database()
        default_order = str(cfg.get("default_episode_order") or "auto")
        db.register_series(series_id, display_series_name(profile), default_order, episode_order_label(profile, default_order, payload))
        absolute_by_id = {}
        for item in orders.get("absolute", []):
            try:
                absolute_by_id[int(_episode_field(item, "id"))] = int(_episode_field(item, "number", "episodeNumber", default=0) or 0)
            except (TypeError, ValueError):
                pass
        for order_key, items in orders.items():
            mapped = []
            for item in items:
                try:
                    eid = int(_episode_field(item, "id"))
                    season = int(_episode_field(item, "seasonNumber", "season", default=0) or 0)
                    episode = int(_episode_field(item, "number", "episodeNumber", default=0) or 0)
                except (TypeError, ValueError):
                    continue
                if season < 0 or episode <= 0:
                    continue
                mapped.append({
                    "tvdb_episode_id": eid, "season": season, "episode": episode,
                    "absolute": absolute_by_id.get(eid),
                    "title": str(_episode_field(item, "name", default="") or "").strip(),
                })
            db.store_order_map(series_id, order_key, mapped)
    except Exception:
        pass

    print(f"  ✓ Cached → {display_path_from_script(script_dir, cache_path)}")
    return cache_path


def _series_id_from_profile(profile: dict) -> Optional[int]:
    try:
        return int(profile.get("metadata", {}).get("series_id"))
    except (TypeError, ValueError):
        return None


ORDER_DEFAULT_LABELS = {
    "auto": "Auto (TheTVDB default)",
    "official": "Aired Order",
    "dvd": "DVD Order",
    "absolute": "Absolute Order",
    "alternate": "Alternate Order",
    "alttwo": "Alternate Order 2",
    "regional": "Regional Order",
    "altdvd": "Alternate DVD Order",
}


def selected_episode_order(profile: dict) -> str:
    """Return the persistent per-series episode-order *policy*.

    ``auto`` means Kurina uses TheTVDB's normal/default representation for the
    series. An explicit alternate order is a user preference, never a
    prerequisite for identifying the episode itself.
    """
    cfg = profile.get("metadata", {})
    fallback = str(cfg.get("default_episode_order") or "auto")
    sid = _series_id_from_profile(profile)
    if sid is None:
        return fallback
    try:
        from kurina.storage.database import default_database
        labels = cfg.get("order_labels", {}) if isinstance(cfg.get("order_labels"), dict) else {}
        default_label = str(labels.get(fallback) or ORDER_DEFAULT_LABELS.get(fallback, fallback.title()))
        db = default_database()
        db.register_series(sid, display_series_name(profile), fallback, default_label)
        return db.get_episode_order(sid, fallback)
    except Exception:
        return fallback


def resolved_episode_order(profile: dict, cache_data: Optional[dict] = None) -> str:
    """Resolve the selected policy to the concrete TVDB season-type key.

    Auto deliberately resolves to ``official``. TheTVDB documents the default
    season order as generally Aired Order, and ``official`` is the API's safe
    normal/default representation. Stable TVDB episode identity remains
    separate from this SxxEyy representation choice.
    """
    policy = selected_episode_order(profile)
    if policy == "auto":
        return "official"
    return policy


def episode_order_label(profile: dict, order_key: Optional[str] = None, cache_data: Optional[dict] = None) -> str:
    order_key = order_key or selected_episode_order(profile)
    if order_key == "auto":
        return ORDER_DEFAULT_LABELS["auto"]
    if isinstance(cache_data, dict):
        for item in cache_data.get("season_types", []) or []:
            if not isinstance(item, dict) or str(item.get("type") or "") != order_key:
                continue
            alternate = str(item.get("alternateName") or "").strip()
            name = str(item.get("name") or "").strip()
            if alternate:
                return alternate
            if name:
                return name
    labels = profile.get("metadata", {}).get("order_labels", {})
    if isinstance(labels, dict) and labels.get(order_key):
        return str(labels[order_key])
    return ORDER_DEFAULT_LABELS.get(order_key, order_key.title())


def available_episode_orders(script_dir: Path, profile: dict) -> List[Tuple[str, str]]:
    """Return Auto plus only alternate orders that are actually populated."""
    cache_path = metadata_cache_path(script_dir, profile)
    data = {}
    if cache_path and cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    orders = data.get("orders", {}) if isinstance(data, dict) else {}
    result: List[Tuple[str, str]] = [("auto", episode_order_label(profile, "auto", data))]
    seen = {"auto"}
    preferred = ["official", "dvd", "absolute", "alternate", "alttwo", "regional", "altdvd"]
    for key in preferred + sorted(str(k) for k in orders.keys()):
        if key in seen:
            continue
        rows = orders.get(key)
        if not isinstance(rows, list) or not rows:
            continue
        seen.add(key)
        result.append((key, episode_order_label(profile, key, data)))
    return result


def profile_for_tvdb_id(script_dir: Path, series_id: int) -> Optional[dict]:
    for _path, profile in load_available_profiles(script_dir):
        if _series_id_from_profile(profile) == int(series_id):
            return profile
    return None


def tvdb_search_series(token: str, query: str, limit: int = 12) -> List[dict]:
    query = query.strip()
    if not query:
        return []
    params = urllib.parse.urlencode({"query": query, "limit": max(1, min(limit, 50))})
    response = tvdb_http(f"/search?{params}", token=token)
    data = response.get("data", [])
    if not isinstance(data, list):
        return []
    results: List[dict] = []
    seen = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        kind = normalise_text(str(item.get("type") or item.get("primary_type") or ""))
        if kind and kind != "series":
            continue
        raw_id = item.get("tvdb_id") or item.get("tvdbId") or item.get("series_id")
        if raw_id is None:
            object_id = str(item.get("objectID") or item.get("id") or "")
            m = re.search(r"series-(\d+)", object_id)
            raw_id = m.group(1) if m else None
        try:
            sid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if sid in seen:
            continue
        seen.add(sid)
        copy = dict(item)
        copy["_series_id"] = sid
        results.append(copy)
    return results


def choose_tvdb_search_result(results: List[dict], query: str, token: str = "") -> Optional[dict]:
    if not results:
        print(f"\nNo TheTVDB series results found for {query!r}.")
    else:
        print(f"\nTheTVDB matches for {query!r}:")
        for idx, item in enumerate(results, 1):
            name = str(item.get("name") or item.get("title") or "(unnamed)")
            year = str(item.get("year") or item.get("first_air_time") or "?")
            lang = str(item.get("primary_language") or "?")
            status = str(item.get("status") or "?")
            print(f"  {idx:>2} — {name} ({year}) — {lang} — {status} — TVDB {item['_series_id']}")
    print("   M — Enter a TheTVDB ID manually (entity-aware)")
    print("   0 — Cancel")
    raw = input("\nChoose the correct series: ").strip()
    if raw.lower() in {"m", "manual"}:
        manual = input("Enter TheTVDB ID: ").strip()
        if not manual.isdigit():
            print("Invalid TVDB ID.")
            return None
        selected = _manual_tvdb_entity_result(token, int(manual), expected_kind="series")
        if selected and selected.get("_entity_type") != "series":
            print(orange("  ◐ That TVDB ID was confirmed as a Movie, not a Series. Kurina will not reinterpret it."))
            return None
        return selected
    try:
        index = int(raw)
    except ValueError:
        print("Invalid selection.")
        return None
    if index == 0:
        return None
    if 1 <= index <= len(results):
        return results[index - 1]
    # A number outside the displayed result range is treated as an explicit
    # TVDB identity rather than an invalid menu index. This lets users paste a
    # Series ID directly when provider search wording is awkward.
    if token and index > 0:
        selected = _manual_tvdb_entity_result(token, index, expected_kind="series")
        if selected and selected.get("_entity_type") != "series":
            print(orange("  ◐ That TVDB ID was confirmed as a Movie, not a Series. Kurina will not reinterpret it."))
            return None
        return selected
    print("Invalid selection.")
    return None


def _safe_series_slug(name: str, series_id: int) -> str:
    slug = normalise_text(name)
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    return (slug or f"series-{series_id}")[:80]


def _supported_original_language(raw: str) -> str:
    return canonical_language_value(raw)


def _prompt_supported_original_language(raw: str) -> Optional[str]:
    detected = _supported_original_language(raw)
    if detected:
        return detected
    print(f"\nTheTVDB reports original language {raw!r}, which this build cannot map automatically.")
    supported = ["ja", "en", "fr", "es", "it", "pt"]
    print("Choose the original audio language for this series:")
    for idx, lang in enumerate(supported, 1):
        print(f"  {idx} — {LANG_DISPLAY[lang]}")
    print("  0 — Cancel")
    choice = input("Language: ").strip()
    try:
        idx = int(choice)
    except ValueError:
        return None
    if 1 <= idx <= len(supported):
        return supported[idx - 1]
    return None


def _persist_profile_updates(profile: dict, updates: Dict[str, Any]) -> dict:
    """Persist updates only for generated/custom Application Support profiles."""
    path_raw = str(profile.get("_path") or "")
    if not path_raw:
        profile.update(updates)
        return profile
    path = Path(path_raw)
    try:
        in_generated = path.resolve().parent == generated_profile_dir().resolve()
    except OSError:
        in_generated = False
    profile.update(updates)
    if not in_generated:
        return profile
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(updates)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return load_profile(path)
    except Exception:
        return profile


def apply_library_name(profile: dict, library_root: Path) -> dict:
    """Use the selected library folder as the human-facing/naming title for generated shows."""
    if not bool(profile.get("metadata", {}).get("generated")):
        return profile
    name = _folder_series_search_guess(library_root).strip() or library_root.name.strip()
    name = canonical_series_library_name(name)
    if not name:
        return profile
    output = dict(profile.get("output", {}))
    output.pop("folder_name", None)
    output["location"] = "central"
    return _persist_profile_updates(profile, {"library_name": name, "show_name": name, "output": output})


def create_generated_profile(script_dir: Path, search_result: dict, library_name: str = "") -> Optional[dict]:
    series_id = int(search_result["_series_id"])
    existing = profile_for_tvdb_id(script_dir, series_id)
    if existing:
        ok, _ = _ensure_generated_series_presentation(existing, fallback_hint=library_name)
        if not ok:
            return None
        return existing

    provider_name = str(search_result.get("name") or search_result.get("title") or f"TVDB {series_id}").strip()
    raw_lang = str(search_result.get("primary_language") or "").strip()
    original = _prompt_supported_original_language(raw_lang)
    if not original:
        print("Cancelled. No profile was created.")
        return None

    preference = japanese_series_name_preference()
    selection = select_series_presentation(search_result, fallback_hint=library_name, preference=preference)
    if not selection:
        print("\nERROR: TheTVDB match has no trusted English or Japanese-romaji title Kurina can use safely for library naming.")
        print("Kurina will not create folders or episode filenames from an unproven localisation.")
        return None
    name = selection.value
    presentation_source = selection.source.value

    template_path = script_dir / "profiles" / "TEMPLATE - Copy Me.json"
    if not template_path.exists():
        raise RuntimeError("Generated-profile template is missing")
    profile = json.loads(template_path.read_text(encoding="utf-8"))
    slug = _safe_series_slug(name, series_id)
    profile_path = generated_profile_dir() / f"{slug}-{series_id}.json"
    cache_path = generated_metadata_dir() / f"{slug}-{series_id}.json"

    aliases: List[str] = [name]
    if library_name.strip():
        aliases.append(library_name.strip())
    aliases.extend(_tvdb_series_result_titles(search_result))
    dedup_aliases: List[str] = []
    seen_aliases = set()
    for alias in aliases:
        key = normalise_text(alias)
        if key and key not in seen_aliases:
            seen_aliases.add(key)
            dedup_aliases.append(alias)

    desired_audio = [original, "en", "fr", "es", "it", "pt"]
    audio_order: List[str] = []
    for lang in desired_audio:
        if lang not in audio_order:
            audio_order.append(lang)
    preferred_audio = [lang for lang in ["en", "fr"] if lang != original]
    optional_audio = [lang for lang in ["es", "it", "pt"] if lang != original and lang not in preferred_audio]

    profile["profile_version"] = max(int(profile.get("profile_version", 5)), 5)
    profile["profile_name"] = name
    chosen_library_name = canonical_series_library_name(name)
    profile["library_name"] = chosen_library_name
    profile["show_name"] = chosen_library_name
    profile["original_language"] = original
    profile["media_kind"] = "series"
    profile["media_policy"] = "auto"
    profile["detection_aliases"] = dedup_aliases[:30]
    profile["episode_detection"] = {"mode": "auto", "show_tokens": dedup_aliases[:15]}
    profile["audio"]["order"] = audio_order
    profile["audio"]["required"] = [original]
    profile["audio"]["preferred"] = preferred_audio
    profile["audio"]["optional"] = optional_audio
    profile["metadata"] = {
        "provider": "thetvdb",
        "series_id": series_id,
        "provider_name": provider_name,
        "language": "eng",
        "season_types": ["official", "dvd", "absolute", "alternate", "alttwo", "regional"],
        "default_episode_order": "auto",
        "cache_file": str(cache_path),
        "generated": True,
        "media_kind": "series",
        "presentation_policy": "language-provenance",
        "presentation_policy_version": 3,
        "presentation_name_source": presentation_source,
        "presentation_preference": selection.preference,
        "discovery_alias": library_name.strip(),
    }
    profile["series_identity"] = {
        "provider": "thetvdb",
        "provider_series_id": series_id,
        "provider_name": provider_name,
        "original_language": original,
    }
    profile["series_presentation"] = {
        "name": chosen_library_name,
        "source": presentation_source,
        "preference": selection.preference,
        "discovery_alias": library_name.strip(),
    }
    profile["output"].pop("folder_name", None)
    profile["output"]["location"] = "central"

    generated_profile_dir().mkdir(parents=True, exist_ok=True)
    generated_metadata_dir().mkdir(parents=True, exist_ok=True)
    profile_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    loaded = load_profile(profile_path)
    print(f"\n✓ Added persistent series profile: {name} — TVDB {series_id}")
    print(f"  Profile: {profile_path}")
    return loaded


def search_add_series(script_dir: Path, token: str, initial_query: str = "", library_name: str = "") -> Optional[dict]:
    default = initial_query.strip()
    if default:
        raw = input(f"Search TheTVDB [Return = {default}]: ").strip()
        query = raw or default
    else:
        query = input("Series name to search on TheTVDB: ").strip()
    if not query:
        print("Cancelled.")
        return None
    results = tvdb_search_series(token, query)
    selected = choose_tvdb_search_result(results, query, token)
    if not selected:
        return None
    return create_generated_profile(script_dir, selected, library_name=library_name)



def resolve_series_from_filename_evidence(script_dir: Path, folder: Path, *, require_selected_order: bool) -> Tuple[Optional[dict], Optional[SeriesIdentityHint]]:
    """Resolve strong filename identity before considering folder/profile context.

    Returns (profile, hint). If hint is non-None but profile is None, strong local
    identity evidence exists and callers must *not* silently choose an unrelated
    folder-derived profile; they should search/prompt using this hint instead.
    """
    hint = infer_series_identity_from_media(folder)
    if not hint:
        return None, None
    suffix = f" ({hint.year})" if hint.year else ""
    print(f"\nSeries identity evidence: {hint.title}{suffix} — {hint.matches}/{hint.total} filename(s)")

    profile = profile_for_series_identity_hint(script_dir, hint)
    if profile is not None:
        if not ensure_profile_cache(script_dir, profile, require_selected_order=require_selected_order, presentation_hint=hint.title):
            return None, hint
        print(f"Detected series: {display_series_name(profile)} (filename identity)")
        return profile, hint

    try:
        token = get_tvdb_token()
    except Exception as exc:
        print(f"ERROR signing in to TheTVDB: {exc}")
        return None, hint

    results = tvdb_search_series(token, hint.title, limit=50)
    selected = choose_tvdb_series_from_identity(results, hint, files=discovery_manifest_for_folder(folder).files)
    if selected is not None:
        name = str(selected.get("name") or selected.get("title") or hint.title)
        year = _tvdb_series_result_year(selected) or hint.year
        print(f"✓ TheTVDB identity: {name}{f' ({year})' if year and year not in name else ''} — TVDB {selected['_series_id']}")
        profile = create_generated_profile(script_dir, selected, library_name=hint.title)
        if profile is None:
            return None, hint
        try:
            update_profile_metadata(script_dir, profile, token)
        except Exception as exc:
            print(f"ERROR caching TheTVDB metadata: {exc}")
            return None, hint
        if not ensure_profile_cache(script_dir, profile, token=token, require_selected_order=require_selected_order, presentation_hint=hint.title):
            return None, hint
        return profile, hint

    # The filename evidence is still stronger than any unrelated configured
    # profile. Leave the profile unresolved so the caller can prompt/search.
    return None, hint


def _folder_series_search_guess(folder: Path) -> str:
    name = folder.name
    if name.endswith(" - FIXED") and folder.parent.name:
        name = folder.parent.name
    name = re.sub(r"[._]+", " ", name)
    name = re.sub(r"\[[^\]]*\]", " ", name)
    name = re.sub(r"\((?:19|20)\d{2}\)", " ", name)
    name = re.sub(r"\b(?:19|20)\d{2}\b$", " ", name)
    return SPACE_RE.sub(" ", name).strip(" -_")


def _ensure_generated_series_presentation(profile: dict, token: Optional[str] = None,
                                          fallback_hint: str = "") -> Tuple[bool, Optional[str]]:
    """Resolve presentation from explicit policy without changing provider identity."""
    metadata = profile.get("metadata", {})
    if not bool(metadata.get("generated")):
        return True, token

    original = canonical_language_value(str(profile.get("original_language") or ""))
    if original != "ja":
        ensure_latin_generated_profile_name(profile, fallback_hint=fallback_hint)
        current = str(profile.get("library_name") or profile.get("show_name") or profile.get("profile_name") or "").strip()
        return _is_latin_presentation_text(current), token

    explicit_choice = _saved_series_presentation_choice(profile)
    if explicit_choice:
        chosen = str(explicit_choice.get("name") or "").strip()
        if chosen and _is_latin_presentation_text(chosen):
            pref = japanese_series_name_preference(profile)
            hint0 = fallback_hint.strip() or str(metadata.get("discovery_alias") or "").strip()
            _persist_generated_series_presentation(profile, chosen, "user-choice", hint0, pref)
            return True, token

    pref = japanese_series_name_preference(profile)
    hint = fallback_hint.strip() or str(metadata.get("discovery_alias") or "").strip()
    current = str(profile.get("library_name") or profile.get("show_name") or profile.get("profile_name") or "").strip()
    source = str(metadata.get("presentation_name_source") or "").strip()
    trusted_sources = {"tvdb:eng", "identity-hint", "tvdb:jpn-romaji", "provider:jpn-romaji", "user-choice"}

    # Romaji-first is an explicit user policy.  Only a trusted local/provider-JA
    # source may satisfy it; arbitrary Latin aliases remain ineligible.
    if pref is JapaneseNamePreference.ROMAJI_THEN_ENGLISH:
        if hint and _is_latin_presentation_text(hint):
            clean_hint = canonical_series_library_name(hint)
            if current != clean_hint or source != "identity-hint" or str(metadata.get("presentation_preference") or "") != pref.value:
                _persist_generated_series_presentation(profile, clean_hint, "identity-hint", hint, pref)
            return True, token
        if source in {"tvdb:jpn-romaji", "provider:jpn-romaji"} and _is_latin_presentation_text(current):
            return True, token

    # English-first (the backwards-compatible default), or English fallback when
    # a romaji-first series has no trusted romaji evidence.
    if pref is JapaneseNamePreference.ENGLISH_THEN_ROMAJI and source == "tvdb:eng" and _is_latin_presentation_text(current):
        return True, token

    local_token = token
    if not local_token:
        try:
            local_token = get_tvdb_token()
        except Exception:
            local_token = None
    series_id = metadata.get("series_id")
    if local_token and series_id:
        english = fetch_tvdb_series_presentation_title(local_token, int(series_id), "eng")
        if english:
            _persist_generated_series_presentation(profile, english, "tvdb:eng", hint, pref)
            return True, local_token

    if hint and _is_latin_presentation_text(hint):
        _persist_generated_series_presentation(profile, hint, "identity-hint", hint, pref)
        return True, local_token

    if source in trusted_sources and _is_latin_presentation_text(current):
        return True, local_token

    print(red(
        "⚠ Kurina could not establish an English or trusted Japanese-romaji series title. "
        "It will not use an arbitrary Latin localisation for filenames."
    ))
    return False, local_token


def ensure_profile_cache(script_dir: Path, profile: dict, token: Optional[str] = None,
                         require_selected_order: bool = True, presentation_hint: str = "") -> bool:
    """Ensure enough TVDB metadata exists for the requested workflow.

    Assessment may safely continue with the normal/official order when an
    explicitly selected alternate order is temporarily unavailable. Remuxing
    still requires the selected output order so Kurina never silently writes
    SxxEyy names using a different policy than the user chose.
    """
    presentation_ok, token = _ensure_generated_series_presentation(
        profile, token=token, fallback_hint=presentation_hint
    )
    if not presentation_ok:
        return False

    path = metadata_cache_path(script_dir, profile)
    policy = selected_episode_order(profile)
    wanted_order = resolved_episode_order(profile)
    cached = {}
    if path and path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            rows = cached.get("orders", {}).get(wanted_order, [])
            official_rows = cached.get("orders", {}).get("official", [])
            # A usable order establishes identity even with incomplete titles.
            # Legacy caches are filtered by index_order when building plans.
            if _order_rows_need_latin_refresh(rows):
                print("WARNING: Some cached titles require episode-specific naming review.")
            if isinstance(rows, list) and rows:
                return True
            if not require_selected_order and isinstance(official_rows, list) and official_rows:
                if policy != "auto":
                    print(orange(
                        f"\n◐ Selected {episode_order_label(profile, policy, cached)} metadata is unavailable. "
                        "Assessment will use TheTVDB's normal/Aired representation for this run."
                    ))
                return True
            print(f"\nThe cached TheTVDB metadata for {profile['profile_name']} does not contain the selected {episode_order_label(profile, policy, cached)}.")
        except Exception:
            cached = {}
    else:
        print(f"\nNo cached TheTVDB episode database found for {profile['profile_name']}.")

    answer = input("Refresh TheTVDB metadata now? [Y/n]: ").strip().lower()
    if answer not in {"", "y", "yes"}:
        if not require_selected_order and isinstance(cached.get("orders", {}).get("official", []), list) and cached.get("orders", {}).get("official"):
            return True
        return False
    try:
        token = token or get_tvdb_token()
        updated_path = update_profile_metadata(script_dir, profile, token)
        updated = json.loads(updated_path.read_text(encoding="utf-8"))
        rows = updated.get("orders", {}).get(wanted_order, [])
        if isinstance(rows, list) and rows:
            return True
        official_rows = updated.get("orders", {}).get("official", [])
        if not require_selected_order and isinstance(official_rows, list) and official_rows:
            print(orange(
                f"◐ {episode_order_label(profile, policy, updated)} is still unavailable from TheTVDB. "
                "Assessment will continue using Aired Order for this run."
            ))
            return True
        print(red(
            f"⚠ The selected {episode_order_label(profile, policy, updated)} is not available in the refreshed metadata. "
            "Choose Auto/Aired or another populated order in Settings before remuxing."
        ))
        return False
    except Exception as exc:
        print(f"ERROR fetching TheTVDB metadata: {exc}")
        return False


def resolve_assessment_profile(script_dir: Path, folder: Path) -> Optional[dict]:
    # 1) Strongest evidence: explicit repeated series identity in filenames.
    profile, filename_hint = resolve_series_from_filename_evidence(
        script_dir, folder, require_selected_order=False
    )
    if profile is not None:
        return profile
    if filename_hint is not None:
        # Strong filename evidence exists but TheTVDB did not produce a unique
        # exact match. Never fall through to unrelated profile/folder evidence.
        default = filename_hint.title + (f" {filename_hint.year}" if filename_hint.year else "")
        print(f"\nKurina could not confirm {default!r} automatically.")
        print("Search TheTVDB using the filename identity, or enter another series name.")
        try:
            token = get_tvdb_token()
        except Exception as exc:
            print(f"ERROR signing in to TheTVDB: {exc}")
            return None
        profile = search_add_series(script_dir, token, initial_query=default)
        if profile is None:
            return None
        try:
            update_profile_metadata(script_dir, profile, token)
        except Exception as exc:
            print(f"ERROR caching TheTVDB metadata: {exc}")
            return None
        return profile

    # 2) Configured-profile aliases may be read from the selected subtree only.
    # Never recursively scan parent folders: that was the v0.6.2.4 sibling-
    # contamination bug (e.g. Attack on Titan incorrectly becoming Bleach).
    if _app_is_generic_series_context(folder.name.strip()):
        detected, confidence, ranking = None, 0.0, []
    else:
        detected, confidence, ranking = detect_profile_for_folder(script_dir, folder)
    if detected is not None and confidence >= 0.90:
        print(f"\nDetected series: {detected['profile_name']} (high confidence in selected folder)")
        if ensure_profile_cache(script_dir, detected, require_selected_order=False):
            return detected
        return None

    # 3) Generic filenames such as S01E01.mkv: walk the directory *path* upward.
    # Season folders are skipped; each parent contributes only its label.
    path_profile, folder_hints = resolve_series_from_folder_path_context(
        script_dir, folder, require_selected_order=False
    )
    if path_profile is not None:
        return path_profile

    # 4) No exact path identity. A weak selected-subtree profile can be offered,
    # but it is never chosen silently and never sourced from a parent/sibling.
    if detected is not None:
        print(f"\nPossible series: {detected['profile_name']} (confidence too low to choose silently)")
        if ranking:
            print("Top profile matches: " + ", ".join(name for name, _ in ranking[:3]))
        if input(f"Use {detected['profile_name']}? [Y/n]: ").strip().lower() in {"", "y", "yes"}:
            if ensure_profile_cache(script_dir, detected, require_selected_order=False):
                return detected
            return None

    guess = ""
    if folder_hints:
        hint = folder_hints[0]
        guess = hint.title + (f" {hint.year}" if hint.year else "")
        print(f"\nNearest unresolved folder identity: {guess}")
    else:
        print("\nKurina could not identify the series from filenames or meaningful folder names.")
    try:
        token = get_tvdb_token()
    except Exception as exc:
        print(f"ERROR signing in to TheTVDB: {exc}")
        return None
    profile = search_add_series(script_dir, token, initial_query=guess)
    if profile is None:
        return None
    try:
        update_profile_metadata(script_dir, profile, token)
    except Exception as exc:
        print(f"ERROR caching TheTVDB metadata: {exc}")
        return None
    return profile


def resolve_remux_profile(script_dir: Path, folder: Path) -> Optional[dict]:
    """Resolve a source/release folder from strongest identity evidence first."""
    # 1) Explicit filename identity.
    profile, filename_hint = resolve_series_from_filename_evidence(
        script_dir, folder, require_selected_order=True
    )
    if profile is not None:
        return profile
    if filename_hint is not None:
        default = filename_hint.title + (f" {filename_hint.year}" if filename_hint.year else "")
        print(f"\nKurina could not confirm {default!r} automatically.")
        try:
            token = get_tvdb_token()
        except Exception as exc:
            print(f"ERROR signing in to TheTVDB: {exc}")
            return None
        profile = search_add_series(script_dir, token, initial_query=default)
        if profile is None:
            return None
        try:
            update_profile_metadata(script_dir, profile, token)
        except Exception as exc:
            print(f"ERROR caching TheTVDB metadata: {exc}")
            return None
        return profile

    # 2) Search configured aliases inside the selected subtree only. Generic
    # collection roots are never treated as a single series.
    if _app_is_generic_series_context(folder.name.strip()):
        detected, confidence, ranking = None, 0.0, []
    else:
        detected, confidence, ranking = detect_profile_for_folder(script_dir, folder)
    if detected is not None and confidence >= 0.90:
        print(f"\nDetected series: {detected['profile_name']} (high confidence in selected folder)")
        if ensure_profile_cache(script_dir, detected):
            return detected
        return None

    # 3) No series in S01E01-style filenames: climb parent labels exactly as a
    # person would — Season 1 -> (skip) -> Attack on Titan -> found.
    path_profile, folder_hints = resolve_series_from_folder_path_context(
        script_dir, folder, require_selected_order=True
    )
    if path_profile is not None:
        return path_profile

    # 4) Weak selected-subtree evidence may be confirmed manually; unrelated
    # parent/sibling media never enters this decision.
    if detected is not None:
        print(f"\nPossible series: {detected['profile_name']} (confidence too low to choose silently)")
        if ranking:
            print("Top profile matches: " + ", ".join(name for name, _ in ranking[:3]))
        if input(f"Use {detected['profile_name']}? [Y/n]: ").strip().lower() in {"", "y", "yes"}:
            if ensure_profile_cache(script_dir, detected):
                return detected
            return None

    guess = ""
    if folder_hints:
        hint = folder_hints[0]
        guess = hint.title + (f" {hint.year}" if hint.year else "")
    print("\nNo configured/cached Kurina profile confidently matches the selected media.")
    print("Kurina can search TheTVDB and add this series persistently.")
    try:
        token = get_tvdb_token()
    except Exception as exc:
        print(f"ERROR signing in to TheTVDB: {exc}")
        return None
    profile = search_add_series(script_dir, token, initial_query=guess)
    if profile is None:
        return None
    try:
        update_profile_metadata(script_dir, profile, token)
    except Exception as exc:
        print(f"ERROR caching TheTVDB metadata: {exc}")
        return None
    return profile


def metadata_cache_summary(script_dir: Path, profile: dict) -> str:
    path = metadata_cache_path(script_dir, profile)
    if not path or not path.exists():
        return "not cached"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        orders = data.get("orders", {}) if isinstance(data, dict) else {}
        populated = [f"{episode_order_label(profile, key, data)} {len(rows)}" for key, rows in orders.items() if isinstance(rows, list) and rows]
        fetched = data.get("fetched_at", "unknown")
        active = selected_episode_order(profile)
        active_text = episode_order_label(profile, active, data)
        if active == "auto":
            active_text += " → Aired Order"
        return f"cached {fetched} — active {active_text}" + (f" — {', '.join(populated)}" if populated else "")
    except Exception:
        return "cache unreadable"


def metadata_profiles(script_dir: Path) -> List[dict]:
    result = []
    for path in discover_profiles(script_dir):
        try:
            profile = load_profile(path)
        except Exception:
            continue
        if str(profile.get("metadata", {}).get("provider") or "").lower() == "thetvdb" and media_kind(profile) != "movie":
            result.append(profile)
    return result


def metadata_library_menu(script_dir: Path) -> int:
    profiles = metadata_profiles(script_dir)
    if not profiles:
        print("No TheTVDB-enabled profiles are configured.")
        return 0
    while True:
        print("\n" + "=" * 74)
        print(" METADATA LIBRARY — Metadata provided by TheTVDB")
        print("=" * 74)
        print("  1 — Update ALL configured series")
        print("  2 — Update ONE series")
        print("  3 — Show cache status")
        print("  4 — Select TVDB episode order")
        print("  5 — Replace stored TheTVDB credentials")
        print("  6 — Back")
        choice = input("\nChoose: ").strip()
        if choice == "6" or not choice:
            return 0
        if choice == "3":
            print()
            for profile in profiles:
                sid = profile.get("metadata", {}).get("series_id")
                current = selected_episode_order(profile)
                print(f"  {profile['profile_name']:<32} TVDB {sid:<7} {metadata_cache_summary(script_dir, profile)} · {episode_order_label(profile, current)}")
            continue
        if choice == "4":
            episode_order_settings_menu(script_dir)
            continue
        if choice == "5":
            try:
                configure_tvdb_credentials(force=True)
                print("✓ Credentials replaced in macOS Keychain")
            except Exception as exc:
                print(f"ERROR: {exc}")
            continue
        if choice not in {"1", "2"}:
            print("Invalid selection.")
            continue
        try:
            token = get_tvdb_token()
        except Exception as exc:
            print(f"\nERROR signing in to TheTVDB: {exc}")
            continue
        targets = profiles
        if choice == "2":
            # Refresh after login because persistent generated profiles may have
            # been added by an assessment in the meantime.
            profiles = metadata_profiles(script_dir)
            print("\nChoose a series:")
            for idx, profile in enumerate(profiles, 1):
                print(f"  {idx} — {profile['profile_name']} — {metadata_cache_summary(script_dir, profile)}")
            print("  S — Search TheTVDB and add another series")
            raw = input("Series number or S: ").strip()
            if raw.lower() in {"s", "search", "a", "add"}:
                added = search_add_series(script_dir, token)
                if not added:
                    continue
                targets = [added]
                profiles = metadata_profiles(script_dir)
            else:
                try:
                    targets = [profiles[int(raw) - 1]]
                except (ValueError, IndexError):
                    print("Invalid selection.")
                    continue
        successes = 0
        for profile in targets:
            try:
                update_profile_metadata(script_dir, profile, token)
                successes += 1
            except Exception as exc:
                print(f"  ✗ {profile['profile_name']}: {exc}")
        print(f"\nMetadata update complete: {successes}/{len(targets)} series cached successfully.")
        print("Metadata provided by TheTVDB. https://thetvdb.com")


# ---------- movie intelligence ----------

def tvdb_search_movies(token: str, query: str, year: str = "", limit: int = 50) -> List[dict]:
    """Search movie identities broadly, then let Kurina rank them locally.

    TVDB search is fuzzy and its year-constrained results can be non-empty while
    still omitting the obvious title match (Ponyo exposed this in v0.6.1.2).
    A provider response therefore counts as useful only when Kurina finds at
    least one semantically plausible title.  If the year-constrained result set
    contains only fuzzy noise, retry title-only and merge the two sets.

    Identity search is language-neutral.  English is a display/translation
    preference applied after the identity has been retrieved.
    """
    query = query.strip()
    year = str(year or "").strip()
    if not query:
        return []

    def search(use_year: bool) -> List[dict]:
        request = {
            "query": query,
            "limit": max(1, min(limit, 50)),
            "type": "movie",
        }
        if use_year and re.fullmatch(r"(?:19|20)\d{2}", year):
            request["year"] = year
        params = urllib.parse.urlencode(request)
        response = tvdb_http(f"/search?{params}", token=token)
        data = response.get("data", []) if isinstance(response, dict) else []
        return data if isinstance(data, list) else []

    def rows_from(data: List[dict], seen: set[int]) -> List[dict]:
        rows: List[dict] = []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict):
                continue
            kind = normalise_text(str(item.get("type") or item.get("primary_type") or ""))
            if kind and kind != "movie":
                continue
            raw_id = item.get("tvdb_id") or item.get("tvdbId") or item.get("movie_id")
            if raw_id is None:
                object_id = str(item.get("objectID") or item.get("id") or "")
                match = re.search(r"movie-(\d+)", object_id)
                raw_id = match.group(1) if match else (object_id if object_id.isdigit() else None)
            try:
                mid = int(raw_id)
            except (TypeError, ValueError):
                continue
            if mid in seen:
                continue
            seen.add(mid)
            row = dict(item)
            row["_movie_id"] = mid
            row["_display_name"] = _movie_result_display_name(row)
            rows.append(row)
        return rows

    seen: set[int] = set()
    result = rows_from(search(bool(year)), seen)

    # A non-empty TVDB response is not necessarily a useful response.  If the
    # year-constrained result set contains no plausible title, broaden the query
    # automatically and merge/dedupe the additional provider rows.
    if year:
        ranked_first = _rank_movie_results(result, query, year)
        useful = any(_movie_result_is_plausible(item, query) for item in ranked_first)
        if not useful:
            result.extend(rows_from(search(False), seen))

    return result

def _movie_filename_guess(path: Path) -> Tuple[str, str]:
    text = re.sub(r"[._]+", " ", path.stem)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    year_match = re.search(r"\b((?:19|20)\d{2})\b", text)
    year = year_match.group(1) if year_match else ""
    if year_match:
        text = text[:year_match.start()]
    text = re.split(r"(?i)\b(?:2160p|1080p|720p|576p|480p|bluray|blu-ray|bdrip|webrip|web-dl|hdtv|remux|x26[45]|hevc|avc|h264|h265)\b", text, maxsplit=1)[0]
    return SPACE_RE.sub(" ", text).strip(" -_") or path.stem, year


def _movie_title_key(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("&", " and ")
    text = re.sub(r"[^0-9A-Za-z]+", " ", text)
    return SPACE_RE.sub(" ", text).strip().lower()


def _movie_result_titles(item: dict) -> List[str]:
    """Return every useful title/alias exposed by a TVDB search/metadata row."""
    values: List[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str):
            value = value.strip()
            if value:
                values.append(value)
        elif isinstance(value, dict):
            for key in ("name", "title", "name_translated", "nameTranslated", "value"):
                add(value.get(key))

    for key in (
        "_display_name", "name_translated", "nameTranslated",
        "title_translated", "titleTranslated", "name", "title",
        "extended_title", "extendedTitle",
    ):
        add(item.get(key))

    aliases = item.get("aliases", [])
    if isinstance(aliases, list):
        for alias in aliases:
            add(alias)
    elif isinstance(aliases, dict):
        for alias in aliases.values():
            add(alias)

    translations = item.get("translations", {})
    if isinstance(translations, dict):
        for value in translations.values():
            add(value)
    elif isinstance(translations, list):
        for value in translations:
            add(value)

    slug = str(item.get("slug") or "").strip()
    if slug:
        add(slug.replace("-", " "))

    result: List[str] = []
    seen = set()
    for value in values:
        key = _movie_title_key(value)
        if key and key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _movie_result_display_name(item: dict) -> str:
    """Prefer an English-facing TVDB title when the search response exposes one."""
    for key in ("name_translated", "nameTranslated", "title_translated", "titleTranslated"):
        value = str(item.get(key) or "").strip()
        if value:
            return value

    translations = item.get("translations", {})
    if isinstance(translations, dict):
        for key in ("eng", "en", "English", "english"):
            value = translations.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict):
                candidate = str(value.get("name") or value.get("title") or "").strip()
                if candidate:
                    return candidate

    aliases = item.get("aliases", [])
    if isinstance(aliases, list):
        for alias in aliases:
            if isinstance(alias, dict):
                language = normalise_text(str(alias.get("language") or alias.get("lang") or ""))
                if language in {"eng", "en", "english"}:
                    candidate = str(alias.get("name") or alias.get("title") or "").strip()
                    if candidate:
                        return candidate

    return str(item.get("name") or item.get("title") or f"TVDB {item.get('_movie_id') or '?'}").strip()


def _movie_match_score(item: dict, guess: str, year: str) -> Tuple[float, bool]:
    guess_key = _movie_title_key(guess)
    if not guess_key:
        return 0.0, False
    guess_tokens = set(guess_key.split())
    best = 0.0
    exact = False
    for title in _movie_result_titles(item):
        title_key = _movie_title_key(title)
        if not title_key:
            continue
        if title_key == guess_key:
            exact = True
            similarity = 1.0
        else:
            ratio = difflib.SequenceMatcher(None, guess_key, title_key).ratio()
            title_tokens = set(title_key.split())
            union = guess_tokens | title_tokens
            jaccard = (len(guess_tokens & title_tokens) / len(union)) if union else 0.0
            containment = 1.0 if guess_tokens and guess_tokens.issubset(title_tokens) else 0.0
            similarity = (ratio * 0.70) + (jaccard * 0.25) + (containment * 0.05)
        best = max(best, similarity)

    score = best * 100.0
    if exact:
        score += 100.0

    item_year = str(item.get("year") or item.get("first_air_time") or "").strip()[:4]
    if year and item_year:
        if item_year == year:
            score += 45.0
        else:
            score -= 65.0
    return score, exact


def _rank_movie_results(results: List[dict], guess: str, year: str) -> List[dict]:
    ranked: List[dict] = []
    for item in results:
        row = dict(item)
        score, exact = _movie_match_score(row, guess, year)
        row["_match_score"] = score
        row["_exact_title"] = exact
        row["_display_name"] = _movie_result_display_name(row)
        ranked.append(row)
    ranked.sort(key=lambda x: (
        float(x.get("_match_score") or 0.0),
        1 if str(x.get("year") or "") == year and year else 0,
    ), reverse=True)
    return ranked


def _movie_result_is_plausible(item: dict, guess: str) -> bool:
    score = float(item.get("_match_score") or 0.0)
    if item.get("_exact_title"):
        return True
    key = _movie_title_key(guess)
    threshold = 68.0 if len(key) <= 8 else 55.0
    return score >= threshold


def _tvdb_manual_series_result(token: str, series_id: int) -> Optional[dict]:
    try:
        try:
            response = tvdb_http(f"/series/{int(series_id)}/extended?meta=translations", token=token)
        except Exception:
            response = tvdb_http(f"/series/{int(series_id)}/extended", token=token)
        series = response.get("data", {}) if isinstance(response, dict) else {}
    except Exception:
        return None
    if not isinstance(series, dict) or not series:
        return None
    provider_name = str(series.get("name") or f"TVDB {series_id}").strip()
    english = fetch_tvdb_series_presentation_title(token, int(series_id), "eng") or ""
    display = english or provider_name
    original_raw = series.get("originalLanguage") or series.get("original_language") or ""
    if isinstance(original_raw, dict):
        original_raw = original_raw.get("id") or original_raw.get("code") or original_raw.get("name") or ""
    aliases: List[str] = []
    for value in series.get("aliases", []) if isinstance(series.get("aliases"), list) else []:
        if isinstance(value, dict):
            value = value.get("name") or value.get("title") or ""
        if str(value or "").strip():
            aliases.append(str(value).strip())
    aliases.extend(_translation_named_values(series.get("translations"), "eng"))
    return {
        "_entity_type": "series",
        "_series_id": int(series_id),
        "_display_name": display,
        "name": provider_name,
        "name_translated": display,
        "year": series.get("year") or _tvdb_series_result_year(series),
        "primary_language": str(original_raw or ""),
        "type": "series",
        "aliases": aliases,
        "translations": series.get("translations") or {},
        "status": series.get("status") or "",
    }


def _tvdb_manual_movie_result(token: str, movie_id: int) -> Optional[dict]:
    try:
        response = tvdb_http(f"/movies/{int(movie_id)}/extended?meta=translations", token=token)
        movie = response.get("data", {}) if isinstance(response, dict) else {}
    except Exception:
        return None
    if not isinstance(movie, dict) or not movie:
        return None
    title = _translation_title(movie.get("translations")) or str(movie.get("name") or f"TVDB {movie_id}").strip()
    return {
        "_entity_type": "movie",
        "_movie_id": int(movie_id),
        "_display_name": title,
        "name": movie.get("name") or title,
        "name_translated": title,
        "year": movie.get("year") or "",
        "type": "movie",
        "translations": movie.get("translations") or {},
        "primary_language": movie.get("originalLanguage") or movie.get("original_language") or "",
    }


def _manual_tvdb_entity_result(token: str, tvdb_id: int, expected_kind: str = "") -> Optional[dict]:
    """Resolve a numeric TVDB ID without assuming its entity namespace.

    TVDB series and movie IDs live behind different endpoints and the same
    integer may resolve in both namespaces.  Workflow context is evidence, not
    permission to reinterpret the user's ID silently.
    """
    if not token:
        return None
    candidates: List[dict] = []
    series = _tvdb_manual_series_result(token, int(tvdb_id))
    movie = _tvdb_manual_movie_result(token, int(tvdb_id))
    if series:
        candidates.append(series)
    if movie:
        candidates.append(movie)
    if not candidates:
        print(orange(f"  ◐ TVDB ID {tvdb_id} was not found as a Series or Movie."))
        return None

    print(f"\n  TVDB ID {tvdb_id} identity check:")
    for idx, item in enumerate(candidates, 1):
        kind = str(item.get("_entity_type") or "?").upper()
        title = str(item.get("_display_name") or item.get("name") or "(unnamed)")
        year = str(item.get("year") or "?")
        context = " · matches current workflow" if expected_kind and item.get("_entity_type") == expected_kind else ""
        print(f"  {idx} — {kind} — {title} ({year}){context}")
    print("  0 — Cancel")

    # If the same integer exists in more than one TVDB namespace, require an
    # explicit choice. Workflow context is evidence, not authority to reinterpret
    # an ambiguous ID. A single existing entity may use Return as confirmation.
    default = "1" if len(candidates) == 1 else ""
    prompt = f"Choose intended TVDB entity{f' [Return = {default}]' if default else ''}: "
    raw = input(prompt).strip() or default
    try:
        index = int(raw)
    except ValueError:
        return None
    if index == 0:
        return None
    return candidates[index - 1] if 1 <= index <= len(candidates) else None


def _manual_movie_result(token: str, movie_id: int) -> Optional[dict]:
    """Backward-compatible entry point; numeric IDs are now entity-aware."""
    return _manual_tvdb_entity_result(token, movie_id, expected_kind="movie")


def _choose_movie_result(results: List[dict], guess: str, year: str, token: str = "") -> Optional[dict]:
    ranked = _rank_movie_results(results, guess, year)
    plausible = [x for x in ranked if _movie_result_is_plausible(x, guess)]

    if not ranked:
        print(f"No TheTVDB movie matches found for {guess!r}.")
    else:
        exact = [x for x in plausible if x.get("_exact_title")]
        if year:
            exact_year = [x for x in exact if str(x.get("year") or "")[:4] == year]
            if len(exact_year) == 1:
                chosen = exact_year[0]
                print(f"  ✓ TheTVDB match: {chosen['_display_name']} ({chosen.get('year') or '?'}) — TVDB {chosen['_movie_id']}")
                return chosen
        if len(exact) == 1:
            chosen = exact[0]
            print(f"  ✓ TheTVDB match: {chosen['_display_name']} ({chosen.get('year') or '?'}) — TVDB {chosen['_movie_id']}")
            return chosen

        if len(plausible) == 1 and float(plausible[0].get("_match_score") or 0.0) >= 85.0:
            chosen = plausible[0]
            print(f"  ✓ TheTVDB match: {chosen['_display_name']} ({chosen.get('year') or '?'}) — TVDB {chosen['_movie_id']}")
            return chosen

        if plausible:
            shown = plausible[:5]
            print(f"\nTheTVDB movie matches for {guess!r}:")
            for idx, item in enumerate(shown, 1):
                year_label = item.get("year") or "?"
                hint = " · best match" if idx == 1 else ""
                print(f"  {idx} — {item['_display_name']} ({year_label}) — TVDB {item['_movie_id']}{hint}")
            print("  M — Enter TheTVDB ID manually (Series or Movie)")
            print("  0 — Skip")
            raw = input("Choose the correct movie: ").strip()
            if raw.lower() == "m":
                manual = input("Enter TheTVDB ID: ").strip()
                return _manual_movie_result(token, int(manual)) if manual.isdigit() else None
            try:
                number = int(raw)
            except ValueError:
                return None
            return shown[number-1] if 1 <= number <= len(shown) else None

        # Provider fuzzy noise is evidence about the search service, not a real
        # identity ambiguity.  Do not ask the user to choose among candidates
        # Kurina has already classified as implausible.
        print(f"\nNo high-confidence TheTVDB match was found for {guess!r}.")
        print(f"Kurina discarded {len(ranked)} unrelated fuzzy result(s).")

    print("  Enter a TheTVDB ID directly (Kurina will verify Series vs Movie)")
    print("  M — Enter TheTVDB ID manually (Series or Movie)")
    print("  0 — Skip")
    raw = input("Choose / TVDB ID: ").strip().lower()
    if raw in {"0", "skip"}:
        return None
    if raw.isdigit():
        return _manual_movie_result(token, int(raw))
    if raw != "m":
        return None
    manual = input("Enter TheTVDB ID: ").strip()
    return _manual_movie_result(token, int(manual)) if manual.isdigit() else None

def _movie_original_language(movie: dict, fallback: str = "") -> str:
    raw = movie.get("originalLanguage") or movie.get("original_language") or fallback
    if isinstance(raw, dict):
        raw = raw.get("id") or raw.get("code") or raw.get("name") or ""
    return canonical_language_value(str(raw or ""))


def _translation_title(value: Any, language: str = "eng") -> str:
    """Extract one translated title from TVDB's several v4 response shapes."""
    wanted = {normalise_text(language), "eng", "en", "english"}
    if isinstance(value, dict):
        lang = normalise_text(str(value.get("language") or value.get("lang") or value.get("languageCode") or ""))
        if not lang or lang in wanted:
            candidate = str(value.get("name") or value.get("title") or "").strip()
            if candidate:
                return candidate
        for key, item in value.items():
            if normalise_text(str(key)) in wanted:
                if isinstance(item, str) and item.strip():
                    return item.strip()
                if isinstance(item, dict):
                    candidate = str(item.get("name") or item.get("title") or "").strip()
                    if candidate:
                        return candidate
        # Extended TVDB responses may wrap translated names in containers such
        # as nameTranslations rather than keying the mapping directly by lang.
        for item in value.values():
            if isinstance(item, (dict, list)):
                candidate = _translation_title(item, language)
                if candidate:
                    return candidate
    elif isinstance(value, list):
        for item in value:
            candidate = _translation_title(item, language)
            if candidate:
                return candidate
    return ""


def _movie_english_title(movie: dict, result: dict) -> str:
    embedded = _translation_title(movie.get("translations"))
    if embedded:
        return embedded
    translated = _movie_result_display_name(result)
    if translated:
        return translated
    return str(movie.get("name") or result.get("name") or result.get("title") or f"Movie {result.get('_movie_id')}").strip()


def _movie_company_names(movie: dict) -> List[str]:
    names: List[str] = []
    for key in ("studios", "productionCompanies", "production_companies"):
        value = movie.get(key, [])
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    name = str(item.get("name") or "").strip()
                else:
                    name = str(item or "").strip()
                if name:
                    names.append(name)
    companies = movie.get("companies", {})
    if isinstance(companies, dict):
        for value in companies.values():
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        name = str(item.get("name") or "").strip()
                        if name:
                            names.append(name)
    return list(dict.fromkeys(names))


def _movie_policy(movie: dict, original: str, genres: List[str]) -> str:
    genre_keys = {normalise_text(x) for x in genres}
    company_keys = {normalise_text(x) for x in _movie_company_names(movie)}
    if "anime" in genre_keys:
        return "anime"
    if original == "ja" and "animation" in genre_keys:
        return "anime"
    if original == "ja" and any("studio ghibli" in x for x in company_keys):
        return "anime"
    return "general"


def profile_for_movie_id(script_dir: Path, movie_id: int) -> Optional[dict]:
    for _path, profile in load_available_profiles(script_dir):
        try:
            if int(profile.get("metadata", {}).get("movie_id")) == int(movie_id):
                return profile
        except (TypeError, ValueError):
            pass
    return None


def create_movie_profile(script_dir: Path, token: str, result: dict) -> Optional[dict]:
    mid = int(result["_movie_id"])
    response = tvdb_http(f"/movies/{mid}/extended?meta=translations", token=token)
    movie = response.get("data", {}) if isinstance(response, dict) else {}
    if not isinstance(movie, dict):
        return None

    provider_title = str(movie.get("name") or result.get("name") or result.get("title") or f"Movie {mid}").strip()
    title = _movie_english_title(movie, result) or provider_title
    year = str(movie.get("year") or result.get("year") or "").strip()
    original = _movie_original_language(movie, str(result.get("primary_language") or ""))
    if not original:
        original = _prompt_supported_original_language(str(movie.get("originalLanguage") or result.get("primary_language") or "")) or ""
    if not original:
        return None
    genres = _genre_names(movie.get("genres", []))
    policy = _movie_policy(movie, original, genres)

    aliases = [title, provider_title, *_movie_result_titles(result)]
    dedup_aliases: List[str] = []
    seen_aliases = set()
    for alias in aliases:
        key = _movie_title_key(alias)
        if key and key not in seen_aliases:
            seen_aliases.add(key)
            dedup_aliases.append(alias)

    existing = profile_for_movie_id(script_dir, mid)
    if existing:
        output = dict(existing.get("output", {}))
        output.pop("folder_name", None)
        output["location"] = "central"
        metadata = dict(existing.get("metadata", {}))
        metadata.update({
            "provider": "thetvdb",
            "movie_id": mid,
            "media_kind": "movie",
            "generated": True,
            "language": "eng",
            "year": year,
            "provider_title": provider_title,
        })
        updated = _persist_profile_updates(existing, {
            "profile_name": title,
            "library_name": title,
            "show_name": title,
            "original_language": original,
            "media_kind": "movie",
            "media_policy": policy,
            "episode_detection": {"mode": "movie", "show_tokens": dedup_aliases},
            "detection_aliases": dedup_aliases,
            "metadata": metadata,
            "output": output,
        })
        return apply_media_policy(updated)

    template = json.loads((script_dir / "profiles" / "TEMPLATE - Copy Me.json").read_text(encoding="utf-8"))
    template.update({
        "profile_name": title,
        "library_name": title,
        "show_name": title,
        "original_language": original,
        "media_kind": "movie",
        "media_policy": policy,
    })
    template["episode_detection"] = {"mode": "movie", "show_tokens": dedup_aliases}
    template["detection_aliases"] = dedup_aliases
    order = list(dict.fromkeys([original, "ja", "en", "fr", "es", "it", "pt"]))
    template["audio"]["order"] = order
    template["audio"]["required"] = [original]
    template["audio"]["preferred"] = [x for x in ["en", "fr"] if policy == "anime" and x != original]
    template["audio"]["optional"] = [x for x in order if x != original and x not in template["audio"]["preferred"]]
    if policy == "general":
        template["subtitles"]["required_full"] = []
        template["subtitles"]["preferred_full"] = []
        template["subtitles"]["hold_if_missing_full"] = []
    cache = generated_metadata_dir() / f"movie-{mid}.json"
    template["metadata"] = {
        "provider": "thetvdb",
        "movie_id": mid,
        "media_kind": "movie",
        "generated": True,
        "language": "eng",
        "year": year,
        "provider_title": provider_title,
        "cache_file": str(cache),
    }
    template["output"].pop("folder_name", None)
    template["output"]["location"] = "central"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({
        "schema_version": 6,
        "provider": "TheTVDB",
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "movie_id": mid,
        "movie": {
            "id": mid,
            "name": title,
            "providerName": provider_title,
            "year": year,
            "originalLanguage": original,
            "genres": genres,
            "companies": _movie_company_names(movie),
            "mediaPolicy": policy,
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    slug = _safe_series_slug(title, mid)
    profile_path = generated_profile_dir() / f"movie-{slug}-{mid}.json"
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_profile(profile_path)


def movie_output_path(profile: dict) -> Path:
    title = clean_filename_title(display_series_name(profile))
    year = str(profile.get("metadata", {}).get("year") or "").strip()
    label = f"{title} ({year})" if year else title
    return kurina_output_base() / label / f"{label}.mkv"


def write_movie_assessment_html(path: Path, profile: dict, plan: EpisodePlan) -> None:
    """Write a Source-Fusion-aligned, self-contained movie assessment report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    esc = lambda value: html_lib.escape(str(value or ""))
    policy = media_policy_summary(profile)
    structure = target_structure_problems(plan, profile, require_filename=True)
    critical_notes = [x for x in plan.reviews if _is_content_critical_issue(x)]
    review_notes = [x for x in plan.reviews if x not in critical_notes]
    preferred_notes = ["Missing preferred: " + x for x in plan.incomplete]
    normalisation_notes = list(structure)
    evidence_notes = [x for x in plan.info if str(x).startswith("Kurina classified") or str(x).startswith("Kurina inferred")]

    if critical_notes:
        verdict, klass, verdict_note = "CRITICAL", "critical", "Required content or identity needs review"
    elif review_notes or preferred_notes or normalisation_notes:
        verdict, klass, verdict_note = "NEEDS WORK", "needs", "Usable media with decisions or normalisation remaining"
    else:
        verdict, klass, verdict_note = "PASS", "pass", "No work required"

    issue_cards: List[str] = []
    for note in critical_notes:
        issue_cards.append(f'<div class="issue-card critical"><div class="issue-title">⚠ Required-content issue</div><div>{esc(note)}</div></div>')
    for note in review_notes:
        issue_cards.append(f'<div class="issue-card needs"><div class="issue-title">◐ Review required</div><div>{esc(note)}</div></div>')
    for note in preferred_notes:
        issue_cards.append(f'<div class="issue-card needs"><div class="issue-title">◐ Preferred content missing</div><div>{esc(note)}</div></div>')
    if normalisation_notes:
        normalisation_list = ''.join(f'<li>{esc(x)}</li>' for x in normalisation_notes)
        issue_cards.append(f'<div class="issue-card needs"><div class="issue-title">◐ Normalisation required · {len(normalisation_notes)} item(s)</div><div>Kurina can prepare a clean library copy.</div><details class="inline-details"><summary>Show changes</summary><ul>{normalisation_list}</ul></details></div>')
    if not issue_cards:
        issue_cards.append('<div class="issue-card pass"><div class="issue-title">✓ No quality-control issues found</div><div>This movie satisfies the active media policy and normalisation standard.</div></div>')

    source_data = plan.source_json or {}
    tracks = source_data.get("tracks") if isinstance(source_data, dict) else []
    track_rows: List[str] = []
    for track in tracks or []:
        props = track.get("properties") or {}
        kind = str(track.get("type") or "track").title()
        lang = props.get("language_ietf") or props.get("language") or "und"
        name = props.get("track_name") or "(unnamed)"
        codec = track.get("codec") or ""
        channels = props.get("audio_channels")
        detail = " · ".join(str(x) for x in [lang, codec, f"{channels}ch" if channels else ""] if x)
        track_rows.append(f'<div class="track-row"><div><b>{esc(kind)}</b><span>{esc(name)}</span></div><small>{esc(detail)}</small></div>')
    if not track_rows:
        track_rows.append('<div class="muted">No track inventory available.</div>')

    year = str(profile.get("metadata", {}).get("year") or "").strip()
    tvdb_id = profile.get("metadata", {}).get("movie_id")
    generated = datetime.now().isoformat(timespec="seconds")
    selected_audio = []
    for role, track in sorted(plan.roles.items()):
        if str(role).startswith("audio:"):
            selected_audio.append(f'{esc(track.name or role)} · {esc(track.language_ietf or track.language or "und")}')
    selected_audio_html = '<br>'.join(selected_audio) if selected_audio else 'No selected audio evidence recorded'
    evidence_html = ''.join(f'<div class="evidence">↳ {esc(x)}</div>' for x in evidence_notes) or '<div class="muted">No additional inference evidence recorded.</div>'

    css = r'''
:root{color-scheme:light dark;--bg:#f4f5f7;--panel:#fff;--panel2:#f8fafc;--text:#111827;--muted:#707887;--line:#e1e5ea;--green:#16803c;--amber:#ad5a00;--red:#c52b2b;--blue:#2563eb;--shadow:0 10px 28px rgba(15,23,42,.055)}
@media(prefers-color-scheme:dark){:root{--bg:#0b0d10;--panel:#15181d;--panel2:#1b1f26;--text:#f4f6f8;--muted:#9da6b2;--line:#2a3039;--green:#65d990;--amber:#ffb45b;--red:#ff7c73;--blue:#7aa7ff;--shadow:none}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}main{max-width:1120px;margin:auto;padding:46px 24px 84px}.eyebrow{font-size:11px;letter-spacing:.14em;font-weight:800;color:var(--muted)}.hero{display:flex;align-items:flex-start;justify-content:space-between;gap:24px;margin-top:5px}.hero h1{font-size:38px;line-height:1.05;letter-spacing:-.025em;margin:4px 0 7px}.sub,.muted{color:var(--muted)}.verdict{border:1px solid var(--line);background:var(--panel);border-radius:999px;padding:7px 11px;font-size:11px;font-weight:850;white-space:nowrap;box-shadow:var(--shadow)}.verdict.pass,.pass-text{color:var(--green)}.verdict.needs,.needs-text{color:var(--amber)}.verdict.critical,.critical-text{color:var(--red)}.meta{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:12px;margin-top:12px}.policy{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:1px;background:var(--line);border:1px solid var(--line);border-radius:15px;overflow:hidden;margin-top:24px;box-shadow:var(--shadow)}.policy>div{background:var(--panel);padding:15px 16px}.policy small,.metric small,.track-row small{display:block;color:var(--muted)}.policy b{display:block;margin-top:4px;font-size:15px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}.metric,.issue-card,.surface{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;box-shadow:var(--shadow)}.metric b{display:block;font-size:13px;letter-spacing:.01em}.metric span{display:block;font-size:25px;font-weight:750;margin:4px 0}.metric.pass,.issue-card.pass{border-left:4px solid var(--green)}.metric.needs,.issue-card.needs{border-left:4px solid var(--amber)}.metric.critical,.issue-card.critical{border-left:4px solid var(--red)}.issue-card.info{border-left:4px solid var(--blue)}h2{font-size:18px;margin:34px 0 13px}.issue-card{margin:9px 0}.issue-title{font-size:12px;font-weight:850;letter-spacing:.02em;margin-bottom:5px}.inline-details{margin-top:9px}.inline-details summary,details.technical>summary{cursor:pointer;color:var(--muted);font-weight:700}.inline-details ul{margin-bottom:0}.track-row{display:flex;justify-content:space-between;gap:18px;padding:10px 0;border-bottom:1px solid var(--line)}.track-row:last-child{border-bottom:0}.track-row span{display:block;color:var(--muted);margin-top:2px}.technical{background:var(--panel);border:1px solid var(--line);border-radius:14px;margin-top:12px;padding:0 16px;box-shadow:var(--shadow)}details.technical>summary{padding:15px 0}.technical-body{border-top:1px solid var(--line);padding:15px 0}.technical-body>div{margin:6px 0}.evidence{color:var(--muted);padding-left:8px}.path{word-break:break-word}hr{border:0;border-top:1px solid var(--line);margin:34px 0}
'''
    page = f'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(display_series_name(profile))} — Kurina Assessment</title><style>{css}</style></head><body><main>
<div class="eyebrow">KURINA · ASSESSMENT</div>
<div class="hero"><div><h1>{esc(display_series_name(profile))}</h1><div class="sub">{esc(year) if year else 'Movie'} · {esc(policy['name'])} policy</div></div><span class="verdict {klass}">{verdict}</span></div>
<div class="meta"><span><b>TVDB:</b> {esc(tvdb_id or '—')}</span><span><b>Generated:</b> {esc(generated)}</span><span>Assessment is read-only.</span></div>
<div class="policy"><div><small>Media</small><b>Movie</b></div><div><small>Policy</small><b>{esc(policy['name'])}</b></div><div><small>Original audio</small><b>{esc(policy['original_display'])} · Required</b></div><div><small>Subtitles</small><b>{esc(policy['subtitles'])}</b></div></div>
<h2>At a glance</h2><div class="grid"><div class="metric {klass}"><b>MEDIA HEALTH</b><span>{verdict}</span><small>{esc(verdict_note)}</small></div><div class="metric"><b>IDENTITY</b><span>{esc(year or 'Known')}</span><small>TVDB movie {esc(tvdb_id or '—')}</small></div><div class="metric"><b>SELECTED AUDIO</b><span>{sum(1 for role in plan.roles if str(role).startswith('audio:'))}</span><small>{selected_audio_html}</small></div></div>
<h2>What needs attention</h2>{''.join(issue_cards)}
<h2>Track map</h2><div class="surface">{''.join(track_rows)}</div>
<h2>Evidence</h2><details class="technical"><summary>Technical evidence &amp; source details</summary><div class="technical-body"><div><b>Source file</b></div><div class="path muted">{esc(plan.source)}</div><div><b>Expected output</b></div><div class="path muted">{esc(plan.output)}</div>{evidence_html}</div></details>
<hr><div class="meta"><span>Understand → Assess → Decide → Fix → Verify → Remember</span><span>No source was modified by this assessment.</span></div>
</main></body></html>'''
    path.write_text(page, encoding="utf-8")

def movie_collection_workflow(script_dir: Path, folder: Path, remux: bool) -> RunOutcome:
    mkvmerge = find_mkvmerge()
    if not mkvmerge:
        print("ERROR: MKVToolNix is required.")
        return RunOutcome("failed")
    inventory = discovery_manifest_for_folder(folder).files
    files = [p for p in inventory if not path_is_inside(p, kurina_output_base())]
    files = [p for p in files if not any(normalise_text(part) in DEFAULT_IGNORED_MEDIA_FOLDERS for part in p.relative_to(folder).parts[:-1])]
    if not files:
        print("No supported movie media files were found.")
        return RunOutcome("review_required")
    print("\nMedia identity resolved as Movie / feature media.")
    print(f"Movie candidates: {len(files)}")
    try:
        token = get_tvdb_token()
    except Exception as exc:
        print(f"ERROR signing in to TheTVDB: {exc}")
        return RunOutcome("failed")
    selection = Selection(inventory)
    for path in set(inventory) - set(files):
        selection.exclude(path, "Managed output or recognised extras directory")
    movie_plans, movie_results, movie_profiles = [], {}, {}
    assessed = 0
    failed = 0
    for index, source in enumerate(files, 1):
        guess, year = _movie_filename_guess(source)
        print(f"\n[{index}/{len(files)}] {source.name}")
        try:
            print("  Searching TheTVDB…")
            results = tvdb_search_movies(token, guess, year)
            chosen = _choose_movie_result(results, guess, year, token)
            if not chosen:
                print(orange("  ◐ No movie identity was selected; this file was left unchanged."))
                continue

            if chosen.get("_entity_type") == "series":
                print(green("  ✓ The entered TVDB ID is a Series. Kurina will reroute the selected folder to the series workflow."))
                profile = create_generated_profile(script_dir, chosen, library_name=folder.name)
                if not profile:
                    return RunOutcome("review_required")
                try:
                    update_profile_metadata(script_dir, profile, token)
                except Exception as exc:
                    print(f"ERROR caching TheTVDB series metadata: {exc}")
                    return RunOutcome("failed")
                return media_workflow(script_dir, folder) if remux else assess_existing_library(script_dir, folder)

            print("  Loading movie metadata…")
            profile = create_movie_profile(script_dir, token, chosen)
            if not profile:
                print(orange("  ◐ Movie metadata could not be resolved; this file was left unchanged."))
                continue
            profile = apply_media_policy(profile)
            output = movie_output_path(profile)

            print("  Inspecting media tracks…")
            data = identify_mkv(mkvmerge, source)
            plan = EpisodePlan(source=source, source_json=data, output=output)
            plan.identity.title = display_series_name(profile)
            selection.bind(plan).movie = True
            movie_plans.append(plan)
            movie_profiles[plan.observation_id] = profile
            classify_tracks(data, profile, plan)
            if plan.ambiguities:
                resolve_batch_ambiguities([plan], profile)
            _check_planned_tracks(selection, [plan], profile)

            report_dir = reports_dir() / safe_report_series_name(profile) / "Assessments"
            report_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            report = report_dir / f"{safe_report_series_name(profile)} — Movie Assessment — {stamp}.html"
            write_movie_assessment_html(report, profile, plan)
            shutil.copy2(report, report_dir.parent / "Latest Assessment.html")
            assessed += 1

            policy = media_policy_summary(profile)
            print(f"  Identity: {display_series_name(profile)} ({profile.get('metadata',{}).get('year') or '?'})")
            print(f"  Policy: {policy['name']} · {policy['original_display']} original audio REQUIRED · subtitles {policy['subtitles']}")
            print(f"  Report: {report}")
            if not remux:
                continue
            if plan.status == "REVIEW":
                print(red("  ⚠ Blocked until required-content / ambiguity issues are resolved."))
                continue
            conflict = "skip"
            if output.exists():
                if input("  Existing managed output found. Replace only after validation? [y/N]: ").strip().lower() not in {"y", "yes"}:
                    continue
                conflict = "replace"
            if input(f"  Type REMUX to create {output.name}: ").strip() != "REMUX":
                continue

            def log(message: str) -> None:
                print("  " + message)

            assert_plan_destination_is_managed(plan, kurina_output_base(), conflict)
            ok = process_plan(mkvmerge, plan, profile, log, output_root=kurina_output_base(), conflict_action=conflict)
            movie_results[str(source)] = (ok, "Movie remux validation")
        except Exception as exc:
            failed += 1
            print(red(f"  ⚠ Movie assessment failed for {source.name}: {exc}"))
            print("  No source was modified; Kurina will continue with the next movie.")
            continue
    if remux:
        def verify_movie(plan):
            return _output_verifier(mkvmerge, movie_profiles[plan.observation_id], selection)(plan)
        report = reports_dir() / f"Movie integrity {datetime.now():%Y-%m-%d_%H-%M-%S}.txt"
        summary = write_batch_integrity_report(report, movie_plans, selection=selection, verify=verify_movie,
                                     process_results=movie_results, verification_clean=not failed)
        print(f"Movie integrity report: {report}")
        return summary.outcome
    else:
        print(f"\nMovie assessment complete: {assessed}/{len(files)} report(s) created" + (f" · {failed} failure(s)" if failed else ""))
    if failed:
        return RunOutcome("failed")
    if assessed != len(files) or any(p.reviews for p in movie_plans):
        return RunOutcome("review_required")
    return RunOutcome("success_with_limitations" if any(p.incomplete for p in movie_plans) else "success")

# ---------- reports / UI ----------

def choose_folder(prompt: str) -> Optional[Path]:
    if sys.platform == "darwin" and shutil.which("osascript"):
        script = (
            'tell application "System Events"\n'
            'activate\n'
            f'set chosenFolder to choose folder with prompt {json.dumps(prompt)}\n'
            'return POSIX path of chosenFolder\n'
            'end tell'
        )
        proc = subprocess.run(["osascript", "-e", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode == 0 and proc.stdout.strip():
            return Path(proc.stdout.strip()).expanduser().resolve()
        if "User canceled" in proc.stderr or "(-128)" in proc.stderr:
            return None
    raw = input(f"{prompt}\nDrag the folder here, then press Return:\n> ").strip().strip("'\"")
    return Path(raw).expanduser().resolve() if raw else None


def path_is_inside(path: Path, possible_parent: Path) -> bool:
    try:
        path.resolve().relative_to(possible_parent.resolve())
        return True
    except ValueError:
        return False


def episode_label(plan: EpisodePlan) -> str:
    ident = plan.identity
    if ident.absolute is not None and ident.season and ident.episode:
        return f"Episode {ident.absolute} → S{ident.season:02d}E{ident.episode:02d}"
    if ident.season and ident.episode:
        return f"S{ident.season:02d}E{ident.episode:02d}"
    return plan.source.name


def status_label(plan: EpisodePlan) -> str:
    if plan.status == "INCOMPLETE" and len(plan.incomplete) == 1:
        return f"INCOMPLETE — {plan.incomplete[0].upper()}"
    if plan.status == "PROCESSED" and plan.incomplete:
        return "PROCESSED — INCOMPLETE"
    return plan.status


def describe_plan(plan: EpisodePlan, profile: dict) -> List[str]:
    lines = [f"[{status_label(plan)}] {episode_label(plan)}", f"  Source: {plan.source}"]
    if plan.output:
        lines.append(f"  Output: {plan.output}")
    for role in role_order(plan, profile):
        track = plan.roles[role]
        lines.append(
            f"  ✓ {role}: track {track.id} — {track.name or '(unnamed)'} "
            f"[{track.language_ietf or track.language or 'und'}]"
        )
    for msg in plan.info:
        lines.append(f"  ⓘ {msg}")
    for msg in plan.warnings:
        lines.append(f"  ⚠ {msg}")
    if plan.processed_reason:
        lines.append(f"  ✓ PROCESSED: {plan.processed_reason}")
        if plan.processed_output:
            lines.append(f"  ⓘ Validated output: {plan.processed_output}")
    if plan.done_reason:
        lines.append(f"  ✓ DONE: {plan.done_reason}")
    for msg in plan.incomplete:
        lines.append(f"  ◐ INCOMPLETE: {msg}")
    for msg in plan.metadata_issues:
        lines.append(f"  ⓘ METADATA: {msg}")
    for msg in plan.reviews:
        lines.append(f"  ✗ REVIEW: {msg}")
    return lines


def write_report(path: Path, plans: Iterable[EpisodePlan], profile: dict, header: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        f.write("\n".join(header) + "\n\n")
        for plan in plans:
            f.write("\n".join(describe_plan(plan, profile)) + "\n\n")


def report_all(report_dir: Path, plans: List[EpisodePlan], profile: dict, input_root: Path, output_root: Path) -> Tuple[Path, str]:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    ready = [p for p in plans if p.status == "READY"]
    incomplete = [p for p in plans if p.status == "INCOMPLETE"]
    processed = [p for p in plans if p.status == "PROCESSED"]
    done = [p for p in plans if p.status == "DONE"]
    reviews = [p for p in plans if p.status == "REVIEW"]
    missing_fr = [p for p in incomplete if any("Français audio" in h or "French audio" in h for h in p.incomplete)]

    header = [
        f"{APP_NAME} v{APP_VERSION} analysis report",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"Profile: {profile['profile_name']}",
        f"Input: {input_root}",
        f"Output: {output_root}",
        f"Files: {len(plans)} | READY: {len(ready)} | INCOMPLETE: {len(incomplete)} | PROCESSED: {len(processed)} | DONE: {len(done)} | REVIEW: {len(reviews)}",
    ]
    run_dir = report_dir / f"Remux — {stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    combined = run_dir / "Remux Plan.txt"
    write_report(combined, plans, profile, header)
    write_report(run_dir / "Ready.txt", ready, profile, header)
    write_report(run_dir / "Incomplete.txt", incomplete, profile, header)
    write_report(run_dir / "Already Prepared.txt", processed, profile, header)
    write_report(run_dir / "Done.txt", done, profile, header)
    write_report(run_dir / "Review.txt", reviews, profile, header)
    if missing_fr:
        write_report(run_dir / "Incomplete — Missing French Audio.txt", missing_fr, profile, header)
    return combined, stamp


def print_banner() -> None:
    print("=" * 74)
    print(f" {APP_NAME.upper()} v{APP_VERSION} — clean, assess and maintain your media library")
    print(" Sources are protected. Remux output is validated in Kurina Output before use.")
    print("=" * 74)



def after_task_prompt() -> bool:
    """Return True when the user wants to exit the app, False for main menu."""
    while True:
        print("\nWhat next?")
        print("  1 — Return to Main Menu")
        print("  2 — Exit Kurina")
        choice = input("\nChoose: ").strip()
        if choice in {"", "1"}:
            return False
        if choice == "2":
            return True
        print("Invalid selection.")


def select_parent_and_output(profile: dict, purpose: str) -> Tuple[Optional[Path], Optional[Path]]:
    parent = choose_folder(
        f"Choose the parent {profile['show_name']} folder for {purpose}. "
        f"The managed {output_folder_name(profile)} folder lives inside it."
    )
    if parent is None:
        return None, None
    return parent, resolve_output_root(parent, profile)


def select_folder_profile_and_output(script_dir: Path, purpose: str) -> Tuple[Optional[dict], Optional[Path], Optional[Path]]:
    """Folder-first profile detection for library-facing workflows.

    The user may choose either the parent series folder or the managed FIXED
    folder itself. The series profile is inferred from that selection using the
    same confidence/fallback logic as Analyse / Remux.
    """
    chosen = choose_folder(
        f"Choose the TV-series folder for {purpose}. "
        "You may select either the parent series folder or its managed FIXED folder; "
        "Kurina will identify the series profile automatically when confidence is high."
    )
    if chosen is None:
        return None, None, None

    profile = choose_profile_for_folder(script_dir, chosen)
    if not profile:
        return None, None, None

    fixed_name = output_folder_name(profile)
    if chosen.name == fixed_name:
        parent = chosen.parent
        output_root = chosen
    else:
        parent = chosen
        output_root = resolve_output_root(parent, profile)

    return profile, parent, output_root



def reconcile_present_episode_release(pair: Tuple[int, int], expected: Dict[Tuple[int, int], ExpectedEpisode], future: Dict[Tuple[int, int], ExpectedEpisode]) -> Optional[ExpectedEpisode]:
    """Promote a locally present, confidently identified listed episode.

    Provider air dates are advisory. If TVDB lists the episode identity but its
    date is future/stale, the existence of a valid local file is stronger evidence
    for assessment completeness. Unseen future episodes remain excluded from missing.
    """
    if pair in future and pair not in expected:
        record = future.pop(pair)
        expected[pair] = record
        return record
    return None


def _parse_iso_date(value: Any) -> Optional[datetime.date]:
    text = str(value or "").strip()
    if not text:
        return None
    # TVDB commonly returns YYYY-MM-DD; tolerate timestamps as well.
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return datetime.strptime(text[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def expected_episode_catalog(script_dir: Path, profile: dict) -> Tuple[Dict[Tuple[int, int], ExpectedEpisode], Dict[Tuple[int, int], ExpectedEpisode], str]:
    """Return (released, future, cache_description) from the official TVDB order.

    Season 0/specials are excluded from the core completeness count because the
    primary goal is finding gaps in the numbered TV-series run. Episodes with a
    known air date in the future are also excluded from MISSING.
    """
    cache_path = metadata_cache_path(script_dir, profile)
    if cache_path is None or not cache_path.exists():
        raise RuntimeError(
            "Existing-library assessment needs cached TheTVDB metadata. "
            "Use Metadata Library → Update ONE series, then run the assessment again."
        )
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    policy = selected_episode_order(profile)
    order_key = resolved_episode_order(profile, data)
    official = data.get("orders", {}).get(order_key, [])
    used_fallback = False
    if not isinstance(official, list) or not official:
        fallback_rows = data.get("orders", {}).get("official", [])
        if isinstance(fallback_rows, list) and fallback_rows:
            official = fallback_rows
            order_key = "official"
            used_fallback = policy != "auto"
        else:
            raise RuntimeError(
                "The TheTVDB cache has no normal/default episode-order data. "
                "Refresh this series from the Metadata Library first."
            )
    today = datetime.now().date()
    released: Dict[Tuple[int, int], ExpectedEpisode] = {}
    future: Dict[Tuple[int, int], ExpectedEpisode] = {}
    for item in official:
        if not isinstance(item, dict):
            continue
        try:
            season = int(_episode_field(item, "seasonNumber", "season", default=0) or 0)
            episode = int(_episode_field(item, "number", "episodeNumber", default=0) or 0)
        except (TypeError, ValueError):
            continue
        if season <= 0 or episode <= 0:
            continue
        title = presentation_title(item.get("name"))
        aired_raw = _episode_field(item, "aired", "firstAired", "airDate", "date", default="")
        aired = str(aired_raw or "").strip()
        try:
            tvdb_id = int(_episode_field(item, "id"))
        except (TypeError, ValueError):
            tvdb_id = None
        record = ExpectedEpisode(season=season, episode=episode, title=title, aired=aired, tvdb_id=tvdb_id)
        air_date = _parse_iso_date(aired)
        target = future if (air_date is not None and air_date > today) else released
        # Keep the first official row for a season/episode slot; duplicates in
        # provider data should not inflate the expected episode count.
        target.setdefault((season, episode), record)
    fetched = str(data.get("fetched_at") or "unknown")
    order_text = episode_order_label(profile, order_key, data)
    if used_fallback:
        order_text += f" (temporary assessment fallback; selected {episode_order_label(profile, policy, data)} unavailable)"
    elif policy == "auto":
        order_text = f"Auto → {order_text}"
    return released, future, f"{cache_path.name} (fetched {fetched}) · Order: {order_text}"


def series_reports_dir(profile: dict) -> Path:
    return reports_dir() / safe_series_folder_name(display_series_name(profile))


def assessment_reports_dir(profile: dict) -> Path:
    return series_reports_dir(profile) / "Assessments"


def technical_reports_dir(profile: dict) -> Path:
    return series_reports_dir(profile) / "Technical"


def processing_reports_dir(profile: dict) -> Path:
    return series_reports_dir(profile) / "Processing"


def assessment_scope_label(scope_type: str, scope_season: Optional[int] = None) -> str:
    if scope_type == "season" and scope_season is not None:
        return f"TVDB Season {scope_season:02d}"
    if scope_type == "batch":
        return "Selected folder / downloaded batch"
    return "Entire series library"


def choose_assessment_scope(folder: Path, scope_choice: Optional[str] = None) -> Tuple[Optional[str], Optional[int]]:
    """Resolve what the selected folder means to the user, not merely its name."""
    if scope_choice is None and not folder_looks_episodic(folder):
        return "batch", None
    suggested_season = selected_scope_season(folder)
    if scope_choice:
        if scope_choice.startswith("season:"):
            try:
                return "season", int(scope_choice.split(":", 1)[1])
            except ValueError:
                pass
        if scope_choice in {"batch", "series"}:
            return scope_choice, None

    print("\nWhat are you assessing?")
    if suggested_season is not None:
        print(f"  1 — TVDB Season {suggested_season:02d} (judge that season for completeness)")
        print("  2 — This selected folder / downloaded batch only")
        print("  3 — Entire series library")
        print("  4 — Cancel")
        raw = input("\nChoose [1]: ").strip() or "1"
        if raw == "1":
            return "season", suggested_season
        if raw == "2":
            return "batch", None
        if raw == "3":
            return "series", None
        return None, None

    print("  1 — This selected folder / downloaded batch only")
    print("      Assess the files here; do not infer that unselected episodes are missing.")
    print("  2 — Entire series library")
    print("      Compare this folder with all released TheTVDB episodes.")
    print("  3 — Cancel")
    raw = input("\nChoose [1]: ").strip() or "1"
    if raw == "1":
        return "batch", None
    if raw == "2":
        return "series", None
    return None, None


def assessment_state_path(script_dir: Path, profile: dict, library_root: Path, scope_key: str = "series") -> Path:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", str(profile.get("profile_name") or "Series")).strip("_") or "Series"
    digest = hashlib.sha1((str(library_root.resolve()) + "|" + scope_key).encode("utf-8")).hexdigest()[:10]
    base = library_state_dir()
    return base / f"{slug}_{digest}.json"


def load_assessment_state(script_dir: Path, profile: dict, library_root: Path, scope_key: str = "series") -> dict:
    path = assessment_state_path(script_dir, profile, library_root, scope_key)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_assessment_state(script_dir: Path, profile: dict, library_root: Path, payload: dict, scope_key: str = "series") -> Path:
    path = assessment_state_path(script_dir, profile, library_root, scope_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def _assessment_ignore_names(profile: dict) -> set[str]:
    names = set(DEFAULT_IGNORED_MEDIA_FOLDERS)
    for value in profile.get("assessment", {}).get("ignore_folders", []):
        text = normalise_text(str(value))
        if text:
            names.add(text)
    return names


def _assessment_scan_paths(library_root: Path, profile: dict) -> Tuple[List[Path], List[Path], List[Path]]:
    """Return (episode candidates, ignored extra media, ignored directories).

    Recognised extras folders are pruned before their media is inspected, so
    featurettes/bonus content can never distort series completeness or episode
    quality. 'Specials' is intentionally not ignored by default.
    """
    fixed_name = output_folder_name(profile)
    selected_is_fixed = library_root.name == fixed_name
    ignored_names = _assessment_ignore_names(profile)
    paths: List[Path] = []
    ignored_files: List[Path] = []
    ignored_dirs: List[Path] = []

    for root_raw, dirs, files in os.walk(library_root, topdown=True):
        root = Path(root_raw)
        keep_dirs: List[str] = []
        for dirname in dirs:
            child = root / dirname
            norm = normalise_text(dirname)
            if norm in ignored_names:
                ignored_dirs.append(child)
                try:
                    ignored_files.extend(sorted(p for p in child.rglob("*") if is_supported_media_file(p)))
                except OSError:
                    pass
                continue
            if dirname == VERSIONS_DIRNAME:
                continue
            if not selected_is_fixed and dirname == fixed_name:
                continue
            keep_dirs.append(dirname)
        dirs[:] = keep_dirs
        for filename in files:
            candidate = root / filename
            if candidate.suffix.lower() in SUPPORTED_MEDIA_EXTENSIONS:
                paths.append(candidate)
    return sorted(paths), sorted(set(ignored_files)), sorted(set(ignored_dirs))


def _assessment_structure_problems(plan: EpisodePlan, profile: dict) -> List[str]:
    """Return normalisation issues without turning them into source-hunting issues."""
    problems = target_structure_problems(plan, profile, require_filename=True)
    return [
        msg for msg in problems
        if not msg.startswith("Metadata issue:") and not msg.startswith("Identity/track review:")
    ]


def _is_selection_issue(message: str) -> bool:
    text = message.strip()
    return text.startswith("Ambiguous ") or text.startswith("Multiple files map to ") or text.startswith("Multiple raw source files map to ")


def _is_content_critical_issue(message: str) -> bool:
    text = message.strip()
    return (
        text.startswith("Missing required ")
        or text.startswith("Expected exactly 1 video track")
        or text.startswith("Only special-purpose ")
        or text.startswith("Could not inspect MKV")
        or text.startswith("Could not inspect media")
    )


def _row_content_status(row: dict) -> str:
    critical = [msg for msg in row.get("issues", []) if _is_content_critical_issue(str(msg))]
    if critical:
        return "CRITICAL"
    if row.get("missing_preferred"):
        return "INCOMPLETE"
    return "COMPLETE"


def _row_normalisation_status(row: dict) -> str:
    # Selection ambiguity is different from missing content: the media may be
    # complete, but Kurina cannot safely decide which candidate to keep.
    issues = [str(msg) for msg in row.get("issues", [])]
    if any(_is_selection_issue(msg) for msg in issues):
        return "REVIEW"
    # Other non-content issues (metadata/identity safety) also require review.
    if any(not _is_content_critical_issue(msg) for msg in issues):
        return "REVIEW"
    if row.get("normalisation"):
        return "NEEDS_NORMALISATION"
    return "COMPLIANT"


def _best_content_status(rows: List[dict]) -> str:
    statuses = {_row_content_status(row) for row in rows}
    if "COMPLETE" in statuses:
        return "COMPLETE"
    if "INCOMPLETE" in statuses:
        return "INCOMPLETE"
    return "CRITICAL"


def _episode_normalisation_status(rows: List[dict]) -> str:
    if len(rows) > 1:
        return "REVIEW"
    statuses = {_row_normalisation_status(row) for row in rows}
    if "REVIEW" in statuses:
        return "REVIEW"
    if "NEEDS_NORMALISATION" in statuses:
        return "NEEDS_NORMALISATION"
    return "COMPLIANT"


def _episode_quality_control_status(row: dict) -> str:
    """Return the user-facing QC verdict for a present episode.

    PASS means nothing requires action. NEEDS_WORK means the file is usable but
    either preferred content is missing or normalisation/selection still needs
    attention. CRITICAL is reserved for required/content-safety failures.
    Missing episodes are handled separately by SERIES COMPLETENESS.
    """
    if row.get("presence") != "PRESENT":
        return "NOT_ASSESSED"
    if row.get("content") == "CRITICAL":
        return "CRITICAL"
    if row.get("content") == "INCOMPLETE":
        return "NEEDS_WORK"
    if row.get("normalisation_status") != "COMPLIANT":
        return "NEEDS_WORK"
    return "PASS"


def _html_status(status: str) -> str:
    cls = {"PASS": "pass", "NEEDS_WORK": "needs", "CRITICAL": "critical"}.get(status, "muted")
    icon = {"PASS": "✓", "NEEDS_WORK": "◐", "CRITICAL": "⚠"}.get(status, "•")
    label = {"PASS": "PASS", "NEEDS_WORK": "NEEDS WORK", "CRITICAL": "CRITICAL"}.get(status, status)
    return f'<span class="status {cls}">{icon} {html_lib.escape(label)}</span>'


def write_assessment_html(*, path: Path, profile: dict, library_root: Path, scope_type: str,
                          scope_season: Optional[int], episode_rows: List[dict], missing_pairs: List[Tuple[int, int]],
                          ignored_extra_files: List[Path], extra_review: List[dict], cache_desc: str,
                          found_count: int, expected_count: Optional[int],
                          identity_inference_lines: Optional[List[str]] = None) -> None:
    """Write one human-facing, self-contained assessment report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    series_name = display_series_name(profile)
    qc_pass = [r for r in episode_rows if r.get("quality_control") == "PASS"]
    qc_work = [r for r in episode_rows if r.get("quality_control") == "NEEDS_WORK"]
    qc_critical = [r for r in episode_rows if r.get("quality_control") == "CRITICAL"]
    ambiguity_rows = [r for r in episode_rows if r.get("selection_issues")]
    naming_rows = [r for r in episode_rows if _episode_row_is_naming_only(r)]
    straightforward_rows = [r for r in episode_rows if r.get("normalisation_status") == "NEEDS_NORMALISATION" and not _episode_row_is_naming_only(r)]
    incomplete_rows = [r for r in episode_rows if r.get("content") == "INCOMPLETE"]
    critical_rows = [r for r in episode_rows if r.get("content") == "CRITICAL"]
    provider_override_rows = [r for r in episode_rows if r.get("release_notes")]
    policy = media_policy_summary(profile)

    def esc(value: Any) -> str:
        return html_lib.escape(str(value or ""))

    scope_label = assessment_scope_label(scope_type, scope_season)
    if scope_type == "batch":
        completeness_card = f'<div class="metric neutral"><b>Selected batch</b><span>{found_count} identified episode(s)</span><small>Series completeness not evaluated</small></div>'
    else:
        complete = not missing_pairs
        klass = "pass" if complete else "needs"
        result = "COMPLETE" if complete else "INCOMPLETE"
        completeness_card = f'<div class="metric {klass}"><b>{result}</b><span>{found_count}/{expected_count or 0} found</span><small>{len(missing_pairs)} missing</small></div>'

    issue_groups: List[str] = []
    if ambiguity_rows:
        patterns: Dict[str, List[str]] = {}
        for row in ambiguity_rows:
            label = f"S{row['season']:02d}E{row['episode']:02d}"
            for issue in row.get("selection_issues", []):
                patterns.setdefault(str(issue), []).append(label)
        cards = []
        for issue, episodes in sorted(patterns.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            sample = ", ".join(episodes[:8]) + (f" +{len(episodes)-8} more" if len(episodes) > 8 else "")
            cards.append(f'<div class="issue-card needs"><div class="issue-title">◐ Track / selection ambiguity · {len(episodes)} episode(s)</div><div>{esc(issue)}</div><small>{esc(sample)}</small></div>')
        issue_groups.append("".join(cards))
    if naming_rows:
        issue_groups.append(f'<div class="issue-card needs"><div class="issue-title">◐ Naming only · {len(naming_rows)} episode(s)</div><div>These files can be corrected without remuxing.</div></div>')
    if straightforward_rows:
        issue_groups.append(f'<div class="issue-card needs"><div class="issue-title">◐ Normalisation required · {len(straightforward_rows)} episode(s)</div><div>Kurina can prepare clean copies without needing a track-selection decision.</div></div>')
    if incomplete_rows:
        issue_groups.append(f'<div class="issue-card needs"><div class="issue-title">◐ Preferred content missing · {len(incomplete_rows)} episode(s)</div><div>The files are usable, but do not fully meet the preferred content standard.</div></div>')
    if critical_rows:
        issue_groups.append(f'<div class="issue-card critical"><div class="issue-title">⚠ Critical content issue · {len(critical_rows)} episode(s)</div><div>A required track/content condition is not satisfied.</div></div>')
    if extra_review:
        issue_groups.append(f'<div class="issue-card critical"><div class="issue-title">⚠ Unidentified / unexpected media · {len(extra_review)} file(s)</div></div>')
    if provider_override_rows:
        issue_groups.append(f'<div class="issue-card info"><div class="issue-title">ⓘ Provider date override · {len(provider_override_rows)} episode(s)</div><div>Kurina identified these exact listed episodes locally and counted them as valid despite stale/future TheTVDB dates.</div></div>')
    if not issue_groups:
        issue_groups.append('<div class="issue-card pass"><div class="issue-title">✓ No quality-control issues found</div></div>')

    episode_blocks: List[str] = []
    for row in episode_rows:
        label = f"S{row['season']:02d}E{row['episode']:02d}"
        title = esc(row.get("title"))
        if row.get("presence") == "MISSING":
            episode_blocks.append(f'<details class="episode"><summary><span><b>{label}</b> — {title}</span><span class="status needs">— MISSING</span></summary><div class="detail-body">Source required.</div></details>')
            continue
        status = str(row.get("quality_control") or "NEEDS_WORK")
        detail_lines: List[str] = []
        for source_row in row.get("files", []):
            try:
                rel = Path(source_row.get("path") or "").relative_to(library_root)
            except Exception:
                rel = source_row.get("path") or ""
            detail_lines.append(f'<div class="file">File: {esc(rel)}</div>')
        for msg in row.get("release_notes", []):
            detail_lines.append(f'<div class="info-text">ⓘ Provider date: {esc(msg)}</div>')
        for msg in row.get("missing_preferred", []):
            detail_lines.append(f'<div class="needs-text">◐ Missing preferred: {esc(msg)}</div>')
        for msg in row.get("critical_issues", []):
            detail_lines.append(f'<div class="critical-text">⚠ {esc(msg)}</div>')
        for msg in row.get("selection_issues", []):
            detail_lines.append(f'<div class="needs-text">◐ {esc(msg)}</div>')
        for msg in row.get("normalisation", []):
            detail_lines.append(f'<div class="muted">ⓘ {esc(msg)}</div>')
        for source_row in row.get("files", []):
            plan = source_row.get("plan")
            if isinstance(plan, EpisodePlan):
                for msg in plan.info:
                    if str(msg).startswith("Kurina classified") or str(msg).startswith("Kurina inferred"):
                        detail_lines.append(f'<div class="evidence">↳ {esc(msg)}</div>')
        detail_body = "".join(detail_lines) or '<div class="muted">No additional detail.</div>'
        episode_blocks.append(f'<details class="episode"><summary><span><b>{label}</b> — {title}</span>{_html_status(status)}</summary><div class="detail-body">{detail_body}</div></details>')

    missing_details = ""
    if scope_type != "batch" and missing_pairs:
        rows_html = []
        lookup = {(r['season'], r['episode']): r for r in episode_rows}
        for pair in missing_pairs:
            r = lookup.get(pair, {})
            rows_html.append(f"<li>S{pair[0]:02d}E{pair[1]:02d} — {esc(r.get('title'))}</li>")
        missing_details = f'<details class="long-list"><summary>Missing episodes · {len(missing_pairs)}</summary><ul>{"".join(rows_html)}</ul></details>'

    generated = datetime.now().isoformat(timespec="seconds")
    inference_html = ""
    if identity_inference_lines:
        body_lines = [line for line in identity_inference_lines if line and not set(line) <= {"─"}]
        if body_lines and body_lines[0] == "IDENTITY INFERENCE":
            body_lines = body_lines[1:]
        if body_lines:
            inference_html = (
                '<h2>How Kurina identified this batch</h2>'
                '<div class="issue-card info">'
                + '<br>'.join(esc(line) for line in body_lines)
                + '</div>'
            )
    css = '''
:root { color-scheme: light dark; --bg:#f3f4f6; --panel:#fff; --panel2:#f8fafc; --text:#111827; --muted:#697180; --line:#e1e5ea; --green:#16803c; --amber:#ad5a00; --red:#c52b2b; --blue:#2563eb; }
@media (prefers-color-scheme: dark) { :root { --bg:#0c0e11; --panel:#15181d; --panel2:#1b1f26; --text:#f4f6f8; --muted:#9da6b2; --line:#2a3039; --green:#65d990; --amber:#ffb45b; --red:#ff7c73; --blue:#7aa7ff; } }
* { box-sizing:border-box; } body { margin:0; background:var(--bg); color:var(--text); font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; } main { max-width:1120px; margin:0 auto; padding:46px 24px 84px; } .eyebrow { font-size:11px; letter-spacing:.13em; font-weight:800; color:var(--muted); } h1 { font-size:36px; line-height:1.08; margin:6px 0 6px; } h2 { margin:34px 0 14px; font-size:18px; } .sub { color:var(--muted); margin-bottom:14px; } .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:12px; } .metric,.issue-card { background:var(--panel); border:1px solid var(--line); border-radius:14px; padding:16px; } .metric b { display:block; font-size:15px; } .metric span { display:block; font-size:26px; margin:4px 0; font-weight:700; } .metric small,.issue-card small,.muted { color:var(--muted); } .metric.pass,.issue-card.pass { border-left:4px solid var(--green); } .metric.needs,.issue-card.needs { border-left:4px solid var(--amber); } .metric.critical,.issue-card.critical { border-left:4px solid var(--red); } .issue-card.info { border-left:4px solid var(--blue); } .status { font-weight:700; white-space:nowrap; border:1px solid var(--line); background:var(--panel2); border-radius:999px; padding:4px 8px; font-size:11px; } .status.pass,.pass-text { color:var(--green); } .status.needs,.needs-text { color:var(--amber); } .status.critical,.critical-text { color:var(--red); } .info-text { color:var(--blue); } .issue-card { margin:9px 0; } .issue-title { font-weight:800; margin-bottom:5px; font-size:12px; letter-spacing:.02em; } details.episode, details.long-list { background:var(--panel); border:1px solid var(--line); border-radius:12px; margin:8px 0; overflow:hidden; } summary { cursor:pointer; display:flex; justify-content:space-between; gap:18px; padding:13px 15px; align-items:center; } .detail-body { border-top:1px solid var(--line); padding:14px 16px; } .detail-body > div { margin:5px 0; } .file { word-break:break-word; } .evidence { color:var(--muted); padding-left:10px; } .long-list ul { max-height:360px; overflow:auto; padding-right:20px; } .meta { display:flex; gap:14px; flex-wrap:wrap; color:var(--muted); font-size:12px; } .policy { background:var(--panel); border:1px solid var(--line); border-radius:14px; padding:16px; margin:18px 0 24px; display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; } .policy small { color:var(--muted); display:block; } .policy b { font-size:15px; } hr { border:0; border-top:1px solid var(--line); margin:34px 0; }
'''
    completeness_section = missing_details or ('<div class="issue-card pass">✓ No missing episodes in the assessed scope.</div>' if scope_type != 'batch' else '<div class="issue-card">Selected-batch assessment does not infer missing episodes outside this folder.</div>')
    page = f'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(series_name)} — Kurina Assessment</title><style>{css}</style></head><body><main>
<div class="eyebrow">KURINA · ASSESSMENT</div><h1>{esc(series_name)}</h1><div class="sub">{esc(scope_label)} · {esc(policy['name'])} policy</div>
<div class="meta"><span><b>Target:</b> {esc(library_root)}</span><span><b>Generated:</b> {esc(generated)}</span></div>
<div class="policy"><div><small>Media</small><b>TV Series</b></div><div><small>Policy</small><b>{esc(policy['name'])}</b></div><div><small>Original audio</small><b>{esc(policy['original_display'])} · Required</b></div><div><small>Subtitles</small><b>{esc(policy['subtitles'])}</b></div></div>
{inference_html}
<h2>At a glance</h2><div class="grid">{completeness_card}<div class="metric pass"><b>PASS</b><span>{len(qc_pass)}</span><small>No work required</small></div><div class="metric needs"><b>NEEDS WORK</b><span>{len(qc_work)}</span><small>Usable / normalisation needed</small></div><div class="metric critical"><b>CRITICAL</b><span>{len(qc_critical)}</span><small>Required/content safety issue</small></div></div>
<h2>What needs attention</h2>{''.join(issue_groups)}
<h2>Completeness</h2>{completeness_section}
<h2>Episode health</h2>{''.join(episode_blocks)}
<h2>Other media</h2><div class="grid"><div class="metric"><b>Ignored extras</b><span>{len(ignored_extra_files)}</span></div><div class="metric"><b>Other review files</b><span>{len(extra_review)}</span></div></div>
<hr><div class="meta"><span>TheTVDB: {esc(cache_desc)}</span><span>Assessment is read-only.</span></div>
</main></body></html>'''
    path.write_text(page, encoding="utf-8")


def assess_existing_library(script_dir: Path, library_root: Optional[Path] = None, scope_choice: Optional[str] = None, post_actions: bool = True, expected_plans=()) -> RunOutcome:
    """Read-only health assessment for existing local or mounted network libraries."""
    mkvmerge = find_mkvmerge()
    if not mkvmerge:
        print("\nERROR: mkvmerge was not found. MKVToolNix must be installed in /Applications.")
        return RunOutcome("failed")

    if library_root is None:
        library_root = choose_folder(
            "Choose the existing TV-series library, season, or downloaded batch to assess. "
            "Kurina will READ it only and identify the series profile automatically."
        )
        if library_root is None:
            print("Cancelled. Nothing was changed.")
            return RunOutcome("cancelled")
    resolved_kind = resolve_media_kind_for_folder(script_dir, library_root)
    if resolved_kind is None:
        return RunOutcome("cancelled")
    if resolved_kind is MediaKind.MOVIE:
        return movie_collection_workflow(script_dir, library_root, remux=False)

    profile = resolve_assessment_profile(script_dir, library_root)
    if not profile:
        print("\nKurina could not confirm the Series identity from the available evidence.")
        print("This does not prove the selection is a Movie; it only means the Series hypothesis remains unresolved.")
        print("  1 — Re-evaluate this selection as Movie / feature media")
        print("  0 — Stop and review the source / metadata")
        if input("Choose [0]: ").strip() == "1":
            return movie_collection_workflow(script_dir, library_root, remux=False)
        return RunOutcome("review_required")
    profile = apply_media_policy(profile)
    if media_kind(profile) == "series" and not require_valid_series_profile(profile):
        return RunOutcome("review_required")
    try:
        titles = load_titles(script_dir, profile)
        catalog_expected, catalog_future, cache_desc = expected_episode_catalog(script_dir, profile)
        scope_type, scope_season = choose_assessment_scope(library_root, scope_choice)
        if scope_type is None:
            print("Cancelled. Nothing was changed.")
            return RunOutcome("cancelled")
        if scope_type == "season" and scope_season is not None:
            expected = {pair: meta for pair, meta in catalog_expected.items() if pair[0] == scope_season}
            future = {pair: meta for pair, meta in catalog_future.items() if pair[0] == scope_season}
            resolved_scope_choice = f"season:{scope_season}"
        else:
            expected = dict(catalog_expected)
            future = dict(catalog_future)
            resolved_scope_choice = scope_type
        scope_key = resolved_scope_choice
    except Exception as exc:
        print(f"\nERROR loading assessment metadata: {exc}")
        return RunOutcome("failed")

    network = network_mount_for_path(library_root)
    series_name = display_series_name(profile)
    print(f"\nLibrary:  {library_root}")
    print(f"Series:   {series_name}")
    print(f"TVDB:     {profile['profile_name']}")
    print(f"Metadata: TheTVDB {cache_desc}")
    if scope_type == "season" and scope_season is not None:
        print(f"Scope:    TVDB Season {scope_season:02d} ({len(expected)} released episode(s) expected)")
    elif scope_type == "batch":
        print("Scope:    Selected folder / downloaded batch (series completeness will not be inferred)")
    else:
        print(f"Scope:    Entire series library ({len(expected)} released episode(s) expected)")
    if network:
        print(f"Network source detected: {network[1]} mounted at {network[0]}")
    print("SAFETY: Existing-library assessment is READ-ONLY. No media file, Finder tag, filename, folder or NAS item will be modified.")
    if future and scope_type != "batch":
        print(f"Provider currently marks {len(future)} episode(s) future/unreleased; local identified files will be reconciled before completeness is calculated.")

    files, ignored_extra_files, ignored_extra_dirs = _assessment_scan_paths(library_root, profile)
    selection = _selection_for_folder(library_root, files, ignored_extra_files)
    if not files and not ignored_extra_files:
        print(selection.coverage())
        print("\nNo supported media files were found beneath the selected library folder.")
        return RunOutcome("review_required")
    print(f"Episode-candidate media files: {len(files)}")
    if ignored_extra_files:
        print(f"Recognised extras ignored: {len(ignored_extra_files)} media file(s) in {len(ignored_extra_dirs)} folder(s)")
    print("Assessing library health...\n")

    expected_outputs = {p.processed_output or p.output: p for p in expected_plans}
    episode_inference = build_episode_identity_inference(script_dir, library_root, files, profile, titles)
    if not expected_plans:
        confirm_episode_mapping(episode_inference)
    selection.inference = episode_inference
    print_episode_identity_inference(episode_inference)

    target_root = resolve_output_root(library_root, profile)
    rows: List[dict] = []
    by_pair: Dict[Tuple[int, int], List[dict]] = {}
    unidentified: List[dict] = []

    for idx, path in enumerate(files, start=1):
        try:
            rel = path.relative_to(library_root)
        except ValueError:
            rel = path.name
        print(f"[{idx}/{len(files)}] {rel}")
        row = {
            "path": str(path),
            "season": None,
            "episode": None,
            "title": "",
            "issues": [],
            "missing_preferred": [],
            "normalisation": [],
        }
        try:
            data = identify_mkv(mkvmerge, path)
            plan = build_plan(
                path, data, profile, titles, target_root,
                episode_inference=episode_inference,
                review_ranked_choices=path in expected_outputs and any(
                    d.choice == "keep" for d in expected_outputs[path].decisions),
            )
            if path in expected_outputs:
                original = expected_outputs[path]
                if original.coordinate:
                    coordinate = original.coordinate
                    if (titles.order != coordinate.order or
                            titles.episode_ids.get((plan.identity.season, plan.identity.episode)) != coordinate.provider_id):
                        plan.reviews.append("Provider order or episode identity changed after translation")
                        original.numbering_issue = plan.reviews[-1]
                reconcile_output_decisions(original, plan, profile)
                for ambiguity in plan.ambiguities:
                    message = f"{path.name}: {ambiguity['message']}"
                    if message not in original.policy_issues:
                        original.policy_issues.append(message)
            row["plan"] = plan
            row["observation_id"] = selection.bind(plan).key
        except Exception as exc:
            row["issues"].append(f"Could not inspect media: {exc}")
            rows.append(row)
            unidentified.append(row)
            continue

        season, episode = plan.identity.season, plan.identity.episode
        row["season"] = season
        row["episode"] = episode
        row["title"] = plan.identity.title
        row["missing_preferred"] = list(plan.incomplete)
        row["normalisation"] = _assessment_structure_problems(plan, profile)
        row["issues"] = [*plan.reviews, *plan.metadata_issues]

        if season is None or episode is None:
            if not row["issues"]:
                row["issues"].append("Could not determine episode identity")
            unidentified.append(row)
        else:
            pair = (season, episode)
            meta = expected.get(pair) or future.get(pair)
            if meta is not None:
                row["title"] = meta.title or row["title"]
            promoted = reconcile_present_episode_release(pair, expected, future)
            if promoted is not None:
                row["release_note"] = (f"TheTVDB lists this episode as future/unreleased ({promoted.aired or 'date unknown'}), "
                                       "but Kurina identified the exact listed episode locally and counted it as valid.")
                plan.info.append("Provider airdate conflict: local identified episode accepted as valid evidence")
            elif pair not in expected:
                row["issues"].append("Episode identity is not present in the listed TheTVDB episode set")
            by_pair.setdefault(pair, []).append(row)
        rows.append(row)

    # Duplicate canonical episodes are a normalisation/selection problem, not a
    # missing-content problem. Keep every candidate and make the episode reviewable.
    for pair, grouped in by_pair.items():
        if len(grouped) <= 1:
            continue
        names = ", ".join(Path(r["path"]).name for r in grouped)
        for row in grouped:
            row["issues"].append(f"Multiple files map to S{pair[0]:02d}E{pair[1]:02d}: {names}")

    observed_expected_pairs = {pair for pair in by_pair if pair in expected}
    found_count = len(observed_expected_pairs)
    if scope_type == "batch":
        # A selected/downloaded batch answers "are THESE files healthy?" rather
        # than pretending everything outside the folder is missing.
        missing_pairs: List[Tuple[int, int]] = []
        expected_for_rows = {pair: expected[pair] for pair in sorted(observed_expected_pairs)}
    else:
        missing_pairs = [pair for pair in sorted(expected) if pair not in observed_expected_pairs]
        expected_for_rows = expected

    episode_rows: List[dict] = []
    for pair, meta in sorted(expected_for_rows.items()):
        grouped = by_pair.get(pair, [])
        if not grouped:
            episode_rows.append({
                "season": meta.season,
                "episode": meta.episode,
                "title": meta.title,
                "presence": "MISSING",
                "content": "NOT_ASSESSED",
                "normalisation_status": "NOT_ASSESSED",
                "files": [],
                "missing_preferred": [],
                "critical_issues": [],
                "selection_issues": [],
                "normalisation": [],
            })
            continue
        content = _best_content_status(grouped)
        norm_status = _episode_normalisation_status(grouped)
        missing_preferred: List[str] = []
        critical_issues: List[str] = []
        selection_issues: List[str] = []
        normalisation: List[str] = []
        release_notes: List[str] = []
        for row in grouped:
            for msg in row.get("missing_preferred", []):
                if msg not in missing_preferred:
                    missing_preferred.append(msg)
            for msg in row.get("issues", []):
                if _is_content_critical_issue(str(msg)):
                    if msg not in critical_issues:
                        critical_issues.append(msg)
                elif msg not in selection_issues:
                    selection_issues.append(msg)
            for msg in row.get("normalisation", []):
                if msg not in normalisation:
                    normalisation.append(msg)
            note = str(row.get("release_note") or "").strip()
            if note and note not in release_notes:
                release_notes.append(note)
        episode_rows.append({
            "season": meta.season,
            "episode": meta.episode,
            "title": meta.title,
            "presence": "PRESENT",
            "content": content,
            "normalisation_status": norm_status,
            "files": grouped,
            "missing_preferred": missing_preferred,
            "critical_issues": critical_issues,
            "selection_issues": selection_issues,
            "normalisation": normalisation,
            "release_notes": release_notes,
        })

    content_complete = [r for r in episode_rows if r["presence"] == "PRESENT" and r["content"] == "COMPLETE"]
    content_incomplete = [r for r in episode_rows if r["presence"] == "PRESENT" and r["content"] == "INCOMPLETE"]
    content_critical = [r for r in episode_rows if r["presence"] == "PRESENT" and r["content"] == "CRITICAL"]
    norm_compliant = [r for r in episode_rows if r["presence"] == "PRESENT" and r["normalisation_status"] == "COMPLIANT"]
    norm_needed = [r for r in episode_rows if r["presence"] == "PRESENT" and r["normalisation_status"] == "NEEDS_NORMALISATION"]
    norm_review = [r for r in episode_rows if r["presence"] == "PRESENT" and r["normalisation_status"] == "REVIEW"]

    for row in episode_rows:
        row["quality_control"] = _episode_quality_control_status(row)
    qc_pass = [r for r in episode_rows if r.get("quality_control") == "PASS"]
    qc_needs_work = [r for r in episode_rows if r.get("quality_control") == "NEEDS_WORK"]
    qc_critical = [r for r in episode_rows if r.get("quality_control") == "CRITICAL"]

    extra_review: List[dict] = []
    for row in rows:
        season, episode = row.get("season"), row.get("episode")
        if season is None or episode is None:
            extra_review.append(row)
            continue
        pair = (int(season), int(episode))
        if pair not in expected:
            extra_review.append(row)

    selection = _assessment_selection(episode_rows, extra_review, selection)
    print(selection.coverage())
    previous = load_assessment_state(script_dir, profile, library_root, scope_key)
    previous_status = previous.get("episode_status", {}) if isinstance(previous.get("episode_status", {}), dict) else {}
    # v0.4.2.3 changes reporting vocabulary, not the underlying media state.
    # Translate v0.4.2.2 status names before diffing so a terminology migration
    # does not falsely report every episode as having changed.
    legacy_status_map = {
        "COMPLETE": "PASS",
        "INCOMPLETE": "NEEDS_WORK_CONTENT",
        "CONTENT_COMPLETE_SELECTION_REVIEW": "NEEDS_WORK_SELECTION",
        "CONTENT_COMPLETE_NEEDS_NORMALISATION": "NEEDS_WORK_NORMALISATION",
    }
    previous_status = {key: legacy_status_map.get(str(value), str(value)) for key, value in previous_status.items()}
    current_status: Dict[str, str] = {}
    for row in episode_rows:
        key = f"S{row['season']:02d}E{row['episode']:02d}"
        if row["presence"] == "MISSING":
            status = "MISSING"
        elif row.get("quality_control") == "CRITICAL":
            status = "CRITICAL"
        elif row["content"] == "INCOMPLETE":
            status = "NEEDS_WORK_CONTENT"
        elif row["normalisation_status"] == "REVIEW":
            status = "NEEDS_WORK_SELECTION"
        elif row["normalisation_status"] == "NEEDS_NORMALISATION":
            status = "NEEDS_WORK_NORMALISATION"
        else:
            status = "PASS"
        current_status[key] = status
    changes = [(key, previous_status.get(key), status) for key, status in current_status.items() if previous_status.get(key) not in {None, status}]

    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    assessments_dir = assessment_reports_dir(profile)
    technical_dir = technical_reports_dir(profile)
    assessments_dir.mkdir(parents=True, exist_ok=True)
    technical_dir.mkdir(parents=True, exist_ok=True)
    report_name = safe_report_series_name(profile)
    technical_run_dir = technical_dir / f"Assessment — {stamp}"
    technical_run_dir.mkdir(parents=True, exist_ok=True)
    report = technical_run_dir / "Library Health.txt"
    wanted = technical_run_dir / "Needs Attention.txt"
    scope_file = "Batch" if scope_type == "batch" else (f"Season {scope_season:02d}" if scope_type == "season" and scope_season is not None else "Library")
    html_report = assessments_dir / f"{report_name} — {scope_file} Assessment — {stamp}.html"
    latest_html = series_reports_dir(profile) / "Latest Assessment.html"

    series_complete = scope_type != "batch" and len(missing_pairs) == 0
    lines = [
        f"{APP_NAME} v{APP_VERSION} existing-library health assessment",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"Series: {series_name}",
        f"TheTVDB identity: {profile['profile_name']}",
        f"Library: {library_root}",
        f"Scope: {assessment_scope_label(scope_type, scope_season)}",
        f"Metadata: TheTVDB {cache_desc}",
        "Assessment mode: READ-ONLY — selected library was not modified",
        "",
        *episode_identity_inference_report_lines(episode_inference),
        "SERIES COMPLETENESS",
        "────────────────────────────────────────",
        *(
            [
                f"Expected released episodes: {len(expected)}",
                f"Episodes found: {found_count}",
                f"Missing episodes: {len(missing_pairs)}",
                f"Result: {'✓ SERIES COMPLETE' if series_complete else '◐ SERIES INCOMPLETE'} — {found_count}/{len(expected)} released episodes found",
            ]
            if scope_type != "batch"
            else [
                "Not evaluated for selected/downloaded batch scope.",
                f"Identified episodes in selected batch: {found_count}",
                "Kurina will not infer that episodes outside this folder are missing.",
            ]
        ),
        "",
        "QUALITY CONTROL",
        "────────────────────────────────────────",
        selection.coverage(),
        f"Episodes assessed: {found_count}",
        f"✓ PASS: {len(qc_pass)}",
        f"◐ NEEDS WORK: {len(qc_needs_work)}",
        f"⚠ CRITICAL: {len(qc_critical)}",
        "",
        "CONTENT DIAGNOSTICS",
        "────────────────────────────────────────",
        f"✓ Content complete: {len(content_complete)}",
        f"◐ Missing preferred content: {len(content_incomplete)}",
        f"⚠ Critical/required content issue: {len(content_critical)}",
        "",
        "NORMALISATION DIAGNOSTICS",
        "────────────────────────────────────────",
        f"✓ Kurina compliant: {len(norm_compliant)}",
        f"◐ Needs work: {len(norm_needed) + len(norm_review)}",
        f"  - Straightforward normalisation: {len(norm_needed)}",
        f"  - Selection/safety ambiguity: {len(norm_review)}",
        "",
        "EXTRAS / NON-EPISODE MEDIA",
        "────────────────────────────────────────",
        f"Ignored recognised extras: {len(ignored_extra_files)} media file(s) in {len(ignored_extra_dirs)} folder(s)",
        f"Other unexpected/unidentified media files to review: {len(extra_review)}",
        f"Future/unreleased TVDB entries excluded: {len(future)}",
        "",
    ]
    if ignored_extra_dirs:
        lines.append("Ignored folders:")
        for folder in ignored_extra_dirs:
            try:
                rel = folder.relative_to(library_root)
            except ValueError:
                rel = folder
            lines.append(f"  ✓ {rel}")
        lines.append("")
    if changes:
        lines.append(f"CHANGES SINCE PREVIOUS ASSESSMENT: {len(changes)}")
        for key, before, after in sorted(changes):
            lines.append(f"  {key}: {before} → {after}")
        lines.append("")

    lines.extend(["EPISODE DETAILS", "────────────────────────────────────────", ""])
    for row in episode_rows:
        label = f"S{row['season']:02d}E{row['episode']:02d}"
        title = row.get("title") or ""
        lines.append(f"{label} — {title}")
        if row["presence"] == "MISSING":
            lines.append("  Presence: — MISSING")
            lines.append("")
            continue
        lines.append("  Presence: ✓ PRESENT")
        qc_map = {
            "PASS": "✓ PASS",
            "NEEDS_WORK": "◐ NEEDS WORK",
            "CRITICAL": "⚠ CRITICAL",
        }
        lines.append(f"  Quality control: {qc_map[row['quality_control']]}")
        if row["content"] == "COMPLETE":
            lines.append("  Content: ✓ Meets Kurina content standard")
        elif row["content"] == "INCOMPLETE":
            lines.append("  Content: ◐ Preferred content missing")
        else:
            lines.append("  Content: ⚠ CRITICAL — required/content safety issue")
        norm_map = {
            "COMPLIANT": "✓ KURINA COMPLIANT",
            "NEEDS_NORMALISATION": "◐ NEEDS WORK — straightforward normalisation",
            "REVIEW": "◐ NEEDS WORK — selection/safety ambiguity",
        }
        lines.append(f"  Normalisation: {norm_map[row['normalisation_status']]}")
        for source_row in row["files"]:
            try:
                rel = Path(source_row["path"]).relative_to(library_root)
            except ValueError:
                rel = source_row["path"]
            lines.append(f"  File: {rel}")
        for msg in row.get("missing_preferred", []):
            lines.append(f"  ◐ Missing preferred: {msg}")
        for msg in row.get("critical_issues", []):
            lines.append(f"  ⚠ Content issue: {msg}")
        for msg in row.get("selection_issues", []):
            lines.append(f"  ⚠ Review: {msg}")
        for msg in row.get("normalisation", []):
            lines.append(f"  ⓘ Normalisation detail: {msg}")
        lines.append("")

    if extra_review:
        lines.extend(["OTHER UNEXPECTED / UNIDENTIFIED MEDIA", "────────────────────────────────────────", ""])
        for row in extra_review:
            path = Path(row.get("path") or "UNIDENTIFIED")
            try:
                rel = path.relative_to(library_root)
            except ValueError:
                rel = path
            lines.append(f"⚠ {rel}")
            for msg in row.get("issues", []):
                lines.append(f"  {msg}")
            lines.append("")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    wanted_lines = [
        f"{APP_NAME} v{APP_VERSION} — needs attention",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"Series: {series_name}",
        f"Library: {library_root}",
        f"Scope: {assessment_scope_label(scope_type, scope_season)}",
        "",
        *episode_identity_inference_report_lines(episode_inference),
        "QUALITY CONTROL",
        "────────────────────────────────────────",
        selection.coverage(),
        f"Episodes assessed: {found_count}",
        f"✓ PASS: {len(qc_pass)}",
        f"◐ NEEDS WORK: {len(qc_needs_work)}",
        f"⚠ CRITICAL: {len(qc_critical)}",
        "",
        "SOURCE HUNTING",
        "────────────────────────────────────────",
        f"Missing episodes: {len(missing_pairs)}",
    ]
    for pair in missing_pairs:
        meta = expected[pair]
        wanted_lines.append(f"  — S{pair[0]:02d}E{pair[1]:02d} — {meta.title}")
    wanted_lines.append(f"Incomplete episodes (preferred content missing): {len(content_incomplete)}")
    for row in content_incomplete:
        wanted_lines.append(f"  ◐ S{row['season']:02d}E{row['episode']:02d} — {row['title']} — {'; '.join(row['missing_preferred'])}")
    wanted_lines.append(f"Critical content issues: {len(content_critical)}")
    for row in content_critical:
        wanted_lines.append(f"  ⚠ S{row['season']:02d}E{row['episode']:02d} — {row['title']} — {'; '.join(row['critical_issues']) or 'content review required'}")
    if not missing_pairs and not content_incomplete and not content_critical:
        wanted_lines.append("  ✓ No replacement sources currently required by Kurina's content standard.")

    wanted_lines.extend([
        "",
        "NORMALISATION — NEEDS WORK",
        "────────────────────────────────────────",
        f"Episodes needing normalisation work: {len(norm_needed) + len(norm_review)}",
        f"Selection/safety ambiguity: {len(norm_review)}",
    ])
    for row in norm_review:
        issues = row.get("selection_issues", [])
        wanted_lines.append(f"  ⚠ S{row['season']:02d}E{row['episode']:02d} — {row['title']} — {'; '.join(issues) or 'human selection required'}")
    wanted_lines.append(f"Straightforward normalisation (no selection ambiguity): {len(norm_needed)}")
    for row in norm_needed:
        wanted_lines.append(f"  ◐ S{row['season']:02d}E{row['episode']:02d} — {row['title']}")

    wanted_lines.extend([
        "",
        "EXTRAS / OTHER MEDIA",
        "────────────────────────────────────────",
        f"Ignored recognised extras: {len(ignored_extra_files)}",
        f"Other unexpected/unidentified media files to review: {len(extra_review)}",
    ])
    for row in extra_review:
        path = Path(row.get("path") or "UNIDENTIFIED")
        wanted_lines.append(f"  ⚠ {path.name} — {'; '.join(row.get('issues', [])) or 'human review required'}")
    wanted.write_text("\n".join(wanted_lines) + "\n", encoding="utf-8")

    write_assessment_html(
        path=html_report, profile=profile, library_root=library_root, scope_type=scope_type,
        scope_season=scope_season, episode_rows=episode_rows, missing_pairs=missing_pairs,
        ignored_extra_files=ignored_extra_files, extra_review=extra_review, cache_desc=cache_desc,
        found_count=found_count, expected_count=(len(expected) if scope_type != "batch" else None),
        identity_inference_lines=episode_identity_inference_report_lines(episode_inference),
    )
    latest_html.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(html_report, latest_html)

    state_payload = {
        "schema_version": 4,
        "app_version": APP_VERSION,
        "series_name": series_name,
        "profile": profile["profile_name"],
        "library_path": str(library_root),
        "scope": ({"type": "season", "season": scope_season} if scope_type == "season" else {"type": scope_type}),
        "assessed_at": datetime.now().isoformat(timespec="seconds"),
        "metadata": cache_desc,
        "report_html": str(html_report),
        "technical_reports": {"health": str(report), "needs_attention": str(wanted)},
        "selection": [{"id": item.key, "source": str(item.source), "excluded": item.exclusion,
                       "issue": item.issue, "resolved": item.resolved,
                       "numbering": vars(item.plan.coordinate) if item.plan and item.plan.coordinate else None,
                       "tracks": item.plan.track_dispositions if item.plan else {}}
                      for item in selection.items.values()],
        "counts": {
            "expected_released": (len(expected) if scope_type != "batch" else None),
            "completeness_evaluated": scope_type != "batch",
            "episodes_found": found_count,
            "missing": len(missing_pairs),
            "content_complete": len(content_complete),
            "content_incomplete": len(content_incomplete),
            "content_critical": len(content_critical),
            "normalisation_compliant": len(norm_compliant),
            "normalisation_needed": len(norm_needed),
            "normalisation_review": len(norm_review),
            "ignored_extras": len(ignored_extra_files),
            "additional_review_files": len(extra_review),
            "future_excluded": len(future),
            "quality_pass": len(qc_pass),
            "quality_needs_work": len(qc_needs_work),
            "quality_critical": len(qc_critical),
        },
        "episode_status": current_status,
        "needs_attention": {
            "missing": [f"S{pair[0]:02d}E{pair[1]:02d}" for pair in missing_pairs],
            "incomplete": [f"S{r['season']:02d}E{r['episode']:02d}" for r in content_incomplete],
            "critical": [f"S{r['season']:02d}E{r['episode']:02d}" for r in content_critical],
            "normalisation_review": [f"S{r['season']:02d}E{r['episode']:02d}" for r in norm_review],
            "normalisation_needed": [f"S{r['season']:02d}E{r['episode']:02d}" for r in norm_needed],
            "quality_needs_work": [f"S{r['season']:02d}E{r['episode']:02d}" for r in qc_needs_work],
            "quality_critical": [f"S{r['season']:02d}E{r['episode']:02d}" for r in qc_critical],
        },
    }
    state_path = save_assessment_state(script_dir, profile, library_root, state_payload, scope_key)

    print("\n" + "-" * 74)
    print("Existing-library assessment complete — the assessment itself made no changes.")
    if scope_type == "batch":
        print(cyan(f"SELECTED BATCH — {found_count} identified episode(s); series completeness not evaluated"))
    else:
        scope_word = f"SEASON {scope_season:02d}" if scope_type == "season" and scope_season is not None else "SERIES"
        completeness_text = f"{scope_word} {'COMPLETE' if series_complete else 'INCOMPLETE'} — {found_count}/{len(expected)} released episodes found | MISSING {len(missing_pairs)}"
        print(green(completeness_text) if series_complete else orange(completeness_text))
    print("QUALITY CONTROL: " + green(f"{len(qc_pass)} PASS") + " / " + orange(f"{len(qc_needs_work)} NEEDS WORK") + " / " + red(f"{len(qc_critical)} CRITICAL"))
    print(f"CONTENT: {len(content_complete)} COMPLETE / {len(content_incomplete)} MISSING PREFERRED / {len(content_critical)} CRITICAL")
    print(f"NORMALISATION: {len(norm_compliant)} COMPLIANT / {len(norm_needed) + len(norm_review)} NEEDS WORK ({len(norm_needed)} straightforward / {len(norm_review)} selection ambiguity)")
    if ignored_extra_files:
        print(f"EXTRAS IGNORED: {len(ignored_extra_files)} media file(s) in {len(ignored_extra_dirs)} recognised extras folder(s)")
    if extra_review:
        print(red(f"OTHER UNEXPECTED/UNIDENTIFIED MEDIA FILES TO REVIEW: {len(extra_review)}"))
    if future:
        print(f"Future/unreleased episodes excluded from MISSING: {len(future)}")
    if changes:
        print(f"Changes since previous assessment: {len(changes)}")
    print(f"Assessment report: {html_report}")
    print(f"Technical diagnostics: {technical_dir}")
    print(f"Persistent local state: {state_path}")
    print("-" * 74)
    # v0.5 records assessment history as data; HTML/text are views of that state.
    try:
        from kurina.storage.database import default_database
        default_database().record_assessment(
            session_id=os.environ.get("KURINA_SESSION_ID"), provider_series_id=_series_id_from_profile(profile),
            target_path=str(library_root), scope_type=scope_type, scope_season=scope_season,
            report_path=str(html_report), pass_count=len(qc_pass), needs_work_count=len(qc_needs_work),
            critical_count=len(qc_critical), missing_count=len(missing_pairs),
            payload={"episode_order": selected_episode_order(profile), "state_path": str(state_path)},
        )
    except Exception:
        pass
    if norm_review or norm_needed or content_critical or qc_critical or extra_review:
        status = "review_required"
    elif missing_pairs:
        status = "partial"
    else:
        status = "success_with_limitations" if content_incomplete else "success"
    selection.outcome = RunOutcome(status, report=str(report))
    with report.open("a", encoding="utf-8") as handle:
        handle.write(f"\nAssessment verdict: {selection.outcome.verdict}\n")
    print(f"Assessment verdict: {selection.outcome.verdict}")
    if not post_actions:
        return selection.outcome
    return assessment_post_actions(
        script_dir=script_dir, profile=profile, library_root=library_root, network=network,
        episode_rows=episode_rows, missing_pairs=missing_pairs, extra_review=extra_review,
        report=html_report, mkvmerge=mkvmerge, scope_choice=resolved_scope_choice, titles=titles, selection=selection,
    )


def _language_from_display(value: str) -> Optional[str]:
    target = normalise_text(value)
    for code, display in LANG_DISPLAY.items():
        if normalise_text(display) == target:
            return code
    return canonical_language_value(value) or None


def ambiguity_role(label: str) -> Optional[str]:
    if label.endswith(" audio"):
        lang = _language_from_display(label[:-6])
        return f"audio:{lang}" if lang else None
    m = re.fullmatch(r"full (.+) subtitles", label)
    if m:
        lang = _language_from_display(m.group(1))
        return f"sub_full:{lang}" if lang else None
    m = re.fullmatch(r"forced/signs (.+) subtitles", label)
    if m:
        lang = _language_from_display(m.group(1))
        return f"sub_forced:{lang}" if lang else None
    return None


def subtitle_source_family_key_from_name(name: str) -> str:
    """Normalise a subtitle source label into a stable editorial family key."""
    text = normalise_text(name)
    text = re.sub(r"\bv(?:er(?:sion)?)?\s*\d+(?:\.\d+)*\b", " ", text)
    text = re.sub(r"\b(?:full|subtitle|subtitles|forced|signs?|songs?)\b", " ", text)
    text = re.sub(r"\b(?:francais|french|english|anglais|japanese|japonais|espanol|spanish|italian|italiano|portuguese|portugues)\b", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return SPACE_RE.sub(" ", text).strip() or normalise_text(name)


def subtitle_source_family_key(track: Track) -> str:
    """Stable-enough semantic key for subtitle source lineage.

    Track IDs are file-local and release version suffixes often change while the
    underlying source (e.g. lost108, ADN, DSNP) remains the same.
    """
    return subtitle_source_family_key_from_name(track.name)


def subtitle_source_variant_lineage_key_from_name(name: str) -> str:
    key = subtitle_source_family_key_from_name(name)
    text = re.sub(
        r"\b(?:modif(?:ied|ication)?|modified|restyled|styled|style|edit(?:ed)?|fixed|fix)\b",
        " ",
        key,
    )
    text = SPACE_RE.sub(" ", text).strip()
    return text or key


def subtitle_source_variant_lineage_key(track: Track) -> str:
    """Collapse cosmetic/edit variants onto one subtitle source lineage.

    Example: ``lost108`` and ``lost108 + modif`` are two variants of the same
    editorial source lineage.  This lets a baseline review surface a meaningful
    user choice even when the variants occur in different episodes and never
    appear side-by-side inside one file.
    """
    return subtitle_source_variant_lineage_key_from_name(track.name)


def _subtitle_variant_policy_key(role: str, lineage_key: str) -> str:
    safe_lineage = re.sub(r"[^a-z0-9]+", "_", normalise_text(lineage_key)).strip("_") or "source"
    return f"track_variant_policy:{role}:{safe_lineage}"


def _load_subtitle_variant_policies(profile: dict, role: str) -> List[dict]:
    if not role.startswith("sub_"):
        return []
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return []
        from kurina.storage import default_database
        result = []
        prefix = f"track_variant_policy:{role}:"
        for item in default_database().user_decisions_for_series(int(sid)):
            if not str(item.get("decision_key") or "").startswith(prefix):
                continue
            value = item.get("value")
            if isinstance(value, dict):
                result.append(value)
        return result
    except Exception:
        return []


def _save_subtitle_variant_policy(
    profile: dict, role: str, lineage_key: str, preferred_track: Optional[Track] = None, *,
    preferred_family_key: str = "", label: str = "", strict: bool
) -> None:
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return
        from kurina.storage import default_database
        family_key = preferred_family_key or (subtitle_source_family_key(preferred_track) if preferred_track else "")
        display = label or ((preferred_track.name or family_key) if preferred_track else family_key)
        if not family_key:
            return
        default_database().set_user_decision(
            int(sid),
            _subtitle_variant_policy_key(role, lineage_key),
            {
                "role": role,
                "lineage_key": lineage_key,
                "preferred_family_key": family_key,
                "label": display,
                "strict": bool(strict),
            },
        )
    except Exception:
        pass


def _clear_subtitle_variant_policy(profile: dict, role: str, lineage_key: str) -> None:
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return
        from kurina.storage import default_database
        default_database().clear_user_decision(int(sid), _subtitle_variant_policy_key(role, lineage_key))
    except Exception:
        pass


def _apply_variant_policies_to_subtitle_candidates(
    candidates: List[Track], profile: dict, role: str, plan: EpisodePlan
) -> List[Track]:
    """Apply explicit per-series subtitle variant policy before heuristic ranking.

    A strict policy is a safety rule, not a score.  If a forbidden fallback is
    the only candidate from that lineage, the episode becomes REVIEW instead of
    silently accepting a track the user explicitly rejected.
    """
    if not candidates:
        return candidates
    policies = _load_subtitle_variant_policies(profile, role)
    if not policies:
        return candidates
    result = list(candidates)
    for policy in policies:
        lineage = str(policy.get("lineage_key") or "")
        preferred = str(policy.get("preferred_family_key") or "")
        if not lineage or not preferred:
            continue
        lineage_candidates = [t for t in result if subtitle_source_variant_lineage_key(t) == lineage]
        if not lineage_candidates:
            continue
        shapes = {(_claim(plan, t).region, _claim(plan, t).role) for t in lineage_candidates}
        if len(shapes) > 1:
            if policy.get("strict"):
                plan.reviews.append(f"Conflicting variants for strict {role} policy. Review series preferences.")
            continue
        preferred_matches = [t for t in lineage_candidates if subtitle_source_family_key(t) == preferred]
        if preferred_matches:
            # Preserve unrelated source lineages while collapsing this lineage to
            # the explicit preferred variant.
            result = [t for t in result if subtitle_source_variant_lineage_key(t) != lineage] + preferred_matches
            if len(preferred_matches) == 1:
                plan.info.append(
                    f"Using remembered {role} subtitle variant: {preferred_matches[0].name or 'track '+str(preferred_matches[0].id)}"
                )
            continue
        if bool(policy.get("strict")):
            labels = ", ".join(t.name or f"track {t.id}" for t in lineage_candidates)
            message = (
                f"Preferred subtitle variant {policy.get('label') or preferred} is unavailable for {role}; "
                f"available same-lineage variant(s): {labels}"
            )
            if message not in plan.reviews:
                plan.reviews.append(message)
            result = [t for t in result if subtitle_source_variant_lineage_key(t) != lineage]
    return result


def _load_role_source_preference(profile: dict, role: str) -> Optional[dict]:
    if not role.startswith("sub_"):
        return None
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return None
        from kurina.storage import default_database
        value = default_database().get_user_decision(int(sid), f"track_source_family:{role}")
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def _save_role_source_preference(profile: dict, role: str, track: Track) -> None:
    if not role.startswith("sub_"):
        return
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return
        from kurina.storage import default_database
        default_database().set_user_decision(int(sid), f"track_source_family:{role}", {
            "family_key": subtitle_source_family_key(track),
            "label": track.name or f"track {track.id}",
        })
    except Exception:
        pass


def _apply_saved_subtitle_preference(candidates: List[Track], profile: dict, role: str, plan: EpisodePlan) -> List[Track]:
    # Explicit variant policies apply even when only one candidate exists.  A
    # strict user choice must be able to reject a known-bad fallback instead of
    # being bypassed merely because Kurina sees no same-file ambiguity.
    candidates = _apply_variant_policies_to_subtitle_candidates(candidates, profile, role, plan)
    if not candidates or plan.track_identities:
        return candidates
    saved = _load_role_source_preference(profile, role)
    if (not saved or len(candidates) < 2 or saved.get("signature")
            or len({semantic.language_claim(t, LANG_ALIASES)[:2] for t in candidates}) > 1
            or any(t.forced or t.hearing_impaired for t in candidates)):
        return candidates
    wanted = str(saved.get("family_key") or "")
    matches = [t for t in candidates if subtitle_source_family_key(t) == wanted]
    if len(matches) == 1:
        plan.info.append(f"Using remembered {role} source preference: {matches[0].name or 'track '+str(matches[0].id)}")
        return matches
    return candidates


def _apply_subtitle_family_to_pending_ambiguities(plans: List[EpisodePlan], role: str, family_key: str) -> int:
    applied = 0
    for plan in plans:
        for ambiguity in list(plan.ambiguities):
            if ambiguity_role(str(ambiguity.get("label") or "")) != role:
                continue
            candidates = _ambiguity_candidates(plan, ambiguity)
            matches = [t for t in candidates if subtitle_source_family_key(t) == family_key]
            if len(matches) != 1:
                continue
            idx = candidates.index(matches[0])
            if apply_ambiguity_choice(plan, ambiguity, idx, False):
                applied += 1
    return applied


def _ambiguity_candidates(plan: EpisodePlan, ambiguity: dict) -> List[Track]:
    tracks = {t.id: t for t in tracks_from_json(plan.source_json or {})}
    return [tracks[i] for i in ambiguity.get("candidate_ids", []) if i in tracks]


def _subtitle_role_label(role: str) -> str:
    kind, _, lang = role.partition(":")
    language = LANG_DISPLAY.get(lang, lang or "Unknown")
    if kind == "sub_full":
        return f"full {language} subtitles"
    if kind == "sub_forced":
        return f"{language} signs/forced subtitles"
    return role


def _subtitle_tracks_for_role_review(plan: EpisodePlan, role: str) -> List[Track]:
    """Return every currently plausible track for one subtitle role.

    In baseline mode a same-file competition is represented as an ambiguity; a
    unique role remains in ``plan.roles``.  Looking at both gives Kurina batch
    visibility over source variants that occur in different episodes.
    """
    tracks: List[Track] = []
    if any(d.role == role for d in plan.decisions):
        return []
    chosen = plan.roles.get(role)
    if isinstance(chosen, Track):
        tracks.append(chosen)
    for ambiguity in plan.ambiguities:
        if ambiguity_role(str(ambiguity.get("label") or "")) == role:
            tracks.extend(_ambiguity_candidates(plan, ambiguity))
    return dedupe_tracks(tracks)


def subtitle_variant_lineage_stats(plans: List[EpisodePlan], role: str, profile: Optional[dict] = None) -> List[dict]:
    """Summarise variants of the same subtitle source lineage across a batch.

    When a profile already knows named variants of an *observed* lineage, include
    them with zero current-batch coverage.  This is important for a baseline
    refresh: selecting only Bleach's early episodes (which contain ``lost108``)
    must still let the user declare that the later ``lost108 + modif`` variant is
    not an acceptable fallback.  Profile knowledge is exposed as a choice only;
    it never becomes a user preference until the user confirms it.
    """
    lineages: Dict[str, Dict[str, dict]] = {}
    for plan in plans:
        seen: set[tuple[str, str]] = set()
        for track in _subtitle_tracks_for_role_review(plan, role):
            lineage = subtitle_source_variant_lineage_key(track)
            family = subtitle_source_family_key(track)
            token = (lineage, family)
            if token in seen:
                continue
            seen.add(token)
            family_map = lineages.setdefault(lineage, {})
            row = family_map.setdefault(family, {
                "family_key": family,
                "lineage_key": lineage,
                "label": track.name or family,
                "coverage": 0,
                "example": track,
            })
            row["coverage"] += 1
            label = track.name or family
            if len(label) < len(str(row.get("label") or "")):
                row["label"] = label
                row["example"] = track

    # Enrich only lineages that are actually present in the inspected batch.
    # A historical/profile hint can reveal a known sibling variant, but cannot
    # invent a new source lineage or silently select anything.
    if profile and role.startswith("sub_"):
        _kind, _, lang = role.partition(":")
        observed_lineages = set(lineages)
        for rule in profile.get("subtitle_name_rules", {}).get(lang, []):
            label = str(rule.get("contains") or "").strip()
            if not label:
                continue
            family = subtitle_source_family_key_from_name(label)
            lineage = subtitle_source_variant_lineage_key_from_name(label)
            if lineage not in observed_lineages:
                continue
            family_map = lineages.setdefault(lineage, {})
            if family in family_map:
                continue
            family_map[family] = {
                "family_key": family,
                "lineage_key": lineage,
                "label": label,
                "coverage": 0,
                "example": None,
                "known_from_profile": True,
            }
    groups: List[dict] = []
    for lineage, family_map in lineages.items():
        variants = list(family_map.values())
        if len(variants) < 2:
            continue
        variants.sort(key=lambda row: (-int(row["coverage"]), len(str(row["label"])), str(row["label"]).lower()))
        groups.append({"lineage_key": lineage, "variants": variants})
    groups.sort(key=lambda row: row["lineage_key"])
    return groups


def _remove_role_ambiguity_for_plan(plan: EpisodePlan, role: str) -> None:
    for ambiguity in list(plan.ambiguities):
        if ambiguity_role(str(ambiguity.get("label") or "")) != role:
            continue
        message = str(ambiguity.get("message") or "")
        if message in plan.reviews:
            plan.reviews.remove(message)
        plan.ambiguities.remove(ambiguity)


def apply_subtitle_variant_policy_to_plans(
    plans: List[EpisodePlan], role: str, lineage_key: str, preferred_family_key: str, *, strict: bool
) -> Tuple[int, int]:
    """Apply one explicit subtitle-variant decision across an inspected batch.

    Returns ``(preferred_applied, strict_exceptions)``.  Strict exceptions are
    deliberately blocked rather than silently substituting a variant the user
    has just rejected.
    """
    applied = 0
    blocked = 0
    for plan in plans:
        candidates = [
            t for t in _subtitle_tracks_for_role_review(plan, role)
            if subtitle_source_variant_lineage_key(t) == lineage_key
        ]
        if not candidates:
            continue
        preferred = [t for t in candidates if subtitle_source_family_key(t) == preferred_family_key]
        if len(preferred) == 1:
            chosen = preferred[0]
            # Resolve a structured same-role ambiguity if present.
            resolved = False
            for ambiguity in list(plan.ambiguities):
                if ambiguity_role(str(ambiguity.get("label") or "")) != role:
                    continue
                amb_candidates = _ambiguity_candidates(plan, ambiguity)
                if chosen in amb_candidates:
                    apply_ambiguity_choice(plan, ambiguity, amb_candidates.index(chosen), False)
                    resolved = True
                    break
            if not resolved:
                plan.roles[role] = chosen
            plan.info.append(f"Series source-variant choice for {_subtitle_role_label(role)}: {chosen.name or preferred_family_key}")
            applied += 1
            continue
        if strict:
            # Only non-preferred variants from this lineage are available.  Do
            # not let the generic ambiguity resolver override the user's strict
            # policy later in the same pre-flight.
            _remove_role_ambiguity_for_plan(plan, role)
            current = plan.roles.get(role)
            if isinstance(current, Track) and subtitle_source_variant_lineage_key(current) == lineage_key:
                plan.roles.pop(role, None)
            labels = ", ".join(t.name or f"track {t.id}" for t in candidates)
            message = (
                f"Preferred {_subtitle_role_label(role)} variant is unavailable; "
                f"same-lineage fallback withheld by user policy ({labels})"
            )
            if message not in plan.reviews:
                plan.reviews.append(message)
            blocked += 1
    return applied, blocked


def review_subtitle_source_variants(plans: List[EpisodePlan], profile: dict) -> bool:
    """Ask once about source variants that only become visible across a batch.

    This closes the Bleach/lost108 gap where ``lost108`` and ``lost108 + modif``
    occurred in different episodes.  There was no same-file ambiguity, so older
    Kurina builds could not ask even during an explicit re-confirmation.
    """
    roles: List[str] = []
    for plan in plans:
        for role in plan.roles:
            if role.startswith("sub_") and role not in roles:
                roles.append(role)
        for ambiguity in plan.ambiguities:
            role = ambiguity_role(str(ambiguity.get("label") or ""))
            if role and role.startswith("sub_") and role not in roles:
                roles.append(role)

    completed = True
    for role in roles:
        if len({(_claim(p, t).region, _claim(p, t).role)
                for p in plans for t in _subtitle_tracks_for_role_review(p, role)}) > 1:
            continue
        for group in subtitle_variant_lineage_stats(plans, role, profile):
            variants = group["variants"]
            lineage = str(group["lineage_key"] or "source")
            print("\n" + "=" * 74)
            print(" PRE-FLIGHT — SUBTITLE SOURCE VARIANTS")
            print("=" * 74)
            print(f"Kurina found multiple variants of the same source lineage for {_subtitle_role_label(role)}.")
            print("These variants do not need to occur in the same episode to matter as a series preference.")
            print(f"\nSource lineage: {lineage}")
            for idx, row in enumerate(variants, start=1):
                print(f"  {idx} — {row['label']} · " + (f"present in {row['coverage']} episode(s)" if row["coverage"] else "known series/profile variant · not present in this selected batch"))
            no_pref = len(variants) + 1
            print(f"  {no_pref} — No variant preference; any compatible variant is acceptable")
            print("  0 — Leave unresolved / cancel this preparation")
            raw = input("\nWhich variant do you prefer? ").strip()
            try:
                number = int(raw)
            except ValueError:
                number = 0
            if number == no_pref:
                _clear_subtitle_variant_policy(profile, role, lineage)
                print(green("✓ No variant preference saved for this source lineage."))
                continue
            if not (1 <= number <= len(variants)):
                message = f"Subtitle source-variant review left unresolved for {_subtitle_role_label(role)} ({lineage})"
                if plans and message not in plans[0].reviews:
                    plans[0].reviews.append(message)
                completed = False
                continue
            selected = variants[number - 1]
            print("\nWhen that preferred variant is unavailable in an episode:")
            print("  1 — Stop / review that episode rather than silently use another variant")
            print("  2 — Allow another compatible variant of the same source lineage")
            fallback = input("Choose [1]: ").strip() or "1"
            strict = fallback != "2"
            preferred_track = selected.get("example")
            _save_subtitle_variant_policy(
                profile, role, lineage, preferred_track,
                preferred_family_key=str(selected["family_key"]),
                label=str(selected["label"]),
                strict=strict,
            )
            applied, blocked = apply_subtitle_variant_policy_to_plans(
                plans, role, lineage, str(selected["family_key"]), strict=strict
            )
            suffix = "strict" if strict else "fallback allowed"
            print(green(f"✓ Remembered {selected['label']} for {_subtitle_role_label(role)} ({suffix})."))
            print(green(f"✓ Applied preferred variant to {applied} episode(s)."))
            if blocked:
                print(orange(
                    f"◐ {blocked} episode(s) do not contain the preferred variant and are blocked for review "
                    "instead of silently using the rejected fallback."
                ))
    return completed


def _claim(plan, track):
    return plan.track_identities.get(track.id) or _describe_track(track, plan, {})


def ambiguity_signature(plan: EpisodePlan, ambiguity: dict) -> tuple:
    candidates = _ambiguity_candidates(plan, ambiguity)
    claims = [_claim(plan, t) for t in candidates]
    keys = [i.scope_signature for i in claims]
    if ambiguity.get("unresolved") or len(set(keys)) != len(keys):
        keys = [i.signature for i in claims]
    return ambiguity["label"], tuple(sorted(keys))


def apply_ambiguity_choice(plan: EpisodePlan, ambiguity: dict, choice_index: Optional[int], keep_both: bool) -> bool:
    role = ambiguity_role(str(ambiguity.get("label") or ""))
    candidates = _ambiguity_candidates(plan, ambiguity)
    if not role or not candidates:
        return False
    if not keep_both and (choice_index is None or not 0 <= choice_index < len(candidates)):
        return False
    # Clear any earlier role/alternate from this ambiguity family.
    for key in list(plan.roles):
        if key == role or key.startswith(role + "#alt"):
            plan.roles.pop(key, None)
    candidate_ids = {t.id for t in candidates}
    plan.drop_tracks = [t for t in plan.drop_tracks if t.id not in candidate_ids]

    if keep_both:
        selected = candidates
        plan.roles[role] = selected[0]
        for idx, track in enumerate(selected[1:], start=1):
            plan.roles[f"{role}#alt{idx}"] = track
        plan.info.append(f"User resolved ambiguity by explicitly keeping all {len(selected)} candidates for {ambiguity['label']}")
    else:
        chosen = candidates[choice_index]
        plan.roles[role] = chosen
        for track in candidates:
            if track.id != chosen.id:
                plan.drop_tracks.append(track)
                plan.excluded_ids.add(track.id)
                plan.exclusion_reasons[track.id] = f"user selected track {chosen.id}"
        plan.info.append(f"User resolved ambiguity: {ambiguity['label']} → {chosen.name or f'track {chosen.id}'}")

    message = str(ambiguity.get("message") or "")
    if message in plan.reviews:
        plan.reviews.remove(message)
    if ambiguity in plan.ambiguities:
        plan.ambiguities.remove(ambiguity)
    plan.drop_tracks = dedupe_tracks(plan.drop_tracks)
    return True


def _track_properties(track: Track) -> dict:
    raw = track.raw if isinstance(track.raw, dict) else {}
    props = raw.get("properties", {})
    return props if isinstance(props, dict) else {}


def _positive_int(value: Any) -> Optional[int]:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _format_sample_rate(value: Any) -> Optional[str]:
    try:
        hz = float(value)
    except (TypeError, ValueError):
        return None
    if hz <= 0:
        return None
    khz = hz / 1000.0
    if abs(khz - round(khz)) < 0.001:
        return f"{int(round(khz))} kHz"
    return f"{khz:.1f} kHz"


def _format_bitrate(value: Any) -> Optional[str]:
    try:
        bps = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if bps <= 0:
        return None
    kbps = bps / 1000.0
    if kbps >= 1000:
        return f"{kbps / 1000.0:.2f} Mb/s"
    return f"{int(round(kbps))} kb/s"


def _track_uid(track: Track) -> Optional[str]:
    props = _track_properties(track)
    value = props.get("uid") or props.get("track_uid")
    if value in (None, ""):
        return None
    return str(value)


def _track_static_summary(track: Track) -> str:
    """Compact technical identity available directly from mkvmerge -J."""
    props = _track_properties(track)
    parts: List[str] = []
    codec = str(track.codec or props.get("codec_id") or props.get("codec_name") or "").strip()
    if codec:
        parts.append(codec)
    if track.channels:
        parts.append(f"{track.channels}ch")
    sample_rate = _format_sample_rate(props.get("audio_sampling_frequency"))
    if sample_rate:
        parts.append(sample_rate)
    bit_depth = _positive_int(props.get("audio_bits_per_sample"))
    if bit_depth:
        parts.append(f"{bit_depth}-bit")
    uid = _track_uid(track)
    if uid:
        parts.append(f"UID {uid}")
    if track.default:
        parts.append("default")
    if track.forced:
        parts.append("forced")
    return " · ".join(parts) or "technical metadata unavailable"


_FFPROBE_STREAM_CACHE: Dict[Tuple[str, int, int], Optional[List[dict]]] = {}


def find_ffprobe() -> Optional[str]:
    """Return ffprobe when available without making it a hard dependency."""
    from_path = shutil.which("ffprobe")
    if from_path:
        return from_path
    for candidate in [
        "/opt/homebrew/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        "/usr/bin/ffprobe",
    ]:
        if Path(candidate).exists():
            return candidate
    return None


def _ffprobe_streams(path: Path) -> Optional[List[dict]]:
    ffprobe = find_ffprobe()
    if not ffprobe:
        return None
    try:
        st = path.stat()
        key = (str(path.resolve()), int(st.st_size), int(st.st_mtime_ns))
    except OSError:
        key = (str(path), 0, 0)
    if key in _FFPROBE_STREAM_CACHE:
        return _FFPROBE_STREAM_CACHE[key]
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=20, check=False,
        )
        if proc.returncode != 0:
            _FFPROBE_STREAM_CACHE[key] = None
            return None
        data = json.loads(proc.stdout or "{}")
        streams = data.get("streams", [])
        result = [row for row in streams if isinstance(row, dict)] if isinstance(streams, list) else []
        _FFPROBE_STREAM_CACHE[key] = result
        return result
    except Exception:
        _FFPROBE_STREAM_CACHE[key] = None
        return None


def _normalised_stream_type(value: str) -> str:
    value = str(value or "").lower()
    return "subtitles" if value == "subtitle" else value


def _ffprobe_stream_for_track(plan: EpisodePlan, track: Track) -> Optional[dict]:
    streams = _ffprobe_streams(plan.source)
    if not streams:
        return None
    direct = next((row for row in streams if row.get("index") == track.id), None)
    if direct and _normalised_stream_type(str(direct.get("codec_type") or "")) == track.type:
        return direct
    source_tracks = [t for t in tracks_from_json(plan.source_json or {}) if t.type == track.type]
    try:
        ordinal = next(i for i, t in enumerate(source_tracks) if t.id == track.id)
    except StopIteration:
        return None
    same_type = [row for row in streams if _normalised_stream_type(str(row.get("codec_type") or "")) == track.type]
    return same_type[ordinal] if ordinal < len(same_type) else None


def _stream_tags(stream: Optional[dict]) -> dict:
    if not isinstance(stream, dict):
        return {}
    tags = stream.get("tags", {})
    return tags if isinstance(tags, dict) else {}


def _casefold_tag(tags: dict, *names: str) -> Optional[str]:
    wanted = {name.casefold() for name in names}
    for key, value in tags.items():
        if str(key).casefold() in wanted and value not in (None, ""):
            return str(value)
    return None


def _ffprobe_bitrate(stream: Optional[dict]) -> Optional[str]:
    if not isinstance(stream, dict):
        return None
    direct = _format_bitrate(stream.get("bit_rate"))
    if direct:
        return direct
    tags = _stream_tags(stream)
    return _format_bitrate(_casefold_tag(tags, "BPS", "BPS-eng", "BPS_ENG"))


def _ffprobe_extra_metadata(stream: Optional[dict], track: Track) -> List[str]:
    """Expose human-authored labels that can distinguish same-name tracks."""
    tags = _stream_tags(stream)
    if not tags:
        return []
    extras: List[str] = []
    current_name = normalise_text(track.name)
    title = _casefold_tag(tags, "title")
    if title and normalise_text(title) != current_name:
        extras.append(f"alternate title: {title}")
    useful_keys = {
        "handler_name": "handler",
        "source": "source",
        "original_source": "original source",
        "original_source_medium": "original medium",
        "comment": "comment",
        "description": "description",
        "service_name": "service",
        "vendor_id": "vendor",
    }
    seen_values = {normalise_text(track.name), normalise_text(title or "")}
    for key, label in useful_keys.items():
        value = _casefold_tag(tags, key)
        if not value:
            continue
        norm = normalise_text(value)
        if not norm or norm in seen_values:
            continue
        seen_values.add(norm)
        extras.append(f"{label}: {value}")
    return extras[:4]


def _candidate_technical_parts(plan: Optional[EpisodePlan], track: Track) -> Tuple[List[str], List[str]]:
    props = _track_properties(track)
    stream = _ffprobe_stream_for_track(plan, track) if plan is not None else None
    parts: List[str] = []
    codec = ""
    if isinstance(stream, dict):
        codec = str(stream.get("codec_name") or stream.get("codec_long_name") or "").strip()
        profile = str(stream.get("profile") or "").strip()
        if codec and profile and profile.casefold() not in codec.casefold():
            codec = f"{codec} ({profile})"
    if not codec:
        codec = str(track.codec or props.get("codec_id") or props.get("codec_name") or "").strip()
    if codec:
        parts.append(codec)

    channels = _positive_int(stream.get("channels")) if isinstance(stream, dict) else None
    channels = channels or track.channels
    layout = str(stream.get("channel_layout") or "").strip() if isinstance(stream, dict) else ""
    if channels:
        parts.append(f"{channels}ch" + (f" ({layout})" if layout else ""))

    sample_rate = _format_sample_rate(stream.get("sample_rate")) if isinstance(stream, dict) else None
    sample_rate = sample_rate or _format_sample_rate(props.get("audio_sampling_frequency"))
    if sample_rate:
        parts.append(sample_rate)

    bit_depth = None
    if isinstance(stream, dict):
        bit_depth = _positive_int(stream.get("bits_per_raw_sample")) or _positive_int(stream.get("bits_per_sample"))
    bit_depth = bit_depth or _positive_int(props.get("audio_bits_per_sample"))
    if bit_depth:
        parts.append(f"{bit_depth}-bit")

    bitrate = _ffprobe_bitrate(stream)
    if bitrate:
        parts.append(bitrate)

    flags: List[str] = []
    if track.default:
        flags.append("default")
    if track.forced:
        flags.append("forced")
    if track.commentary:
        flags.append("commentary")
    if track.visual_impaired:
        flags.append("audio description")
    if flags:
        parts.append("/".join(flags))
    return parts, _ffprobe_extra_metadata(stream, track)


def _print_candidate(track: Track, idx: int, plan: Optional[EpisodePlan] = None) -> None:
    lang = LANG_DISPLAY.get(track_language(track), track_language(track) or "Unknown language")
    print(f"      {idx} — Track {track.id}: {track.name or '(unnamed)'}")
    print(f"          Language: {lang}")
    technical, extras = _candidate_technical_parts(plan, track)
    label = "Subtitle" if track.type == "subtitles" else "Audio"
    print(f"          {label}: " + (" · ".join(technical) if technical else "technical metadata unavailable"))
    uid = _track_uid(track)
    if uid:
        print(f"          Track UID: {uid}")
    for extra in extras:
        print(f"          Metadata: {extra}")


def audio_source_family_key(track: Track) -> Optional[str]:
    """Return a semantic *lineage* key for an audio source family.

    A family describes the editorial source the user is choosing (for example
    ``Original FUNi Dub`` or ``FUNi Remastered Dub``).  Chronological labels,
    contributor tags and delivery details describe *variants* of that family
    and must not fragment one coherent source across a batch.
    """
    raw = str(track.name or "").strip()
    if not raw:
        return None
    text = re.sub(r"\[[^\]]*\]", " ", raw)
    text = normalise_text(text)
    text = re.sub(r"\bfunimation\b", "funi", text)
    text = re.sub(r"\bremastered\b|\bremastering\b", "remaster", text)
    text = re.sub(r"\bhi[ -]?fi\b", " ", text)
    # Years commonly describe successive masters/encodes within one lineage.
    # Preserve Original vs Remastered, but do not let 2009 vs 2010 split the
    # same FUNi Remastered family.
    text = re.sub(r"\b(?:19|20)\d{2}\b", " ", text)
    # Technical delivery details are useful variant evidence, not family identity.
    text = re.sub(r"\b(?:mono|stereo|lossless)\b", " ", text)
    text = re.sub(r"\b\d(?:\.\d)?\s*ch\b|\b\d\.\d\b", " ", text)
    text = re.sub(r"\b(?:flac|aac|opus|vorbis|pcm|lpcm|truehd|dts(?:-hd)?(?: ma)?|e-?ac-?3|ac-?3)\b", " ", text)
    text = re.sub(r"\b\d{2,4}\s*(?:kbps|khz|hz)\b", " ", text)
    text = re.sub(r"\b(?:english|eng|japanese|jpn|french|francais|spanish|espanol|italian|italiano|portuguese|portugues)\b", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = SPACE_RE.sub(" ", text).strip()
    if not text:
        return None
    generic = {"audio", "dub", "track", "default", "main", "original audio"}
    if text in generic or len(text.split()) < 2:
        return None
    return text


def audio_source_variant_display(track: Track) -> str:
    """Human-facing concrete variant name with contributor/codec suffix noise removed."""
    value = str(track.name or "(unnamed)").strip()
    value = re.sub(r"\s*\[[^\]]*\]\s*", " ", value)
    value = re.sub(
        r"\s*-\s*(?:FLAC|AAC|OPUS|VORBIS|PCM|LPCM|TRUEHD|DTS(?:-HD)?(?: MA)?|E-?AC-?3|AC-?3)\s*$",
        "",
        value,
        flags=re.IGNORECASE,
    )
    return SPACE_RE.sub(" ", value).strip(" -") or "(unnamed)"


def audio_source_family_display(track: Track) -> str:
    """Human-facing semantic family label, excluding year/technical variant details."""
    value = audio_source_variant_display(track)
    value = re.sub(r"\b(?:19|20)\d{2}\b", " ", value)
    value = re.sub(r"\bhi[ -]?fi\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d(?:\.\d)?\s*ch\b|\b\d\.\d\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b(?:mono|stereo|lossless)\b", " ", value, flags=re.IGNORECASE)
    value = SPACE_RE.sub(" ", value).strip(" -")
    return value or audio_source_variant_display(track)


def _audio_source_preference_key(role: str) -> str:
    return f"audio_source_family:{role}"


def _load_saved_audio_source_preference(profile: dict, role: str) -> Optional[dict]:
    sid = _series_id_from_profile(profile)
    if sid is None:
        return None
    try:
        from kurina.storage.database import default_database
        value = default_database().get_user_decision(sid, _audio_source_preference_key(role))
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def _save_audio_source_preference(profile: dict, role: str, family: dict) -> None:
    sid = _series_id_from_profile(profile)
    if sid is None:
        return
    try:
        from kurina.storage.database import default_database
        default_database().set_user_decision(
            sid,
            _audio_source_preference_key(role),
            {"family_key": str(family.get("key") or ""), "label": str(family.get("label") or "")},
        )
    except Exception:
        pass

def _normal_audio_tracks_for_role(plan: EpisodePlan, role: str) -> List[Track]:
    if not role.startswith("audio:"):
        return []
    lang = role.split(":", 1)[1]
    return [
        t for t in tracks_from_json(plan.source_json or {})
        if t.type == "audio" and track_language(t) == lang and not t.commentary and not t.visual_impaired
    ]


def _role_ambiguities(plans: List[EpisodePlan], role: str) -> List[Tuple[EpisodePlan, dict]]:
    result: List[Tuple[EpisodePlan, dict]] = []
    for plan in plans:
        for ambiguity in list(plan.ambiguities):
            if ambiguity_role(str(ambiguity.get("label") or "")) == role:
                result.append((plan, ambiguity))
    return result


def audio_source_family_stats(plans: List[EpisodePlan], role: str) -> Tuple[int, List[dict]]:
    """Analyse semantic audio source families and their concrete variants across a batch."""
    occurrences = _role_ambiguities(plans, role)
    candidate_keys: set[str] = set()
    for plan, ambiguity in occurrences:
        for track in _ambiguity_candidates(plan, ambiguity):
            key = audio_source_family_key(track)
            if key:
                candidate_keys.add(key)
    total = len([p for p in plans if p.source_json is not None]) or len(plans)
    if not candidate_keys or total <= 0:
        return total, []

    stats: Dict[str, dict] = {
        key: {"key": key, "coverage": 0, "tracks": [], "family_labels": [], "variants": {}}
        for key in candidate_keys
    }
    for plan_index, plan in enumerate(plans):
        seen_in_episode: set[str] = set()
        variants_seen: set[Tuple[str, str]] = set()
        for track in _normal_audio_tracks_for_role(plan, role):
            key = audio_source_family_key(track)
            if not key or key not in stats:
                continue
            stats[key]["tracks"].append(track)
            stats[key]["family_labels"].append(audio_source_family_display(track))
            seen_in_episode.add(key)
            variant_label = audio_source_variant_display(track)
            vkey = (key, normalise_text(variant_label))
            if vkey not in variants_seen:
                variants_seen.add(vkey)
                variant = stats[key]["variants"].setdefault(variant_label, {"label": variant_label, "coverage": 0})
                variant["coverage"] += 1
        for key in seen_in_episode:
            stats[key]["coverage"] += 1

    rows: List[dict] = []
    for row in stats.values():
        labels = [x for x in row.pop("family_labels", []) if x]
        row["label"] = min(labels, key=lambda x: (len(x), x.lower())) if labels else row["key"]
        row["complete"] = row["coverage"] == total
        variants = list(row.get("variants", {}).values())
        variants.sort(key=lambda v: (-int(v["coverage"]), str(v["label"]).lower()))
        row["variants"] = variants
        rows.append(row)
    def family_sort_rank(row: dict) -> tuple:
        text = normalise_text(str(row.get("label") or ""))
        edition_rank = 0 if "original" in text else (1 if "remaster" in text else 2)
        return (-int(row["coverage"]), edition_rank, str(row["label"]).lower())
    rows.sort(key=family_sort_rank)
    return total, rows


def _print_audio_family_option(idx: int, row: dict, total: int, *, partial: bool = False) -> None:
    coverage = f"All {total} episodes" if row.get("complete") else f"{row['coverage']}/{total} episodes"
    marker = " · partial" if partial else ""
    print(f"      {idx} — {row['label']} · {coverage}{marker}")
    variants = row.get("variants", []) if isinstance(row.get("variants"), list) else []
    if len(variants) > 1:
        for variant in variants:
            print(f"          ↳ {variant['label']} · {variant['coverage']}/{total} episodes")

def _remove_role_ambiguities(plan: EpisodePlan, role: str) -> None:
    for ambiguity in list(plan.ambiguities):
        if ambiguity_role(str(ambiguity.get("label") or "")) != role:
            continue
        message = str(ambiguity.get("message") or "")
        if message in plan.reviews:
            plan.reviews.remove(message)
        plan.ambiguities.remove(ambiguity)


def apply_audio_source_family_preference(plans: List[EpisodePlan], role: str, family_key: str) -> Tuple[int, int]:
    """Apply one batch-level audio source preference wherever confidently found.

    Returns (episodes_applied, episodes_without_unique_match). A unique match is
    required inside each episode; if a source family itself has multiple local
    variants Kurina leaves that episode unresolved rather than guessing.
    """
    applied = 0
    unresolved = 0
    lang = role.split(":", 1)[1] if ":" in role else ""
    for plan in plans:
        normal = _normal_audio_tracks_for_role(plan, role)
        if any(_claim(plan, t).conflict for t in normal) or len({_claim(plan, t).region for t in normal}) > 1:
            unresolved += 1
            continue
        matches = [t for t in normal if audio_source_family_key(t) == family_key]
        if len(matches) != 1:
            if plan.source_json is not None:
                unresolved += 1
            continue
        chosen = matches[0]
        plan.roles[role] = chosen
        # A prior per-file score may already have dropped this source. Undo that
        # and enforce the newly chosen batch preference consistently.
        all_lang_audio = [
            t for t in tracks_from_json(plan.source_json or {})
            if t.type == "audio" and track_language(t) == lang and not _claim(plan, t).conflict
        ]
        plan.drop_tracks = [t for t in plan.drop_tracks if t.id == chosen.id or t.id not in {x.id for x in all_lang_audio}]
        plan.drop_tracks = [t for t in plan.drop_tracks if t.id != chosen.id]
        for track in all_lang_audio:
            if track.id != chosen.id:
                plan.drop_tracks.append(track)
        _remove_role_ambiguities(plan, role)
        plan.drop_tracks = dedupe_tracks(plan.drop_tracks)
        plan.info.append(
            f"Batch consistency choice: {LANG_DISPLAY.get(lang, lang)} audio → {audio_source_family_display(chosen)}"
        )
        applied += 1
    return applied, unresolved


def keep_all_audio_role_tracks(plans: List[EpisodePlan], role: str) -> None:
    """Explicit user choice to retain all normal audio variants for a language."""
    for plan in plans:
        normal = _normal_audio_tracks_for_role(plan, role)
        if not normal:
            continue
        for key in list(plan.roles):
            if key == role or key.startswith(role + "#alt"):
                plan.roles.pop(key, None)
        selected = sorted(normal, key=lambda t: t.id)
        plan.roles[role] = selected[0]
        for idx, track in enumerate(selected[1:], start=1):
            plan.roles[f"{role}#alt{idx}"] = track
        selected_ids = {t.id for t in selected}
        plan.drop_tracks = [t for t in plan.drop_tracks if t.id not in selected_ids]
        _remove_role_ambiguities(plan, role)
        plan.info.append(f"User chose to retain all {len(selected)} normal candidates for {role}")
        plan.drop_tracks = dedupe_tracks(plan.drop_tracks)


def resolve_audio_consistency_ambiguities(plans: List[EpisodePlan], profile: dict, *, reuse_saved_preferences: bool = True) -> set[str]:
    """Resolve audio ambiguity from batch context before exact-pattern prompts.

    Source-family choice is semantic and persists per series/role.  Concrete
    variants (for example 2009 vs 2010 masters) may complement one another across
    episodes; one family preference applies to every uniquely matching variant.
    """
    deliberately_unresolved: set[str] = set()
    roles: List[str] = []
    for plan in plans:
        for ambiguity in plan.ambiguities:
            role = ambiguity_role(str(ambiguity.get("label") or ""))
            if role and role.startswith("audio:") and role not in roles:
                roles.append(role)

    for role in roles:
        occurrences = _role_ambiguities(plans, role)
        if not occurrences:
            continue
        # Legacy family menus lack stream-level signatures. Classified plans
        # use the complete semantic menu, including unnamed and partial tracks.
        if any(p.track_identities for p in plans) or any(
            not audio_source_family_key(t) or _claim(p, t).region or _claim(p, t).conflict
            for p, ambiguity in occurrences for t in _ambiguity_candidates(p, ambiguity)
        ):
            continue
        total, families = audio_source_family_stats(plans, role)
        complete = [row for row in families if row.get("complete")]
        partial = [row for row in families if not row.get("complete")]
        if not complete:
            continue

        lang = role.split(":", 1)[1]
        label = f"{LANG_DISPLAY.get(lang, lang)} audio"

        saved = _load_saved_audio_source_preference(profile, role) if reuse_saved_preferences else None
        if saved and not saved.get("signature"):
            wanted_key = str(saved.get("family_key") or "")
            matched = next((row for row in families if str(row.get("key")) == wanted_key), None)
            if matched and matched.get("complete"):
                applied, unresolved = apply_audio_source_family_preference(plans, role, wanted_key)
                if applied and unresolved == 0:
                    print("\n" + "=" * 74)
                    print(" PRE-FLIGHT — AUDIO CONSISTENCY")
                    print("=" * 74)
                    print(green(
                        f"✓ Using saved {display_series_name(profile)} preference: "
                        f"{matched['label']} · All {total} episodes"
                    ))
                    variants = matched.get("variants", []) if isinstance(matched.get("variants"), list) else []
                    if len(variants) > 1:
                        for variant in variants:
                            print(f"    ↳ {variant['label']} · {variant['coverage']}/{total} episodes")
                    continue
            elif matched:
                print(orange(
                    f"\n◐ Saved preference {matched['label']} is available in only "
                    f"{matched['coverage']}/{total} episodes, so Kurina will ask before mixing sources."
                ))

        print("\n" + "=" * 74)
        print(" PRE-FLIGHT — AUDIO CONSISTENCY")
        print("=" * 74)
        print(f"Kurina analysed {total} episode(s) before asking about {label}.")
        print(f"It found {len(complete)} source famil{'y' if len(complete) == 1 else 'ies'} available across the entire batch.")
        print("\nConsistent choices:")
        for idx, row in enumerate(complete, start=1):
            _print_audio_family_option(idx, row, total)
        show_partial_idx = len(complete) + 1
        keep_all_idx = len(complete) + 2
        if partial:
            print(f"      {show_partial_idx} — Show {len(partial)} partial alternative(s)")
        print(f"      {keep_all_idx} — Keep all normal {label} tracks")
        print("      0 — Leave unresolved / cancel batch")

        raw = input("\nWhich source would you like Kurina to use consistently? ").strip().lower()
        if raw == "0":
            deliberately_unresolved.add(role)
            continue
        try:
            number = int(raw)
        except ValueError:
            number = 0

        selected: Optional[dict] = None
        if partial and number == show_partial_idx:
            print("\nPartial alternatives:")
            all_rows = complete + partial
            for idx, row in enumerate(all_rows, start=1):
                _print_audio_family_option(idx, row, total, partial=not bool(row.get("complete")))
            print(f"      {len(all_rows)+1} — Keep all normal {label} tracks")
            print("      0 — Back / leave unresolved")
            raw2 = input("Choose one source: ").strip()
            try:
                number2 = int(raw2)
            except ValueError:
                number2 = 0
            if 1 <= number2 <= len(all_rows):
                selected = all_rows[number2 - 1]
            elif number2 == len(all_rows) + 1:
                keep_all_audio_role_tracks(plans, role)
                continue
            else:
                deliberately_unresolved.add(role)
                continue
        elif number == keep_all_idx:
            keep_all_audio_role_tracks(plans, role)
            continue
        elif 1 <= number <= len(complete):
            selected = complete[number - 1]
        else:
            deliberately_unresolved.add(role)
            continue

        if selected is None:
            continue
        if not selected.get("complete"):
            print(orange("\n◐ SERIES CONSISTENCY"))
            print(orange(
                f"{selected['label']} is present in only {selected['coverage']} of {total} episodes. "
                "Choosing it may make the audio source change part-way through the series."
            ))
            confirm = input("Continue with this partial source? [y/N]: ").strip().lower()
            if confirm not in {"y", "yes"}:
                deliberately_unresolved.add(role)
                continue

        applied, unresolved = apply_audio_source_family_preference(plans, role, str(selected["key"]))
        print(green(f"\n✓ Applied {selected['label']} to {applied} episode(s)."))
        if selected.get("complete") and unresolved == 0:
            _save_audio_source_preference(profile, role, selected)
            print(green(f"✓ Remembered {selected['label']} as the {display_series_name(profile)} {label} preference."))
        if unresolved:
            print(orange(f"◐ {unresolved} episode(s) did not contain one unique match for that source family and remain reviewable."))
    return deliberately_unresolved

def _remember_semantic_choice(profile, role, identities, index):
    sid = _series_id_from_profile(profile)
    if not sid or not semantic.reusable(identities):
        return
    if input("Remember for this series with this exact candidate set? [y/N] ").strip().lower() not in {"y", "yes"}:
        return
    selected = identities[index]
    key = _audio_source_preference_key(role) if role.startswith("audio:") else f"track_source_family:{role}"
    try:
        from kurina.storage import default_database
        default_database().set_user_decision(sid, key, {
            "signature": semantic.candidate_key(identities), "chosen": list(selected.signature),
            "label": selected.track.name or selected.region, "family_key": selected.family,
        })
    except Exception as exc:
        print(f"Could not save this decision. The current selection still applies ({exc}).")


def _exclude_candidates(plan, ambiguity, candidates, scope="episode"):
    plan.excluded_ids.update(t.id for t in candidates)
    plan.exclusion_reasons.update({t.id: f"explicit user exclusion ({scope})" for t in candidates})
    plan.drop_tracks = dedupe_tracks([*plan.drop_tracks, *candidates])
    plan.info.append(f"User explicitly excluded {ambiguity['label']}")
    if ambiguity["message"] in plan.reviews:
        plan.reviews.remove(ambiguity["message"])
    plan.ambiguities.remove(ambiguity)


def _can_exclude(plan, role, tracks, profile):
    if tracks[0].type == "audio" and not any(k.startswith("audio:") for k in plan.roles):
        return False
    if not role:
        return True
    kind, lang = role.split(":")
    required = profile.get("audio", {}).get("required", []) if kind == "audio" else (
        profile.get("subtitles", {}).get("required_full", []) if kind == "sub_full" else [])
    return lang not in {canonical_language_value(x) for x in required}


def _vacant_roles(plan, track, profile):
    claim = plan.track_identities[track.id]
    slots = []
    if track.type == "audio":
        if claim.role == "dialogue":
            slots = [("audio", lang) for lang in profile["audio"].get("order", [])]
    elif claim.role != "commentary":
        for kind, key in (("sub_full", "full_order"), ("sub_forced", "forced_order")):
            if claim.role != "unknown" and (kind == "sub_forced") != (claim.role in {"forced", "songs/signs"}):
                continue
            slots.extend((kind, lang) for lang in profile["subtitles"].get(key, []))
    roles = [f"{kind}:{canonical_language_value(lang)}" for kind, lang in slots]
    roles = [r for r in roles if r not in plan.roles and not r.endswith(":")
             and not any(ambiguity_role(a["label"]) == r for a in plan.ambiguities)]
    return roles


def _replay_decisions(previous, plan, profile):
    for question in list(plan.ambiguities):
        tracks = _ambiguity_candidates(plan, question)
        keys = [_claim(plan, t).signature for t in tracks]
        for grant in previous.decisions:
            if not grant.compatible(plan, profile) or grant.candidates != tuple(sorted(keys)):
                continue
            if question.get("unresolved"):
                if len(keys) != 1 or sum(i.signature == keys[0] for i in plan.track_identities.values()) != 1:
                    continue
            elif ambiguity_role(question["label"]) != grant.role:
                continue
            if grant.choice == "exclude":
                if not _can_exclude(plan, grant.role or None, tracks, profile):
                    continue
                _exclude_candidates(plan, question, tracks, grant.scope)
            elif grant.choice == "confirm":
                if grant.role not in _vacant_roles(plan, tracks[0], profile):
                    continue
                _confirm_track(plan, question, tracks[0], grant.role)
            else:
                if grant.choice == "select" and keys.count(grant.selected) != 1:
                    continue
                index = keys.index(grant.selected) if grant.choice == "select" else None
                if not apply_ambiguity_choice(plan, question, index, grant.choice == "keep"):
                    continue
            plan.decisions.append(grant)
            break
    for grant in previous.decisions:
        if grant in plan.decisions or _role_ambiguities([plan], grant.role):
            continue
        if grant.choice in {"keep", "select"}:
            issue = f"Authorised {grant.role} competition disappeared. Reassess the changed source."
            plan.reviews.append(issue)
            plan.policy_issues.append(issue)


def reconcile_output_decisions(original, output, profile):
    """Match the canonical projection, since remux replaces stream names and language tags."""
    for grant in original.decisions:
        if grant.choice != "keep":
            continue
        role = grant.role
        roles = [k for k in original.roles if k == role or k.startswith(role + "#alt")]
        questions = _role_ambiguities([output], role)
        candidates = _ambiguity_candidates(output, questions[0][1]) if len(questions) == 1 else []
        expected = []
        for key in roles:
            t = original.roles[key]
            language, name, default, forced = target_metadata(key, profile)
            expected.append((t.type, canonical_language_value(language), name, default, forced,
                             t.codec, t.channels, t.commentary, t.hearing_impaired, t.visual_impaired))
        actual = [(t.type, track_language(t), unicodedata.normalize("NFC", t.name), t.default, t.forced, t.codec, t.channels,
                   t.commentary, t.hearing_impaired, t.visual_impaired) for t in candidates]
        if (grant.compatible(original, profile)
                and grant.candidates == tuple(sorted(_claim(original, original.roles[k]).signature for k in roles))
                and grant.episode == (output.identity.season, output.identity.episode)
                and output.source == (original.processed_output or original.output)
                and len(expected) == len(grant.candidates) and Counter(expected) == Counter(actual)
                and not any(_claim(output, t).conflict for t in candidates)):
            question = questions[0][1]
            # Restore semantic role order even if local stream IDs were renumbered.
            question["candidate_ids"] = [candidates[actual.index(key)].id for key in expected]
            apply_ambiguity_choice(output, question, None, True)
        else:
            issue = f"Authorised {role} candidate set did not reconcile with {output.source.name}"
            output.reviews.append(issue)
            original.policy_issues.append(issue)


def _decision_scope():
    choices = {"e": "episode", "s": "season", "c": "cohort", "b": "batch"}
    while True:
        answer = input("Scope [E]pisode / [S]eason / [C]ohort / [B]atch with matching tracks: ").strip().lower()
        if answer in choices:
            return choices[answer]
        print("Invalid scope. Enter E, S, C or B.")


def _review_unknown(plan, ambiguity, track, profile, occurrences):
    """Require confirmation and recheck slot availability on every matching file."""
    print(ambiguity["message"])
    roles = _vacant_roles(plan, track, profile)
    for n, role in enumerate(roles, 1):
        print(f"  {n} — Confirm and retain as {role}")
    exclude = _can_exclude(plan, None, [track], profile)
    if exclude:
        print("  X — Explicitly exclude this track")
    claim = _claim(plan, track)
    matches = [(p, a) for p, a in occurrences if p is not plan
               and sum(i.signature == claim.signature for i in p.track_identities.values()) == 1]
    print(f"  Matching track shape in {len(matches)+1} file(s).")
    answer = input("Choose a role, or 0 to leave unresolved: ").strip().lower()
    if answer == "x" and exclude:
        role = None
    elif answer in {str(n) for n in range(1, len(roles)+1)}:
        role = roles[int(answer)-1]
    else:
        return False
    unique = sum(i.signature == claim.signature for i in plan.track_identities.values()) == 1
    scope = _decision_scope() if matches and unique and not claim.conflict else "episode"
    first = plan
    for plan, ambiguity in [(first, ambiguity), *matches]:
        if not semantic.in_scope(first, plan, scope):
            continue
        track = _ambiguity_candidates(plan, ambiguity)[0]
        if role is None:
            if not _can_exclude(plan, None, [track], profile):
                continue
            _exclude_candidates(plan, ambiguity, [track], scope)
        elif role not in _vacant_roles(plan, track, profile):
            continue
        else:
            _confirm_track(plan, ambiguity, track, role)
        plan.decisions.append(Decision.capture(plan, profile, scope, role or "", [_claim(plan, track)],
                                               "confirm" if role else "exclude"))
        if first is not plan:
            occurrences.remove((plan, ambiguity))
    return True


def _confirm_track(plan, ambiguity, track, role):
    plan.roles[role] = track
    plan.ambiguities.remove(ambiguity)
    plan.reviews.remove(ambiguity["message"])
    plan.info.append(f"User confirmed track {track.id} as {role}")
    kind, lang = role.split(":")
    label = LANG_DISPLAY.get(lang, lang)
    missing = f"{label} audio" if kind == "audio" else f"full {label} subtitle"
    if kind != "sub_forced":
        for messages, prefix in ((plan.reviews, "Missing required "), (plan.incomplete, "Missing ")):
            if prefix + missing in messages:
                messages.remove(prefix + missing)


def resolve_batch_ambiguities(plans: List[EpisodePlan], profile: dict, *, reuse_saved_preferences: bool = True) -> bool:
    """Resolve only matching semantic sets. Never propagate local stream numbers."""
    legacy = resolve_audio_consistency_ambiguities(plans, profile, reuse_saved_preferences=reuse_saved_preferences)
    groups = {}
    for plan in plans:
        for ambiguity in list(plan.ambiguities):
            if ambiguity_role(ambiguity["label"]) in legacy:
                continue
            groups.setdefault(ambiguity_signature(plan, ambiguity), []).append((plan, ambiguity))

    for signature, occurrences in groups.items():
        while occurrences:
            first, question = occurrences.pop(0)
            tracks = _ambiguity_candidates(first, question)
            if not tracks:
                continue
            role = ambiguity_role(question["label"])
            print(f"\nPRE-FLIGHT — {question['label']} · {first.source.name}")
            if question.get("unresolved"):
                _print_candidate(tracks[0], 1, first)
                if not _review_unknown(first, question, tracks[0], profile, occurrences):
                    return False
                continue
            if not role:
                continue
            claims = [_claim(first, t) for t in tracks]
            for n, claim in enumerate(claims, 1):
                _print_candidate(claim.track, n, first)
                coverage = sum(any(i.scope_signature == claim.scope_signature
                                   for i in p.track_identities.values()) for p in plans)
                note = "partial coverage, matching files only" if coverage < len(plans) else "available throughout"
                prefs = profile.get("regional_preferences", {}).get(claim.language, [])
                rank = regional_score(claim.track, claim.language, profile) if claim.region and prefs else None
                print(f"          Eligible · regional score {rank if rank is not None else 'unranked'}")
                if claim.family:
                    print(f"          Source family · {claim.family}")
                print(f"          Evidence · {', '.join(claim.evidence) or 'no metadata'}")
                print(f"          {claim.language} · {claim.region or 'unknown region'} · {claim.role} · "
                      f"region confidence {claim.region_confidence.value} · {coverage}/{len(plans)} {note}")
            print(f"  {len(tracks)+1} — Keep all candidates")
            allow_exclude = _can_exclude(first, role, tracks, profile)
            if allow_exclude:
                print("  X — Explicitly exclude these candidates")
            raw = input("Choose a track, or 0 to leave unresolved: ").strip().lower()
            exclude = raw == "x" and allow_exclude
            if not exclude and raw not in {str(n) for n in range(1, len(tracks)+2)}:
                return False
            index = None if exclude else int(raw)-1
            keep = index == len(tracks)
            scope = "episode"
            if occurrences and (keep or exclude or len(set(signature[1])) == len(tracks)):
                scope = _decision_scope()
            for plan, ambiguity in [(first, question), *occurrences.copy()]:
                if not semantic.in_scope(first, plan, scope):
                    continue
                local = _ambiguity_candidates(plan, ambiguity)
                if exclude:
                    if not _can_exclude(plan, role, local, profile):
                        continue
                    _exclude_candidates(plan, ambiguity, local, scope)
                else:
                    local_index = index
                    if not keep and plan is not first:
                        local_keys = [_claim(plan, t).scope_signature for t in local]
                        if len(set(local_keys)) == len(local_keys):
                            local_index = local_keys.index(claims[index].scope_signature)
                        else:
                            local_index = next(i for i, t in enumerate(local)
                                               if _claim(plan, t).signature == claims[index].signature)
                    apply_ambiguity_choice(plan, ambiguity, local_index, keep)
                    for track in local:
                        if track.id in plan.excluded_ids:
                            plan.exclusion_reasons[track.id] += f" ({scope})"
                local_claims = [_claim(plan, t) for t in local]
                plan.decisions.append(Decision.capture(
                    plan, profile, scope, role, local_claims,
                    "exclude" if exclude else "keep" if keep else "select",
                    () if exclude or keep else local_claims[local_index].signature))
                if plan is not first:
                    occurrences.remove((plan, ambiguity))
            if not keep and not exclude and (scope == "batch" or len(plans) == 1):
                _remember_semantic_choice(profile, role, claims, index)
    return not any(p.ambiguities for p in plans)


def merge_legacy_manifests(manifest: dict, input_root: Path) -> int:
    """Merge old per-folder manifest episode records into the central manifest.

    This copies metadata only. Old output media and old manifests are never moved,
    deleted or edited. Retained output paths can therefore still be revalidated.
    """
    candidates: List[Path] = []
    try:
        candidates.extend(input_root.rglob(MANIFEST_FILENAME))
    except OSError:
        pass
    # Also inspect nearby legacy FIXED folders and prior Kurina Output layouts.
    try:
        candidates.extend(input_root.parent.glob(f"*/{MANIFEST_FILENAME}"))
    except OSError:
        pass
    downloads = Path.home() / "Downloads" / "Kurina Output"
    if downloads.exists():
        try:
            candidates.extend(downloads.rglob(MANIFEST_FILENAME))
        except OSError:
            pass

    added = 0
    central_eps = manifest.setdefault("episodes", {})
    seen_paths = set()
    for path in candidates[:150]:
        try:
            rp = str(path.resolve())
        except OSError:
            rp = str(path)
        if rp in seen_paths or path == manifest_path(resolve_output_root(input_root, {"profile_name":"", "show_name":"", "library_name":"", "output":{}})):
            continue
        seen_paths.add(rp)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        episodes = data.get("episodes", {}) if isinstance(data, dict) else {}
        if not isinstance(episodes, dict):
            continue
        for key, old_node in episodes.items():
            if not isinstance(old_node, dict):
                continue
            dest = central_eps.setdefault(key, {"canonical": None, "history": []})
            dest.setdefault("history", [])
            records = []
            if isinstance(old_node.get("canonical"), dict):
                records.append(old_node["canonical"])
            records.extend(x for x in old_node.get("history", []) if isinstance(x, dict))
            existing = []
            if isinstance(dest.get("canonical"), dict):
                existing.append(dest["canonical"])
            existing.extend(x for x in dest.get("history", []) if isinstance(x, dict))
            fingerprints = {(str(r.get("source_segment_uid") or ""), str(r.get("source_path") or ""), str(r.get("output_path") or ""), str(r.get("processed_at") or "")) for r in existing}
            for record in records:
                fp = (str(record.get("source_segment_uid") or ""), str(record.get("source_path") or ""), str(record.get("output_path") or ""), str(record.get("processed_at") or ""))
                if fp in fingerprints:
                    continue
                copied = dict(record)
                copied["retained"] = bool(copied.get("retained", True))
                dest["history"].append(copied)
                fingerprints.add(fp)
                added += 1
    return added



def mark_existing_central_outputs(mkvmerge: str, plans: List[EpisodePlan], profile: dict, manifest: Optional[dict] = None) -> None:
    """Recognise existing central outputs only when provenance does not conflict.

    Structural MKV validity alone is not proof that an existing path contains the
    same episode.  A manifest identity collision remains REVIEW rather than being
    silently accepted as PROCESSED.
    """
    manifest = manifest or {}
    for plan in plans:
        if plan.status not in {"READY", "INCOMPLETE"} or not plan.output or not plan.output.exists():
            continue
        collision = managed_output_identity_conflict(plan, manifest)
        if collision:
            plan.reviews.append(collision)
            continue
        try:
            ok, _problems = validate_output(mkvmerge, plan, profile, plan.output)
        except Exception:
            ok = False
        if ok:
            plan.processed_output = plan.output
            plan.processed_reason = "A validated Kurina output already exists in the central workspace"


def canonical_episode_filename(profile: dict, identity: EpisodeIdentity) -> Optional[str]:
    path = render_output_path(Path("/__kurina_filename_only__"), profile, identity)
    return path.name if path else None


def safe_rename_file(source: Path, destination: Path) -> Tuple[bool, str]:
    """Rename without overwrite; case-only changes use a temporary hop."""
    if source == destination:
        return True, "Already correctly named"
    if destination.exists() and destination.resolve() != source.resolve():
        return False, f"Target already exists: {destination.name}"
    temp = source.with_name(f".kurina-rename-{hashlib.sha1(str(source).encode()).hexdigest()[:10]}.tmp{source.suffix}")
    try:
        if source.name.casefold() == destination.name.casefold() and source.name != destination.name:
            if temp.exists():
                return False, f"Temporary rename path already exists: {temp.name}"
            source.rename(temp)
            try:
                temp.rename(destination)
            except Exception:
                temp.rename(source)
                raise
        else:
            source.rename(destination)
        if not destination.exists():
            return False, "Rename completed without an observable destination file"
        return True, f"Renamed to {destination.name}"
    except Exception as exc:
        return False, f"Rename failed: {exc}"



def _open_in_finder(path: Path) -> None:
    if sys.platform == "darwin" and shutil.which("open"):
        subprocess.run(["open", "-R", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _open_file(path: Path) -> None:
    if sys.platform == "darwin" and shutil.which("open"):
        subprocess.run(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        print(path)


def post_fix_completion_menu(profile: dict, output_root: Path) -> None:
    """End a successful fix/clean flow on the verified managed output.

    The unchanged source is deliberately not offered for reassessment here.
    """
    latest = series_reports_dir(profile) / "Latest Assessment.html"
    while True:
        print("\nVERIFIED OUTPUT")
        print(f"  {output_root}")
        print("  1 — Open Kurina Output")
        if latest.exists():
            print("  2 — Show output assessment")
            print("  3 — Return to Main Menu")
        else:
            print("  2 — Return to Main Menu")
        raw = input("\nChoose: ").strip()
        if raw == "1":
            if sys.platform == "darwin" and shutil.which("open"):
                subprocess.run(["open", str(output_root)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                print(output_root)
            continue
        if latest.exists() and raw == "2":
            _open_file(latest)
            continue
        if (latest.exists() and raw == "3") or (not latest.exists() and raw in {"", "2"}) or (latest.exists() and not raw):
            return
        print("Invalid selection.")


def _managed_output_media_files(output_root: Path) -> List[Path]:
    """Return episode MKVs owned by Kurina's central workspace.

    Version snapshots are intentionally excluded: they are retained historical
    artefacts, not the canonical library-facing result that gates REMUX success.
    """
    if not output_root.exists():
        return []
    result: List[Path] = []
    try:
        for path in output_root.rglob("*"):
            if not path.is_file() or path.suffix.lower() != ".mkv":
                continue
            try:
                rel = path.relative_to(output_root)
            except ValueError:
                continue
            if VERSIONS_DIRNAME in rel.parts:
                continue
            result.append(path)
    except OSError:
        pass
    return sorted(result, key=lambda item: str(item).casefold())


def _manifest_records_from_data(manifest: dict) -> List[dict]:
    records: List[dict] = []
    episodes = manifest.get("episodes", {}) if isinstance(manifest, dict) else {}
    if not isinstance(episodes, dict):
        return records
    for node in episodes.values():
        if not isinstance(node, dict):
            continue
        canonical = node.get("canonical")
        if isinstance(canonical, dict):
            records.append(dict(canonical))
        history = node.get("history", [])
        if isinstance(history, list):
            records.extend(dict(item) for item in history if isinstance(item, dict))
    return records


def _managed_identity_for_naming_audit(
    path: Path,
    profile: dict,
    titles: TitleDB,
    records: List[dict],
) -> Tuple[Optional[RecoveryIdentity], str]:
    """Resolve identity without reading/re-encoding video for naming repair.

    Canonical-looking names use their explicit SxxEyy token. Opaque Samba hash2
    aliases are accepted only when the deterministic forward mapping points to
    exactly one historical Kurina filename. No size-only guessing is used here.
    """
    identity = _recovery_identity_from_filename(path, profile, titles)
    if identity is not None:
        return identity, "episode token"
    if looks_like_opaque_episode_name(path):
        evidence = manifest_mangled_name_evidence(
            path=path,
            records=records,
            title_lookup=titles.by_season_episode,
        )
        decision = resolve_recovery_evidence(path, evidence, ["opaque managed filename"])
        if decision.identity is not None and decision.confidence == "CERTAIN":
            return decision.identity, "exact Samba/Synology hash2 provenance"
    return None, ""


def managed_output_naming_audit(
    script_dir: Path,
    output_root: Path,
    profile: dict,
    titles: TitleDB,
    manifest: Optional[dict] = None,
) -> Tuple[List[dict], List[str]]:
    """Audit the canonical managed result for deterministic filename problems.

    Returns (safe_repairs, blockers). A safe repair always has one identified
    episode and one unique canonical destination. Anything ambiguous is a
    blocker and prevents Kurina from declaring REMUX SUCCESSFUL.
    """
    manifest = manifest if isinstance(manifest, dict) else load_manifest(output_root, profile)
    records = _manifest_records_from_data(manifest)
    # Historical text logs are a fallback for pre-persistent-manifest builds.
    records.extend(recovery_processing_report_records(script_dir, profile))

    repairs: List[dict] = []
    blockers: List[str] = []
    destination_sources: Dict[str, List[Path]] = {}

    files = _managed_output_media_files(output_root)
    if not files:
        blockers.append("No managed MKV outputs were found after processing")
        return repairs, blockers

    for path in files:
        if path.name.lower().endswith(".partial.mkv") or ".partial." in path.name.lower():
            blockers.append(f"Unfinalised PARTIAL output remains: {path}")
            continue

        identity, identity_source = _managed_identity_for_naming_audit(path, profile, titles, records)
        if identity is None:
            blockers.append(f"Managed MKV could not be tied safely to an episode identity: {path}")
            continue

        title = str(titles.by_season_episode.get(identity.key) or identity.title or "").strip()
        expected = render_output_path(
            output_root,
            profile,
            EpisodeIdentity(
                absolute=identity.absolute,
                season=identity.season,
                episode=identity.episode,
                title=title,
            ),
        )
        if expected is None:
            blockers.append(f"Could not render canonical path for {identity.code}: {path}")
            continue

        destination_sources.setdefault(str(expected).casefold(), []).append(path)
        # pathlib equality is lexical enough here; safe_rename_file handles
        # case-only changes on case-insensitive macOS volumes.
        if path != expected:
            repairs.append({
                "source": path,
                "destination": expected,
                "season": identity.season,
                "episode": identity.episode,
                "title": title,
                "reason": identity_source,
            })

    duplicate_destinations = {
        key: paths for key, paths in destination_sources.items() if len(paths) > 1
    }
    if duplicate_destinations:
        for paths in duplicate_destinations.values():
            names = ", ".join(str(path) for path in paths)
            blockers.append(f"Multiple managed files resolve to one canonical episode destination: {names}")
        blocked_sources = {str(path) for paths in duplicate_destinations.values() for path in paths}
        repairs = [row for row in repairs if str(row["source"]) not in blocked_sources]

    # A destination occupied by a different source is never replaced.
    safe_repairs: List[dict] = []
    for row in repairs:
        source = Path(row["source"])
        destination = Path(row["destination"])
        if destination.exists() and destination != source:
            blockers.append(
                f"Naming repair target already exists for S{row['season']:02d}E{row['episode']:02d}: {destination}"
            )
            continue
        # Automatic closed-loop mutation is deliberately constrained to the
        # local Kurina-managed workspace. Never repair a network/NAS path here.
        if not path_is_inside(source, output_root) or not path_is_inside(destination, output_root):
            blockers.append(f"Naming repair escaped the managed output boundary: {source}")
            continue
        if source.parent != destination.parent:
            blockers.append(
                f"Canonical folder differs for S{row['season']:02d}E{row['episode']:02d}; automatic file move withheld: "
                f"{source.parent.name} → {destination.parent.name}"
            )
            continue
        safe_repairs.append(row)

    return safe_repairs, blockers


def _record_manifest_naming_repair(
    manifest: dict,
    *,
    season: int,
    episode: int,
    source: Path,
    destination: Path,
    reason: str,
) -> bool:
    key = f"S{int(season):02d}E{int(episode):02d}"
    node = manifest.get("episodes", {}).get(key, {}) if isinstance(manifest, dict) else {}
    if not isinstance(node, dict):
        return False
    record = node.get("canonical")
    if not isinstance(record, dict):
        return False
    history = record.setdefault("naming_history", [])
    if not isinstance(history, list):
        history = []
        record["naming_history"] = history
    history.append({
        "renamed_at": datetime.now().isoformat(timespec="seconds"),
        "app_version": APP_VERSION,
        "from": str(source),
        "to": str(destination),
        "reason": reason,
    })
    try:
        record["output_path"] = str(destination.resolve())
        record["output_size"] = int(destination.stat().st_size)
    except OSError:
        record["output_path"] = str(destination)
    record["output_fingerprint"] = lightweight_file_fingerprint(destination)
    return True


def repair_managed_output_naming(
    output_root: Path,
    profile: dict,
    manifest: dict,
    repairs: List[dict],
) -> Tuple[int, List[str]]:
    """Apply only deterministic same-folder naming repairs inside Kurina Output."""
    if network_mount_for_path(output_root):
        return 0, ["Automatic naming repair is disabled because the Kurina output root is on a network mount"]

    success = 0
    failures: List[str] = []
    manifest_changed = False
    for row in repairs:
        source = Path(row["source"])
        destination = Path(row["destination"])
        try:
            assert_managed_mutation(MutationRequest(
                kind=MutationKind.RENAME_MANAGED_OUTPUT, source=None, destination=destination,
                managed_root=output_root, network_destination=False,
            ))
            if not path_is_inside(source, output_root):
                raise SafetyViolation(f"Naming repair source is outside Kurina-managed output: {source}")
        except SafetyViolation as exc:
            failures.append(str(exc))
            print(red(f"  ⚠ {exc}"))
            continue
        ok, message = safe_rename_file(source, destination)
        if not ok:
            failures.append(message)
            print(red(f"  ⚠ {message}"))
            continue
        success += 1
        print(green(f"  ✓ {source.name} → {destination.name}"))
        manifest_changed = _record_manifest_naming_repair(
            manifest,
            season=int(row["season"]),
            episode=int(row["episode"]),
            source=source,
            destination=destination,
            reason=str(row.get("reason") or "deterministic canonical naming audit"),
        ) or manifest_changed

    if manifest_changed:
        save_manifest(output_root, manifest)
    return success, failures




def _unique_batch_expectations(plans: Iterable[EpisodePlan]) -> List[BatchExpectation]:
    """Return one expected identity per selected episode, preserving first-seen order.

    Multiple plan objects can legitimately refer to one episode while Kurina is
    comparing an existing library copy with a raw source. Duplicate-source safety
    is handled earlier; the post-operation identity contract is episode-based.
    """
    unique: List[BatchExpectation] = []
    seen: set[Tuple[int, int]] = set()
    for item in expectations_from_plans(plans):
        if item.pair in seen:
            continue
        seen.add(item.pair)
        unique.append(item)
    return unique


def _managed_output_episode_pairs(output_root: Path) -> set[Tuple[int, int]]:
    pairs: set[Tuple[int, int]] = set()
    for path in _managed_output_media_files(output_root):
        pair = extract_season_episode(path.name, source_folder_season(path))
        if pair is not None:
            pairs.add((int(pair[0]), int(pair[1])))
    return pairs


def batch_output_identity_blockers(plans: Iterable[EpisodePlan], output_root: Path) -> List[str]:
    """Verify the managed result contains every episode accepted by this operation.

    This is deliberately batch-scoped rather than full-series completeness. A
    user may prepare only one season/folder, but every identified episode Kurina
    accepted from that selected operation must still be represented in managed
    output before the operation can be certified successful.
    """
    plan_list = list(plans)
    unresolved = [p for p in plan_list if p.identity.season is None or p.identity.episode is None]
    blockers: List[str] = []
    if unresolved:
        blockers.append(
            f"Selected operation contains {len(unresolved)} episode candidate(s) without a resolved SxxEyy identity"
        )

    expectations = _unique_batch_expectations(plan_list)
    if not expectations:
        blockers.append("Selected operation established no expected episode identities")
        return blockers

    actual_pairs = _managed_output_episode_pairs(output_root)
    missing = missing_expectations(expectations, actual_pairs)
    for item in missing:
        label = f"{item.code} — {item.title}" if item.title else item.code
        blockers.append(f"Expected episode is missing from managed output: {label}")
    return blockers


def _plan_terminal_reason(plan: EpisodePlan) -> str:
    if plan.reviews or plan.metadata_issues:
        messages = [*plan.reviews, *plan.metadata_issues]
        return "; ".join(str(x) for x in messages if str(x).strip()) or "human/source review required"
    if plan.processed_reason:
        return plan.processed_reason
    if plan.done_reason:
        return plan.done_reason
    if plan.incomplete:
        return "; ".join(plan.incomplete)
    return ""


def _structured_blocker_groups(plans: Iterable[EpisodePlan]) -> List[dict]:
    """Group v0.8 structured red flags by root cause instead of file count."""
    groups: Dict[str, dict] = {}
    for plan in plans:
        if plan.status != "REVIEW":
            continue
        for flag in plan.risk_flags:
            if flag.severity is RiskSeverity.INFO:
                continue
            group_key = f"{flag.code}\x1f{flag.message}"
            node = groups.setdefault(group_key, {"flag": flag, "plans": []})
            node["plans"].append(plan)
    return sorted(groups.values(), key=lambda item: (-len(item["plans"]), item["flag"].code))


def _selection_for_folder(root, files, ignored):
    manifest = discovery_manifest_for_folder(root)
    selection = Selection([*manifest.files, *files, *ignored], root=root)
    for path in ignored:
        selection.exclude(path, "Recognised extras folder excluded by assessment policy")
    for path in set(manifest.files) - set(files) - set(ignored):
        if VERSIONS_DIRNAME in path.relative_to(root).parts or (not path_is_inside(root, kurina_output_base()) and path_is_inside(path, kurina_output_base())):
            selection.exclude(path, "Managed output/archive outside source scan")
        else:
            selection.by_source[path].issue = "Original observation missing from profile scan"
    return selection


def _assessment_selection(rows, extras=(), selection=None):
    """Include non-actionable and unidentified observations before Fix filtering."""
    entries = [(f, row.get("quality_control") == "PASS") for row in rows for f in row.get("files", [])]
    entries.extend((f, False) for f in extras)
    paths = [(Path(f["path"]) if f.get("path") else f["plan"].source, f, passed)
             for f, passed in entries if f.get("path") or f.get("plan")]
    extra_ids = {id(f) for f in extras}
    if selection is None:
        selection = Selection(path for path, _, _ in paths)
    for path, row, passed in paths:
        plan = row.get("plan")
        item = selection.bind(plan) if plan else selection.by_source[path]
        item.compliant = passed
        if not plan or id(row) in extra_ids:
            item.issue = "; ".join(row.get("issues", [])) or "Outside assessed episode scope"
    return selection


def _check_planned_tracks(selection, plans, profile):
    for plan in plans:
        item = selection.bind(plan)
        if plan.status == "REVIEW":
            continue
        _, problem = track_account(item)
        if problem:
            plan.reviews.append(problem)
        elif set(role_order(plan, profile)) != set(plan.roles):
            plan.reviews.append("Selected role missing from output order. Review the profile.")


def _output_verifier(mkvmerge, profile, selection):
    """Recheck the installed file, including streams retained through the role map."""
    def verify(plan):
        item = selection.items[plan.observation_id]
        destination = item.destination
        if not destination or not destination.is_file() or ".partial." in destination.name.lower():
            return False, f"Missing or unfinished output {destination}"
        try:
            roles = role_order(plan, profile)
            if set(roles) != set(plan.roles) or len(roles) != len(plan.roles):
                return False, "Selected role is absent from output order or repeated"
            ok, problems = validate_output(mkvmerge, plan, profile, destination)
            if not ok:
                return False, "; ".join(problems)
            actual = tracks_from_json(identify_mkv(mkvmerge, destination))
            if len(actual) != len(roles):
                return False, "Output stream count changed during verification"
            for role, track in zip(roles, actual):
                source = plan.roles[role]
                if source.type in {"audio", "subtitles"} and (
                        source.codec != track.codec or source.channels != track.channels):
                    return False, f"Codec or channel mismatch for {role}"
            return True, f"Verified {destination}"
        except Exception as exc:
            return False, f"Could not validate {destination}: {exc}"
    return verify


def write_batch_integrity_report(
    path: Path,
    plans: Iterable[EpisodePlan],
    *,
    process_results: Optional[Dict[str, Tuple[bool, str]]] = None,
    batch_blocked: bool = False,
    verification_clean: Optional[bool] = None,
    integrity_blockers: Optional[List[str]] = None,
    selection=None, verify=None, cancelled=False,
):
    """Persist one terminal disposition for every episode plan in an operation.

    `process_results` is keyed by the exact source path string and contains
    (success, reason).  When a whole batch is withheld because any episode is
    REVIEW, otherwise processable episodes are explicitly recorded as BLOCKED
    rather than disappearing from the report.
    """
    process_results = process_results or {}
    integrity_blockers = list(integrity_blockers or [])
    plan_list = list(plans)
    lines = [
        f"{APP_NAME} v{APP_VERSION} — Batch Integrity",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        "Invariant: every selected episode must reach an explicit terminal state.",
        "",
    ]

    if selection is None:
        selection = Selection(p.source for p in plan_list)
    policy_blockers = ()
    if isinstance(verification_clean, RunOutcome):
        if verification_clean.status == "failed":
            integrity_blockers.extend(verification_clean.reasons or ("Output verification failed",))
        elif verification_clean.status == "review_required":
            policy_blockers = verification_clean.reasons or ("Output policy requires review",)
    if verification_clean is False and not integrity_blockers:
        integrity_blockers.append("Managed output validation failed. See processing diagnostics.")
    summary = reconcile(selection, plan_list, process_results, verify, blocked=batch_blocked,
                        failed=bool(integrity_blockers), cancelled=cancelled,
                        blockers=integrity_blockers, report=path, policy_blockers=policy_blockers)
    print("\n".join(summary.lines))
    lines.extend(summary.lines)
    lines.extend([f"Batch verdict: {'BLOCKED' if batch_blocked else summary.verdict}",
                  f"Selected plan entries: {len(plan_list)}", "", *summary.details, ""])
    structured_groups = _structured_blocker_groups(plan_list)
    if structured_groups:
        lines.append("ROOT CAUSES")
        lines.append("───────────")
        for group in structured_groups:
            flag = group["flag"]
            affected = group["plans"]
            lines.append(f"  ⚠ {flag.message} · affects {len(affected)} selected file(s)")
            if flag.remedy:
                lines.append(f"    How to unblock: {flag.remedy}")
        lines.append("")

    if integrity_blockers:
        lines.append("BATCH-LEVEL INTEGRITY BLOCKERS")
        for item in integrity_blockers:
            lines.append(f"  ⚠ {item}")
        lines.append("")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return summary


def print_batch_blocked(plans: Iterable[EpisodePlan], *, context: str = "batch") -> None:
    blocked = [p for p in plans if p.status == "REVIEW"]
    if not blocked:
        return
    print(red(f"\n⚠ {context.upper()} BLOCKED — {len(blocked)} selected episode(s) require review"))
    print("Kurina will not silently prepare a partial subset of this operation.")

    # v0.8 reports systemic causes once, then their scope.  This prevents one
    # batch-level problem from looking like dozens of unrelated failures.
    groups = _structured_blocker_groups(blocked)
    covered = set()
    if groups:
        print("\nWhat is blocking this batch:")
        for group in groups[:8]:
            flag = group["flag"]
            affected = group["plans"]
            covered.update(id(plan) for plan in affected)
            print(red(f"  ⚠ {flag.message}"))
            print(f"    Affects: {len(affected)} selected file(s)")
            if flag.remedy:
                print(f"    How to unblock: {flag.remedy}")

    remaining = [plan for plan in blocked if id(plan) not in covered]
    if remaining:
        print("\nAffected episode details:" if groups else "")
        for plan in remaining[:20]:
            print(red(f"  ⚠ {episode_label(plan)} — {_plan_terminal_reason(plan)}"))
        if len(remaining) > 20:
            print(red(f"  ...and {len(remaining) - 20} more"))


def _closed_loop_assessment_blockers(
    script_dir: Path,
    profile: dict,
    output_root: Path,
    verification_started: str,
    *, policy_reviews=None,
) -> Tuple[List[str], int]:
    """Turn the final read-only assessment into a success gate.

    Missing *preferred* content may be an explicitly accepted pre-flight
    limitation and therefore does not make the remux operation fail. Critical
    content, selection ambiguity, non-canonical normalisation and unidentified
    managed media do.
    """
    state = load_assessment_state(script_dir, profile, output_root, "batch")
    if not state:
        return ["No current final assessment state was produced"], 0
    assessed_at = str(state.get("assessed_at") or "")
    if not assessed_at or assessed_at < verification_started:
        return ["Final assessment state is stale; Kurina will not reuse an older PASS"], 0
    try:
        state_root = Path(str(state.get("library_path") or "")).resolve()
        if state_root != output_root.resolve():
            return ["Final assessment state belongs to a different output folder"], 0
    except Exception:
        return ["Final assessment state has an invalid output-folder identity"], 0
    scope = state.get("scope", {}) if isinstance(state.get("scope", {}), dict) else {}
    if scope.get("type") != "batch":
        return ["Final assessment state is not a selected-batch verification"], 0

    counts = state.get("counts", {}) if isinstance(state.get("counts", {}), dict) else {}
    blockers: List[str] = []
    checks = [
        ("quality_critical", "critical quality-control episode(s)"),
        ("content_critical", "critical/required content issue(s)"),
        ("normalisation_needed", "episode(s) still needing straightforward normalisation"),
        ("normalisation_review", "episode(s) still needing selection/safety review"),
        ("additional_review_files", "unexpected/unidentified managed media file(s)"),
    ]
    for key, label in checks:
        try:
            count = int(counts.get(key, 0) or 0)
        except (TypeError, ValueError):
            count = 0
        if count:
            target = policy_reviews if key == "normalisation_review" and policy_reviews is not None else blockers
            target.append(f"Final assessment reports {count} {label}")
    try:
        known_limitations = int(counts.get("content_incomplete", 0) or 0)
    except (TypeError, ValueError):
        known_limitations = 0
    return blockers, known_limitations


def closed_loop_remux_verification(
    script_dir: Path,
    output_root: Path,
    profile: dict,
    titles: TitleDB,
    manifest: dict,
    expected_plans: Optional[Iterable[EpisodePlan]] = None,
) -> RunOutcome:
    """Assess → repair deterministic naming → reassess → gate operation success.

    When expected_plans is supplied, success additionally requires every episode
    identity accepted into the selected operation to exist in managed output.
    This closes the historical gap where assessing only files that happened to
    be produced could overlook a silently missing selected episode.
    """
    if expected_plans is not None:
        expected_plans = list(expected_plans)
    verification_started = datetime.now().isoformat(timespec="seconds")
    print("\nVERIFYING KURINA OUTPUT")
    print("Kurina is assessing the managed remux result before it can be declared successful.")
    assess_existing_library(script_dir, library_root=output_root, scope_choice="batch", post_actions=False, expected_plans=expected_plans or ())

    repairs, blockers = managed_output_naming_audit(script_dir, output_root, profile, titles, manifest)
    if repairs:
        print(orange(f"\n◐ NAMING CONVENTION ISSUE IDENTIFIED — {len(repairs)} file(s) can be repaired deterministically"))
        fixed, failures = repair_managed_output_naming(output_root, profile, manifest, repairs)
        blockers.extend(failures)
        if fixed:
            for repair in repairs:
                old, new = Path(repair["source"]), Path(repair["destination"])
                if not old.exists() and new.is_file():
                    for plan in expected_plans or ():
                        if (plan.processed_output or plan.output) == old:
                            plan.processed_output = new
            print(f"\nREASSESSING KURINA OUTPUT AFTER NAMING REPAIR ({fixed} repaired)")
            assess_existing_library(script_dir, library_root=output_root, scope_choice="batch", post_actions=False, expected_plans=expected_plans or ())

    remaining_repairs, remaining_blockers = managed_output_naming_audit(
        script_dir, output_root, profile, titles, manifest
    )
    blockers.extend(remaining_blockers)
    if remaining_repairs:
        blockers.extend(
            f"Naming still differs from canonical convention: {Path(row['source']).name} → {Path(row['destination']).name}"
            for row in remaining_repairs
        )

    policy_reviews = []
    assessment_blockers, known_limitations = _closed_loop_assessment_blockers(
        script_dir, profile, output_root, verification_started, policy_reviews=policy_reviews
    )
    blockers.extend(assessment_blockers)
    if expected_plans is not None:
        blockers.extend(batch_output_identity_blockers(list(expected_plans), output_root))
    if known_limitations:
        print(orange(
            f"◐ Final assessment retains {known_limitations} known pre-flight content limitation(s) "
            "(preferred content absent from source); remux integrity/naming can still pass."
        ))

    # Keep output readable and deterministic. Dedupe repeated blocker strings
    # from the pre/post repair pass without hiding distinct failures.
    unique_blockers: List[str] = []
    seen = set()
    for item in blockers:
        if item not in seen:
            seen.add(item)
            unique_blockers.append(item)

    if unique_blockers:
        print(red("\n⚠ MANAGED OUTPUT VERIFICATION FAILED — REMUX will not be marked successful"))
        for item in unique_blockers[:20]:
            print(red(f"  ⚠ {item}"))
        if len(unique_blockers) > 20:
            print(red(f"  ...and {len(unique_blockers) - 20} more"))
        return RunOutcome("failed", reasons=tuple(unique_blockers))

    if policy_reviews or any(p.policy_issues for p in expected_plans or ()):
        print("Managed files validated. Track policy requires review.")
        return RunOutcome("review_required", reasons=tuple(policy_reviews))
    print(green("\n✓ FINAL ASSESSMENT: managed output naming is canonical and no orphan/PARTIAL MKV remains."))
    return RunOutcome("success_with_limitations" if known_limitations else "success")


def _episode_row_is_naming_only(row: dict) -> bool:
    if row.get("presence") != "PRESENT" or row.get("content") != "COMPLETE":
        return False
    if row.get("normalisation_status") != "NEEDS_NORMALISATION":
        return False
    if row.get("selection_issues") or row.get("critical_issues") or row.get("missing_preferred"):
        return False
    details = [str(x) for x in row.get("normalisation", [])]
    # A translated release must go through managed output, never in-place rename.
    if any(getattr(f.get("plan"), "coordinate", None) for f in row.get("files", [])):
        return False
    return bool(details) and all(msg.startswith("Filename should be ") for msg in details)


def _copy_naming_only_to_output(row: dict, profile: dict) -> Tuple[bool, str]:
    files = row.get("files", [])
    if len(files) != 1:
        return False, "Naming-only copy requires exactly one source file"
    source = Path(files[0]["path"])
    identity = EpisodeIdentity(season=row["season"], episode=row["episode"], title=row.get("title") or "")
    destination = render_output_path(resolve_output_root(source.parent, profile), profile, identity)
    if destination is None:
        return False, "Could not determine canonical output path"
    if destination.exists():
        return False, f"Output already exists: {destination}"
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if destination.stat().st_size != source.stat().st_size:
            destination.unlink(missing_ok=True)
            return False, "Copied file size did not match source"
        return True, f"Prepared naming-corrected copy: {destination}"
    except Exception as exc:
        return False, f"Copy failed: {exc}"


def _fix_assessment_naming_rows(rows: List[dict], profile: dict, network: Optional[Tuple[str, str]], *, selection=None, mkvmerge=None) -> int:
    success = 0
    results, plans = {}, []
    for row in rows:
        files = row.get("files", [])
        if len(files) != 1:
            print(red(f"⚠ S{row['season']:02d}E{row['episode']:02d}: cannot safely fix naming because multiple files are mapped"))
            continue
        source = Path(files[0]["path"])
        canonical = canonical_episode_filename(profile, EpisodeIdentity(season=row["season"], episode=row["episode"], title=row.get("title") or ""))
        if not canonical:
            continue
        if network:
            ok, message = _copy_naming_only_to_output(row, profile)
        else:
            ok, message = safe_rename_file(source, source.with_name(canonical))
        print((green("✓ ") if ok else red("⚠ ")) + message)
        success += int(ok)
        plan = files[0].get("plan")
        if selection and plan:
            plans.append(plan)
            results[str(plan.source)] = ok, message
            if ok:
                plan.processed_output = (render_output_path(resolve_output_root(source.parent, profile), profile,
                                                            plan.identity) if network else source.with_name(canonical))
                selection.bind(plan).compliant = True
    if selection:
        write_batch_integrity_report(processing_reports_dir(profile) / "Naming Fix Integrity.txt", plans,
                                     selection=selection, process_results=results,
                                     verify=_output_verifier(mkvmerge, profile, selection))
    return success


def _refresh_order(script_dir, selection, profile, titles, *, handoff):
    """Recheck the original scope. Never recalculate offsets from just the work queue."""
    prior = selection.inference
    if not prior or not prior.translation:
        return titles
    if not prior.translation.confirmed:
        raise ValueError("Confirm the source numbering in a new assessment before processing.")
    files, _, _ = _assessment_scan_paths(prior.selected_root, profile)
    if set(files) != {m.path for m in prior.mappings.values()}:
        raise ValueError("Selected episode files changed. Reassess the complete source folder.")
    current = load_titles(script_dir, profile) if titles.cache_path else titles
    batch = build_episode_identity_inference(script_dir, prior.selected_root, files, profile, current)
    if not batch.translation or not batch.translation.coordinates:
        raise ValueError("Provider evidence changed. Reassess the release numbering.")
    if not handoff and not batch.translation.matches(prior.translation):
        raise ValueError("Numbering evidence changed after planning. Reassess before writing.")
    confirm_episode_mapping(batch, previous=prior)
    selection.inference = batch
    if not batch.translation.confirmed:
        raise ValueError("The updated provider mapping was not authorised. Reassess before writing.")
    return current


def _order_gate(script_dir, selection, profile, titles, plans, report, *, handoff=False):
    try:
        current = _refresh_order(script_dir, selection, profile, titles, handoff=handoff)
        decision = selection.inference.translation if selection.inference else None
        if not handoff and decision:
            for plan in plans:
                expected = decision.coordinates.get(plan.source)
                if plan.coordinate != expected or (expected and (
                        not plan.identity or (plan.identity.season, plan.identity.episode) != expected.canonical)):
                    raise ValueError("Plan no longer matches the confirmed episode order. Reassess before writing.")
        return current
    except (OSError, ValueError, RuntimeError) as exc:
        for plan in plans:
            plan.numbering_issue = str(exc)
            plan.reviews.append(str(exc))
        write_batch_integrity_report(report, plans, selection=selection, batch_blocked=True)
        return None


def _prepare_assessment_remuxes(script_dir: Path, profile: dict, episode_rows: List[dict], mkvmerge: str, titles: TitleDB, *, selection=None) -> int:
    """Prepare assessment fixes as one integrity-checked batch.

    v0.7.2 invariant: a selected episode may be blocked, but it may never vanish
    from the operation.  If any candidate becomes REVIEW after policy refresh or
    ambiguity resolution, the whole preparation batch is withheld and every
    episode receives an explicit terminal disposition report.
    """
    selection = selection or _assessment_selection(episode_rows)
    verify = _output_verifier(mkvmerge, profile, selection)
    plans: List[EpisodePlan] = []
    for row in episode_rows:
        if row.get("presence") != "PRESENT" or row.get("quality_control") == "PASS" or _episode_row_is_naming_only(row):
            continue
        files = row.get("files", [])
        if len(files) != 1:
            continue
        plan = files[0].get("plan")
        if isinstance(plan, EpisodePlan):
            plans.append(plan)
    if not plans:
        write_batch_integrity_report(processing_reports_dir(profile) / "Assessment Fix Integrity.txt",
                                     [], selection=selection, verify=verify)
        print("No track/content normalisation fixes can be prepared automatically from this assessment.")
        return 0

    previous = selection.inference
    if previous and previous.translation:
        titles = _order_gate(script_dir, selection, profile, titles, plans,
                             processing_reports_dir(profile) / "Assessment Fix Integrity.txt", handoff=True)
        if titles is None:
            return 0
    # Reconstruct the same batch-scoped identity context before any baseline
    # rebuild. Numeric-only identities must survive Assessment → Fix just as
    # they do the main Remux workflow.
    source_paths = [p.source for p in plans]
    try:
        common_root = Path(os.path.commonpath([str(p.parent) for p in source_paths]))
    except (ValueError, OSError):
        common_root = source_paths[0].parent
    episode_inference = selection.inference or build_episode_identity_inference(script_dir, common_root, source_paths, profile, titles)

    manual_refresh = _track_decision_refresh_requested(profile)
    source_origin_refresh = batch_includes_series_origin(plans)
    changed_order = (previous and previous.translation and
                     not episode_inference.translation.matches(previous.translation))
    baseline_choice_review = manual_refresh or source_origin_refresh or bool(changed_order)
    variant_review_complete = True
    # Fresh evidence is required at the Assessment → Fix boundary. Never
    # substitute a stale track number if the source has changed since review.
    for plan in plans:
        if any(not grant.compatible(plan, profile) for grant in plan.decisions):
            baseline_choice_review = True
        if plan.source_json is None or not plan.source.is_file():
            continue
        try:
            current = identify_mkv(mkvmerge, plan.source)
        except Exception as exc:
            plan.reviews.append(f"Cannot recheck assessed tracks: {exc}")
            plan.source_json = None
            continue
        if current != plan.source_json:
            plan.source_json = current
            baseline_choice_review = True
    if baseline_choice_review:
        output_root_for_review = resolve_output_root(plans[0].source.parent, profile)
        plans = rebuild_plans_for_baseline_choice_review(
            plans, profile, titles, output_root_for_review, episode_inference=episode_inference
        )
        print("\n" + "=" * 74)
        print(" SERIES BASELINE — VALIDATE TRACK SOURCES" if any(p.decisions for p in plans)
              else " SERIES BASELINE — RECONFIRM TRACK SOURCES")
        print("=" * 74)
        if manual_refresh and not source_origin_refresh:
            print("You requested a fresh track/source review for this series in Settings.")
        elif source_origin_refresh:
            print("This preparation batch includes the first episode of the series.")
        else:
            print("Assessment evidence changed. Checking affected choices again.")
        print("Current Assessment choices carry forward where evidence matches.")
        print("Kurina is ignoring older remembered choices for competing candidates.")
        print("It will also review source variants that occur in")
        print("different episodes before any output is prepared.")
        variant_review_complete = review_subtitle_source_variants(plans, profile)

    resolve_batch_ambiguities(plans, profile, reuse_saved_preferences=not baseline_choice_review)
    updated = {p.observation_id: p for p in plans if p.observation_id}
    for row in episode_rows:
        for entry in row.get("files", []):
            prior = entry.get("plan")
            if prior and prior.observation_id in updated:
                entry["plan"] = updated[prior.observation_id]
    if baseline_choice_review and variant_review_complete and not any(p.ambiguities for p in plans):
        _clear_track_decision_refresh(profile)

    output_root = resolve_output_root(plans[0].source.parent, profile)
    report_dir = processing_reports_dir(profile)
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    fix_dir = report_dir / f"Assessment Fix — {stamp}"
    fix_dir.mkdir(parents=True, exist_ok=True)
    log_path = fix_dir / "Processing Log.txt"
    integrity_path = fix_dir / "Batch Integrity.txt"

    _check_planned_tracks(selection, plans, profile)
    blocked = [p for p in plans if p.status == "REVIEW"]
    targets = [p for p in plans if p.status in {"READY", "INCOMPLETE"}]
    if blocked:
        print_batch_blocked(plans, context="assessment fix")
        write_batch_integrity_report(integrity_path, plans, selection=selection, verify=verify, batch_blocked=True)
        with log_path.open("w", encoding="utf-8") as lf:
            lf.write("BATCH BLOCKED — no media was processed.\n")
            lf.write("Kurina will not silently prepare a partial subset when a selected episode requires review.\n\n")
            for plan in blocked:
                lf.write(f"BLOCKED: {episode_label(plan)} — {_plan_terminal_reason(plan)}\n")
        print(f"Batch integrity report: {integrity_path}")
        return 0

    if not targets:
        write_batch_integrity_report(integrity_path, plans, selection=selection, verify=verify, verification_clean=True)
        print("No track/content normalisation fixes remain after review.")
        return 0

    print(f"\nKurina will remux/normalise {len(targets)} episode(s) into: {output_root}")
    if input("Type REMUX to continue: ").strip() != "REMUX":
        write_batch_integrity_report(integrity_path, plans, selection=selection, verify=verify, cancelled=True)
        print("Cancelled. Existing library files were left untouched.")
        return 0

    if _order_gate(script_dir, selection, profile, titles, plans, integrity_path) is None:
        return 0
    manifest = load_manifest(output_root, profile)
    collisions = []
    for plan in targets:
        reason = managed_output_identity_conflict(plan, manifest)
        if reason:
            collisions.append((plan, reason))
    if collisions:
        print(red("\n⚠ Managed-output identity collision detected. Nothing will be replaced."))
        for plan, reason in collisions[:10]:
            print(red(f"  ⚠ {episode_label(plan)} — {reason}"))
        collision_sources = {str(plan.source): reason for plan, reason in collisions}
        process_results = {
            str(plan.source): (False, collision_sources.get(str(plan.source), "Batch blocked by managed-output identity collision"))
            for plan in targets
        }
        write_batch_integrity_report(
            integrity_path, plans, selection=selection, verify=verify, process_results=process_results,
            verification_clean=False,
            integrity_blockers=[reason for _plan, reason in collisions],
        )
        print(f"Batch integrity report: {integrity_path}")
        return 0

    preserved_before = managed_output_snapshot(output_root)
    success = 0
    process_results: Dict[str, Tuple[bool, str]] = {}
    preservation_failure = False
    with log_path.open("w", encoding="utf-8") as lf:
        def log(msg: str) -> None:
            print(msg)
            lf.write(msg + "\n")
            lf.flush()

        for index, plan in enumerate(targets):
            action = "replace" if plan.output and plan.output.exists() else "skip"
            try:
                if plan.copy_only:
                    ok = copy_compliant_plan(mkvmerge, plan, profile, log, output_root=output_root, manifest=manifest, conflict_action=action)
                else:
                    assert_plan_destination_is_managed(plan, output_root, action)
                    ok = process_plan(mkvmerge, plan, profile, log, output_root=output_root, manifest=manifest, conflict_action=action)
                process_results[str(plan.source)] = (
                    bool(ok),
                    "validated managed output created" if ok else "media processing/validation did not complete successfully",
                )
                if ok:
                    success += 1
                missing_siblings = missing_preserved_outputs(
                    preserved_before, [p.output for p in targets if p.output is not None]
                )
                if missing_siblings:
                    preservation_failure = True
                    log("CRITICAL OUTPUT PRESERVATION FAILURE: a pre-existing managed episode disappeared.")
                    for missing in missing_siblings[:10]:
                        log(f"  - {missing}")
                    log("Batch stopped immediately. Existing sibling episodes must never be removed by a partial batch.")
                    for remaining in targets[index + 1:]:
                        process_results[str(remaining.source)] = (
                            False,
                            "not processed because the batch stopped after an output-preservation failure",
                        )
                    break
            except Exception as exc:
                message = f"FAILED INTERNAL ERROR: {type(exc).__name__}: {exc}"
                process_results[str(plan.source)] = (False, message)
                log(message)

    processing_complete = success == len(targets) and not preservation_failure
    print(f"Remuxed/normalised {success}/{len(targets)} media file(s). Log: {log_path}")

    verification_clean = False
    if success:
        try:
            verification_clean = closed_loop_remux_verification(
                script_dir, output_root, profile, titles, manifest, expected_plans=plans
            )
        except Exception as exc:
            print(red(f"\n⚠ MANAGED OUTPUT VERIFICATION ERROR: {type(exc).__name__}: {exc}"))
            verification_clean = RunOutcome("failed", reasons=(str(exc),))

    identity_blockers = batch_output_identity_blockers(plans, output_root) if success else []
    if not processing_complete:
        identity_blockers.append("Processing incomplete or managed output preservation failed")
    summary = write_batch_integrity_report(
        integrity_path,
        plans, selection=selection, verify=verify,
        process_results=process_results,
        verification_clean=verification_clean,
        integrity_blockers=identity_blockers,
    )

    final_success = processing_complete and verification_clean and summary.complete

    if final_success:
        print(green(f"\n✓ ASSESSMENT FIX — {summary.verdict}"))
    else:
        print(red("\n⚠ ASSESSMENT FIX NEEDS ATTENTION — Kurina has not certified this batch as complete."))
        if identity_blockers:
            for item in identity_blockers[:20]:
                print(red(f"  ⚠ {item}"))
    print(f"Batch integrity report: {integrity_path}")
    return success if final_success else 0

def assessment_post_actions(*, script_dir: Path, profile: dict, library_root: Path,
                            network: Optional[Tuple[str, str]], episode_rows: List[dict],
                            missing_pairs: List[Tuple[int, int]], extra_review: List[dict],
                            report: Path, mkvmerge: str, scope_choice: str, titles: TitleDB, selection=None) -> RunOutcome:
    """Keep the assessment context alive until the user explicitly leaves it."""
    selection = selection or _assessment_selection(episode_rows, extra_review)
    naming_action_done = False
    while True:
        needs_work = [r for r in episode_rows if r.get("quality_control") == "NEEDS_WORK"]
        critical = [r for r in episode_rows if r.get("quality_control") == "CRITICAL"]
        naming_only = [r for r in needs_work if _episode_row_is_naming_only(r)]
        ambiguity_plans: List[EpisodePlan] = []
        preparable_plans: List[EpisodePlan] = []
        blocked_preparation_plans: List[EpisodePlan] = []
        for row in episode_rows:
            if row.get("presence") != "PRESENT" or _episode_row_is_naming_only(row):
                continue
            files = row.get("files", [])
            if len(files) != 1:
                continue
            plan = files[0].get("plan")
            if not isinstance(plan, EpisodePlan):
                continue
            if plan.ambiguities:
                ambiguity_plans.append(plan)
            if plan.status in {"READY", "INCOMPLETE"}:
                preparable_plans.append(plan)
            elif plan.status == "REVIEW":
                blocked_preparation_plans.append(plan)
        healthy = not missing_pairs and not needs_work and not critical and not extra_review

        print("\nASSESSMENT ACTIONS")
        actions: List[Tuple[str, str]] = []
        if healthy:
            actions.extend([
                ("report", "Show assessment report"),
                ("different", "Choose a different target"),
                ("back", "Back to Main Menu"),
            ])
        else:
            if naming_only and not naming_action_done:
                actions.append(("name", f"Fix naming issues ({len(naming_only)})"))
            if ambiguity_plans:
                count = sum(len(p.ambiguities) for p in ambiguity_plans)
                actions.append(("ambiguity", f"Resolve track ambiguity ({count} decision pattern(s) pending)"))
            # v0.7.2 batch-integrity rule: do not offer a partial preparation when
            # another selected episode is already known to be REVIEW. A blocked
            # episode may stop the batch, but it may never silently disappear.
            if ambiguity_plans and all(p.ambiguities for p in blocked_preparation_plans):
                actions.append(("prepare", "Remux / resolve pending track decisions before processing"))
            elif preparable_plans and not blocked_preparation_plans:
                actions.append(("prepare", f"Remux / normalise {len(preparable_plans)} episode(s) to Kurina Output"))
            elif preparable_plans and blocked_preparation_plans:
                actions.append(("blockers", f"Show preparation blockers ({len(blocked_preparation_plans)} episode(s))"))
            actions.append(("report", "Show assessment report"))
            manual_recheck_useful = naming_action_done or bool(critical) or bool(extra_review)
            if manual_recheck_useful:
                actions.append(("reassess", "Recheck this same target after manual/file changes"))
            actions.extend([
                ("different", "Choose a different target"),
                ("back", "Back to Main Menu"),
            ])

        for idx, (_key, label) in enumerate(actions, start=1):
            print(f"  {idx} — {label}")
        raw = input("\nChoose: ").strip()
        try:
            key = actions[int(raw)-1][0]
        except (ValueError, IndexError):
            print("Invalid selection.")
            continue

        if key == "blockers":
            print_batch_blocked(blocked_preparation_plans, context="assessment preparation")
            print("Resolve the listed issue(s), change the relevant series/source policy, or obtain a better source before preparing this selected batch.")
            continue
        if key == "report":
            _open_file(report)
            print(f"Report opened: {report}")
            continue
        if key == "reassess":
            print(f"\nReassessing the same target: {library_root}")
            return assess_existing_library(script_dir, library_root=library_root, scope_choice=scope_choice)
        if key == "different":
            return assess_existing_library(script_dir)
        if key == "back":
            return selection.outcome if selection.outcome is not None else RunOutcome("review_required")
        if key == "name":
            if network:
                print(f"\n{len(naming_only)} naming-only issue(s) will be prepared with corrected names in Kurina Output; the network library remains untouched.")
                if input("Prepare those corrected copies? [Y/n]: ").strip().lower() in {"", "y", "yes"}:
                    fixed = _fix_assessment_naming_rows(naming_only, profile, network, selection=selection, mkvmerge=mkvmerge)
                    naming_action_done = fixed > 0
            else:
                print(f"\n{len(naming_only)} naming-only issue(s) can be renamed in place without remuxing.")
                print("Kurina will never overwrite an existing filename; case-only changes use a rollback-safe temporary rename.")
                if input("Rename those files now? [y/N]: ").strip().lower() in {"y", "yes"}:
                    fixed = _fix_assessment_naming_rows(naming_only, profile, network, selection=selection, mkvmerge=mkvmerge)
                    naming_action_done = fixed > 0
            print("Kurina can now recheck this same target to verify the filename change.")
            continue
        if key == "ambiguity":
            # Rebuild object list after de-duplicating by identity.
            seen = set(); plans = []
            for p in ambiguity_plans:
                if id(p) not in seen:
                    seen.add(id(p)); plans.append(p)
            resolve_batch_ambiguities(plans, profile)
            remaining = sum(len(p.ambiguities) for p in plans)
            if remaining == 0:
                print(green("✓ Ambiguity decisions are resolved in this assessment session."))
                print("Kurina can now offer the explicit remux/normalisation action where no other blockers remain.")
            else:
                print(orange(f"◐ {remaining} ambiguity decision(s) remain unresolved."))
            continue
        if key == "prepare":
            success = _prepare_assessment_remuxes(script_dir, profile, episode_rows, mkvmerge, titles, selection=selection)
            if success:
                output_root = resolve_output_root(library_root, profile)
                print(green("✓ Remux/normalisation complete. Kurina verified the managed output automatically."))
                post_fix_completion_menu(profile, output_root)
                return selection.outcome
            continue


def choose_existing_output_action(plan: EpisodePlan) -> Optional[str]:
    assert plan.output is not None
    if not plan.output.exists():
        return "skip"  # 'skip' only skips when a destination actually exists.
    print(f"\nAn output already exists for {episode_label(plan)}:")
    print(f"  {plan.output}")
    print("\nHow should Kurina proceed?")
    print("  1 — Replace previous version (new file is fully validated first)")
    print("  2 — Keep both versions (new copy goes under _Versions)")
    print("  3 — Skip / cancel")
    choice = input("\nChoose: ").strip()
    if choice == "1":
        return "replace"
    if choice == "2":
        return "keep_both"
    return None


def audit_fixed_library(script_dir: Path) -> int:
    mkvmerge = find_mkvmerge()
    if not mkvmerge:
        print("\nERROR: mkvmerge was not found. MKVToolNix must be installed in /Applications.")
        return 0

    profile, parent, output_root = select_folder_profile_and_output(script_dir, "FIXED-library audit")
    if profile is None or parent is None or output_root is None:
        print("Cancelled. Nothing was changed.")
        return 0
    try:
        titles = load_titles(script_dir, profile)
    except Exception as exc:
        print(f"\nERROR loading metadata: {exc}")
        return 0
    if not output_root.exists():
        print(f"\nNo managed FIXED folder exists yet:\n  {output_root}")
        return 0

    manifest = load_manifest(output_root, profile)
    all_paths = sorted(p for p in output_root.rglob("*") if p.is_file())
    ignored_names = {MANIFEST_FILENAME, ".DS_Store"}
    candidates = [p for p in all_paths if p.name not in ignored_names and not p.name.endswith(".tmp")]

    rows: List[dict] = []
    by_key: Dict[str, List[dict]] = {}
    misplaced_non_mkv: List[Path] = []
    archived: List[Path] = []

    versions_root = output_root / VERSIONS_DIRNAME
    for path in candidates:
        if path_is_inside(path, versions_root):
            if path.suffix.lower() == ".mkv":
                archived.append(path)
            else:
                misplaced_non_mkv.append(path)
            continue
        if path.suffix.lower() != ".mkv":
            misplaced_non_mkv.append(path)
            continue
        if path.name.endswith(".PARTIAL.mkv"):
            rows.append({"path": path, "key": "", "status": "PARTIAL", "issues": ["Incomplete .PARTIAL output is present"]})
            continue
        try:
            data = identify_mkv(mkvmerge, path)
            plan = build_plan(path, data, profile, titles, output_root)
        except Exception as exc:
            rows.append({"path": path, "key": "", "status": "INVALID", "issues": [f"Could not inspect MKV: {exc}"]})
            continue

        key = episode_key(plan)
        issues: List[str] = []
        managed = False
        if plan.output is None or key == "UNKNOWN":
            issues.append("Could not identify this file as a valid episode for the active profile")
        else:
            if path.resolve() != plan.output.resolve():
                try:
                    expected = plan.output.relative_to(output_root)
                except ValueError:
                    expected = plan.output
                issues.append(f"Wrong filename/location; expected {expected}")
            issues.extend(target_structure_problems(plan, profile, require_filename=False))

            node = manifest.get("episodes", {}).get(key, {})
            canonical = node.get("canonical") if isinstance(node, dict) else None
            if isinstance(canonical, dict) and Path(str(canonical.get("output_path") or "")).resolve() == path.resolve():
                source_path = Path(str(canonical.get("source_path") or ""))
                if source_path.exists():
                    try:
                        src_data = identify_mkv(mkvmerge, source_path)
                        src_plan = build_plan(source_path, src_data, profile, titles, output_root)
                        ok, deep_problems = validate_output(mkvmerge, src_plan, profile, path)
                        if not ok:
                            issues.extend(f"Deep validation: {x}" for x in deep_problems)
                    except Exception as exc:
                        issues.append(f"Deep validation against recorded source failed: {exc}")
                managed = True
            else:
                managed = False

        status = "INVALID" if issues else ("INCOMPLETE" if plan.incomplete else "VALID")
        row = {"path": path, "key": key, "status": status, "issues": issues, "managed": managed}
        rows.append(row)
        if key != "UNKNOWN":
            by_key.setdefault(key, []).append(row)

    # Duplicate canonical episodes are invalid even if each file individually looks good.
    for key, grouped in by_key.items():
        if len(grouped) > 1:
            names = ", ".join(r["path"].name for r in grouped)
            for row in grouped:
                row["status"] = "INVALID"
                row["issues"].append(f"Duplicate canonical episode {key}: {names}")

    valid = [r for r in rows if r["status"] == "VALID"]
    incomplete_rows = [r for r in rows if r["status"] == "INCOMPLETE"]
    invalid = [r for r in rows if r["status"] == "INVALID"]
    partial = [r for r in rows if r["status"] == "PARTIAL"]
    unmanaged_valid = [r for r in valid if not r.get("managed", False)]

    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    report = script_dir / "Reports" / f"AUDIT_{profile['profile_name']}_{stamp}.txt"
    lines = [
        f"{APP_NAME} v{APP_VERSION} FIXED-library audit",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"Profile: {profile['profile_name']}",
        f"Parent: {parent}",
        f"FIXED: {output_root}",
        f"VALID: {len(valid)} | INCOMPLETE: {len(incomplete_rows)} | INVALID: {len(invalid)} | PARTIAL: {len(partial)} | MISPLACED: {len(misplaced_non_mkv)} | ARCHIVED: {len(archived)}",
        f"VALID but not in Kurina manifest: {len(unmanaged_valid)}",
        "",
    ]
    for row in rows:
        rel = row["path"].relative_to(output_root)
        managed_text = "managed" if row.get("managed", False) else "unmanaged"
        lines.append(f"[{row['status']}] {rel} ({managed_text})")
        for issue in row["issues"]:
            lines.append(f"  - {issue}")
        lines.append("")
    for path in misplaced_non_mkv:
        lines.append(f"[MISPLACED] {path.relative_to(output_root)} — unexpected non-MKV file")
    if misplaced_non_mkv:
        lines.append("")
    for path in archived:
        lines.append(f"[ARCHIVED] {path.relative_to(output_root)}")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n" + "-" * 74)
    print("FIXED-library audit complete — nothing was modified.")
    print(f"VALID {len(valid)} / INCOMPLETE {len(incomplete_rows)} / INVALID {len(invalid)} / PARTIAL {len(partial)} / MISPLACED {len(misplaced_non_mkv)} / ARCHIVED {len(archived)}")
    if unmanaged_valid:
        print(f"{len(unmanaged_valid)} valid file(s) pre-date the manifest or were added manually; they are labelled UNMANAGED, not deleted.")
    print(f"Audit report: {report}")
    print("-" * 74)
    return 0


def processing_history_menu(script_dir: Path) -> int:
    profile, parent, output_root = select_folder_profile_and_output(script_dir, "processing-history review")
    if profile is None or parent is None or output_root is None:
        return 0
    manifest = load_manifest(output_root, profile)
    episodes = manifest.get("episodes", {})
    if not episodes:
        print(f"\nNo Kurina processing history exists yet in:\n  {output_root}")
        return 0
    print("\n" + "=" * 74)
    print(f" PROCESSING HISTORY — {profile['profile_name']}")
    print("=" * 74)
    for key in sorted(episodes):
        node = episodes[key]
        canonical = node.get("canonical") if isinstance(node, dict) else None
        if isinstance(canonical, dict):
            print(f"\n{key} — canonical")
            print(f"  Processed: {canonical.get('processed_at')} with v{canonical.get('app_version')}")
            print(f"  Source:    {canonical.get('source_path')}")
            print(f"  Output:    {canonical.get('output_path')}")
            quality = str(canonical.get("quality_status") or "complete").upper()
            print(f"  Quality:   {quality}")
            missing = canonical.get("missing_preferred", [])
            if isinstance(missing, list) and missing:
                print(f"  Missing:   {'; '.join(str(x) for x in missing)}")
        history = node.get("history", []) if isinstance(node, dict) else []
        retained = [h for h in history if isinstance(h, dict) and h.get("retained", False)]
        replaced = [h for h in history if isinstance(h, dict) and not h.get("retained", False)]
        if retained:
            print(f"  Alternate retained versions: {len(retained)}")
            for h in retained:
                print(f"    - {h.get('processed_at')} → {h.get('output_path')}")
        if replaced:
            print(f"  Replaced historical versions: {len(replaced)}")
    print(f"\nManifest: {manifest_path(output_root)}")
    return 0



# ---------- read-only orphan / incomplete episode recovery ----------

_FFMPEG_CANDIDATES = [
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/usr/bin/ffmpeg",
]
_RECOVERY_PROBE_CACHE: Dict[Tuple[str, int, int], dict] = {}
_RECOVERY_HASH_CACHE: Dict[Tuple[str, int, int, int], str] = {}


def find_ffmpeg() -> Optional[str]:
    """Return an ffmpeg executable when available.

    Recovery does not require ffmpeg for manifest-based provenance.  When it is
    present, Kurina can additionally compare the actual video packet stream of
    an orphan against surviving source/reference episodes without re-encoding.
    """
    from_path = shutil.which("ffmpeg")
    if from_path:
        return from_path
    for candidate in _FFMPEG_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def has_incomplete_finder_tag(path: Path) -> bool:
    """Best-effort read of Kurina's Finder quality tag; never writes xattrs."""
    if sys.platform != "darwin":
        return False
    try:
        raw = _macos_read_xattr(path, "com.apple.metadata:_kMDItemUserTags")
        tags = plistlib.loads(raw) if raw else []
        if not isinstance(tags, list):
            return False
        names = {str(tag).split("\n", 1)[0] for tag in tags}
        return bool({INCOMPLETE_FINDER_TAG, LEGACY_INCOMPLETE_FINDER_TAG} & names)
    except Exception:
        return False


def recovery_manifest_paths(target: Path, profile: dict) -> List[Path]:
    """Find historical manifests around an old output plus the current workspace."""
    candidates: List[Path] = []
    current = target.resolve()
    for _ in range(7):
        candidates.append(current / MANIFEST_FILENAME)
        if current.parent == current:
            break
        current = current.parent
    try:
        candidates.extend(target.rglob(MANIFEST_FILENAME))
    except OSError:
        pass
    try:
        candidates.append(resolve_output_root(target, profile) / MANIFEST_FILENAME)
    except Exception:
        pass
    try:
        candidates.append(persistent_manifest_path(profile))
    except Exception:
        pass

    result: List[Path] = []
    seen = set()
    for path in candidates:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key in seen or not path.exists() or not path.is_file():
            continue
        seen.add(key)
        result.append(path)
    return result


def recovery_manifest_records(paths: Iterable[Path]) -> List[dict]:
    """Flatten canonical/history processing records without mutating manifests."""
    records: List[dict] = []
    seen = set()
    for manifest_file in paths:
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        episodes = data.get("episodes", {}) if isinstance(data, dict) else {}
        if not isinstance(episodes, dict):
            continue
        for node in episodes.values():
            if not isinstance(node, dict):
                continue
            raw_records = []
            canonical = node.get("canonical")
            if isinstance(canonical, dict):
                raw_records.append(canonical)
            history = node.get("history", [])
            if isinstance(history, list):
                raw_records.extend(item for item in history if isinstance(item, dict))
            for record in raw_records:
                identity = (record.get("season"), record.get("episode"), record.get("absolute"))
                signature = (
                    identity,
                    str(record.get("output_path") or ""),
                    str(record.get("source_path") or ""),
                    record.get("output_size"),
                )
                if signature in seen:
                    continue
                seen.add(signature)
                copy = dict(record)
                copy["_manifest_path"] = str(manifest_file)
                records.append(copy)
    return records


def recovery_processing_report_records(script_dir: Path, profile: dict) -> List[dict]:
    """Recover historical episode→filename provenance from Kurina processing logs.

    Older builds did not mirror the processing manifest into Application Support,
    but their text Processing Logs often survive there.  They contain the exact
    canonical long filename Kurina intended before an SMB server potentially
    exposed it through a mangled 8.3 alias.  Treat these rows as provenance only;
    no size/content claim is inferred from a text log.
    """
    roots: List[Path] = [processing_reports_dir(profile)]

    # v0.6.2.1 deliberately split metadata identity from the yearless library
    # name. Historical reports may therefore live under either `Sugar` or
    # `Sugar (2024)`. Search each exact identity-derived report container.
    names = {
        safe_series_folder_name(display_series_name(profile)),
        safe_series_folder_name(str(profile.get("show_name") or "")),
        safe_series_folder_name(str(profile.get("profile_name") or "")),
    }
    for name in names:
        if name and name != "Series":
            roots.append(reports_dir() / name / "Processing")

    # A few very old portable builds kept reports beside the application. Search
    # only likely series folders, never arbitrary user media.
    legacy_reports = script_dir / "Reports"
    for name in names:
        if name and name != "Series":
            roots.append(legacy_reports / name / "Processing")

    logs: List[Path] = []
    seen_logs = set()
    for root in roots:
        if not root.exists():
            continue
        try:
            candidates = list(root.rglob("Processing Log.txt"))
        except OSError:
            candidates = []
        for log in candidates:
            try:
                key = str(log.resolve())
            except OSError:
                key = str(log)
            if key not in seen_logs:
                seen_logs.add(key)
                logs.append(log)

    records: List[dict] = []
    seen = set()
    # Current logs use the Unicode arrow; accept ASCII arrows as well so this
    # remains backwards compatible with hand-copied/older diagnostic logs.
    pattern = re.compile(
        r"(?:→|->)\s*S0*(\d{1,2})E0*(\d{1,3})\s*(?:→|->)\s*(.+?\.mkv)\s*$",
        re.IGNORECASE,
    )
    for log in logs:
        try:
            text = log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            match = pattern.search(line)
            if not match:
                continue
            season, episode = int(match.group(1)), int(match.group(2))
            output_name = match.group(3).strip()
            signature = (season, episode, output_name.casefold())
            if signature in seen:
                continue
            seen.add(signature)
            records.append({
                "season": season,
                "episode": episode,
                "output_path": output_name,
                "_report_path": str(log),
                "_provenance": "processing-report",
            })
    return records


def _recovery_manifest_fingerprint_evidence(path: Path, records: List[dict], titles: TitleDB) -> List[RecoveryEvidence]:
    """Match future orphan files against Kurina's persistent sampled fingerprint."""
    fingerprint = lightweight_file_fingerprint(path)
    if not fingerprint:
        return []
    matches: List[RecoveryIdentity] = []
    for record in records:
        if str(record.get("output_fingerprint") or "") != fingerprint:
            continue
        identity = _recovery_identity_from_record(record, titles)
        if identity is not None:
            matches.append(identity)
    unique = {item.key: item for item in matches}
    if len(unique) != 1:
        return []
    identity = next(iter(unique.values()))
    return [RecoveryEvidence(identity, 100, f"Persistent Kurina file fingerprint exactly matches {identity.code}", "output-fingerprint")]


def _recovery_identity_from_record(record: dict, titles: TitleDB) -> Optional[RecoveryIdentity]:
    try:
        season = int(record.get("season"))
        episode = int(record.get("episode"))
    except (TypeError, ValueError):
        return None
    if season < 0 or episode <= 0:
        return None
    absolute = record.get("absolute")
    try:
        absolute = int(absolute) if absolute is not None else None
    except (TypeError, ValueError):
        absolute = None
    title = str(record.get("title") or titles.by_season_episode.get((season, episode), "") or "").strip()
    return RecoveryIdentity(season=season, episode=episode, title=title, absolute=absolute)


def _recovery_identity_from_filename(path: Path, profile: dict, titles: TitleDB) -> Optional[RecoveryIdentity]:
    plan = EpisodePlan(source=path)
    identify_episode(path, profile, titles, plan)
    if plan.identity.season is None or plan.identity.episode is None:
        return None
    # Filename parsing may add review text for a release-folder mismatch.  The
    # episodic token itself is still usable recovery evidence, but a complete
    # absence of identity is never guessed around.
    title = plan.identity.title or titles.by_season_episode.get((plan.identity.season, plan.identity.episode), "")
    return RecoveryIdentity(
        season=int(plan.identity.season),
        episode=int(plan.identity.episode),
        title=str(title or "").strip(),
        absolute=plan.identity.absolute,
    )


def _recovery_probe(mkvmerge: str, path: Path) -> dict:
    try:
        st = path.stat()
        key = (str(path.resolve()), int(st.st_size), int(st.st_mtime_ns))
    except OSError:
        return identify_mkv(mkvmerge, path)
    if key not in _RECOVERY_PROBE_CACHE:
        _RECOVERY_PROBE_CACHE[key] = identify_mkv(mkvmerge, path)
    return _RECOVERY_PROBE_CACHE[key]


def _recovery_duration_seconds(data: dict) -> Optional[float]:
    props = data.get("container", {}).get("properties", {}) if isinstance(data, dict) else {}
    raw = props.get("duration") if isinstance(props, dict) else None
    try:
        value = float(raw)
        if value > 10_000_000:  # mkvmerge normally reports nanoseconds.
            value /= 1_000_000_000.0
        if value > 0:
            return value
    except (TypeError, ValueError):
        pass
    for text in props.get("other_duration", []) if isinstance(props, dict) else []:
        match = re.search(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", str(text))
        if not match:
            continue
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2))
        seconds = float(match.group(3))
        return hours * 3600 + minutes * 60 + seconds
    return None


def _recovery_video_signature(data: dict) -> dict:
    for item in data.get("tracks", []) if isinstance(data, dict) else []:
        if not isinstance(item, dict) or item.get("type") != "video":
            continue
        props = item.get("properties", {}) if isinstance(item.get("properties"), dict) else {}
        return {
            "codec": str(item.get("codec") or item.get("codec_id") or ""),
            "dimensions": str(props.get("pixel_dimensions") or props.get("display_dimensions") or ""),
            "uid": str(props.get("uid") or item.get("uid") or ""),
            "default_duration": str(props.get("default_duration") or ""),
        }
    return {"codec": "", "dimensions": "", "uid": "", "default_duration": ""}


def _recovery_embedded_text(data: dict) -> str:
    values: List[str] = []
    props = data.get("container", {}).get("properties", {}) if isinstance(data, dict) else {}
    title = str(props.get("title") or "") if isinstance(props, dict) else ""
    if title:
        values.append(title)
    for item in data.get("tracks", []) if isinstance(data, dict) else []:
        props = item.get("properties", {}) if isinstance(item, dict) else {}
        name = str(props.get("track_name") or "") if isinstance(props, dict) else ""
        if name:
            values.append(name)

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if str(key).lower() in {"name", "title", "string", "value"} and isinstance(child, str):
                    values.append(child)
                else:
                    walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(data.get("chapters", []))
    walk(data.get("global_tags", []))
    return " | ".join(values)


def _recovery_embedded_title_evidence(data: dict, titles: TitleDB) -> List[RecoveryEvidence]:
    text = normalise_text(_recovery_embedded_text(data))
    if not text:
        return []
    matches: List[RecoveryIdentity] = []
    for pair, title in titles.by_season_episode.items():
        norm = normalise_text(title)
        if len(norm) < 6:
            continue
        if norm in text:
            absolute = next((a for a, row in titles.by_absolute.items() if row[:2] == pair), None)
            matches.append(RecoveryIdentity(pair[0], pair[1], title, absolute))
    unique = {item.key: item for item in matches}
    if len(unique) != 1:
        return []
    identity = next(iter(unique.values()))
    return [RecoveryEvidence(identity, 84, f"Embedded Matroska metadata contains the exact episode title for {identity.code}", "embedded-title")]


def _recovery_packet_hash(ffmpeg: str, path: Path, duration: Optional[float], position: int) -> str:
    """Hash a tiny stream-copy window of video packets; no frame is re-encoded."""
    try:
        st = path.stat()
        key = (str(path.resolve()), int(st.st_size), int(st.st_mtime_ns), int(position))
    except OSError:
        return ""
    if key in _RECOVERY_HASH_CACHE:
        return _RECOVERY_HASH_CACHE[key]
    if duration and duration > 30:
        fraction = 0.53 if position == 1 else 0.27
        start = max(5.0, min(duration - 8.0, duration * fraction))
    else:
        start = 5.0 if position == 1 else 1.0
    base = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}",
        "-i", str(path), "-map", "0:v:0", "-c:v", "copy", "-an", "-sn", "-dn",
        "-t", "3.0",
    ]
    commands = [
        base + ["-f", "hash", "-hash", "sha256", "-"],
        base + ["-f", "md5", "-"],
    ]
    value = ""
    for command in commands:
        try:
            proc = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
            )
        except Exception:
            continue
        if proc.returncode != 0:
            continue
        line = next((line.strip() for line in proc.stdout.splitlines() if "=" in line), "")
        if line:
            value = line.split("=", 1)[1].strip().lower()
            break
    _RECOVERY_HASH_CACHE[key] = value
    return value


def _recovery_reference_rows(
    target: Path,
    profile: dict,
    titles: TitleDB,
    records: List[dict],
    extra_root: Optional[Path] = None,
) -> List[dict]:
    rows: List[dict] = []
    seen = set()

    def add(path: Path, identity: Optional[RecoveryIdentity], origin: str) -> None:
        if identity is None or not path.exists() or not path.is_file() or path.suffix.lower() not in SUPPORTED_MEDIA_EXTENSIONS:
            return
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key in seen:
            return
        seen.add(key)
        rows.append({"path": path, "identity": identity, "origin": origin})

    for record in records:
        identity = _recovery_identity_from_record(record, titles)
        source = str(record.get("source_path") or "").strip()
        if source:
            add(Path(source).expanduser(), identity, "recorded source")
        output = str(record.get("output_path") or "").strip()
        if output:
            add(Path(output).expanduser(), identity, "recorded output")

    roots = [target]
    if extra_root is not None:
        roots.append(extra_root)
    for root in roots:
        try:
            files = discover_media_files(root)
        except OSError:
            files = []
        for path in files:
            add(path, _recovery_identity_from_filename(path, profile, titles), "selected reference folder" if root == extra_root else "named local episode")
    return rows


def _recovery_content_evidence(
    mkvmerge: str,
    ffmpeg: Optional[str],
    orphan: Path,
    orphan_data: dict,
    references: List[dict],
) -> List[RecoveryEvidence]:
    """Compare the orphan to known-identity media using read-only signatures."""
    orphan_video = _recovery_video_signature(orphan_data)
    orphan_duration = _recovery_duration_seconds(orphan_data)
    uid_matches: List[RecoveryIdentity] = []
    candidates: List[Tuple[dict, dict, Optional[float]]] = []

    for row in references:
        ref_path = row["path"]
        try:
            if ref_path.resolve() == orphan.resolve():
                continue
        except OSError:
            pass
        try:
            ref_data = _recovery_probe(mkvmerge, ref_path)
        except Exception:
            continue
        ref_video = _recovery_video_signature(ref_data)
        ref_duration = _recovery_duration_seconds(ref_data)
        if orphan_video.get("uid") and ref_video.get("uid") and orphan_video["uid"] == ref_video["uid"]:
            uid_matches.append(row["identity"])
            continue
        if orphan_video.get("codec") and ref_video.get("codec") and orphan_video["codec"] != ref_video["codec"]:
            continue
        if orphan_video.get("dimensions") and ref_video.get("dimensions") and orphan_video["dimensions"] != ref_video["dimensions"]:
            continue
        if orphan_duration is not None and ref_duration is not None and abs(orphan_duration - ref_duration) > 2.0:
            continue
        candidates.append((row, ref_data, ref_duration))

    uid_unique = {item.key: item for item in uid_matches}
    if len(uid_unique) == 1:
        identity = next(iter(uid_unique.values()))
        return [RecoveryEvidence(identity, 99, f"Matroska video Track UID exactly matches a known {identity.code} source/reference", "video-track-uid")]

    if not ffmpeg or not candidates:
        return []

    orphan_mid = _recovery_packet_hash(ffmpeg, orphan, orphan_duration, 1)
    if not orphan_mid:
        return []
    midpoint_matches: List[Tuple[RecoveryIdentity, Path, Optional[float]]] = []
    for row, _data, duration in candidates:
        ref_hash = _recovery_packet_hash(ffmpeg, row["path"], duration, 1)
        if ref_hash and ref_hash == orphan_mid:
            midpoint_matches.append((row["identity"], row["path"], duration))
    if not midpoint_matches:
        return []

    # Confirm a second independent packet window before calling content identity certain.
    orphan_second = _recovery_packet_hash(ffmpeg, orphan, orphan_duration, 2)
    verified: List[RecoveryIdentity] = []
    if orphan_second:
        for identity, ref_path, duration in midpoint_matches:
            second = _recovery_packet_hash(ffmpeg, ref_path, duration, 2)
            if second and second == orphan_second:
                verified.append(identity)
    unique = {item.key: item for item in verified}
    if len(unique) == 1:
        identity = next(iter(unique.values()))
        return [RecoveryEvidence(identity, 100, f"Two independent video packet fingerprints exactly match known {identity.code} media", "video-content")]
    return []


def _recovery_candidate_reason(path: Path, profile: dict, titles: TitleDB, tagged: bool) -> List[str]:
    reasons: List[str] = []
    identity = _recovery_identity_from_filename(path, profile, titles)
    if tagged:
        reasons.append("Carries Kurina's Incomplete Finder tag")
    if looks_like_opaque_episode_name(path):
        reasons.append("Filename looks opaque/generated rather than canonical")
    if identity is None:
        reasons.append("No episode identity can be parsed from the filename/folder")
    if path.name.endswith(".PARTIAL.mkv"):
        reasons.append("Kurina .PARTIAL output")
    return reasons


def _recovery_gap_evidence(
    candidates: List[Path],
    known: Dict[Tuple[int, int], Path],
    titles: TitleDB,
) -> Dict[Path, List[RecoveryEvidence]]:
    """Use a one-file/one-gap case as supporting evidence only, never primary proof."""
    result: Dict[Path, List[RecoveryEvidence]] = {path: [] for path in candidates}
    if len(candidates) != 1 or not known:
        return result
    seasons = [season for season, _episode in known]
    season = max(set(seasons), key=seasons.count)
    present = sorted(episode for (s, episode) in known if s == season)
    if len(present) < 2:
        return result
    lo, hi = min(present), max(present)
    missing = [episode for episode in range(lo, hi + 1) if (season, episode) not in known and (season, episode) in titles.by_season_episode]
    if len(missing) != 1:
        return result
    episode = missing[0]
    pair = (season, episode)
    absolute = next((a for a, row in titles.by_absolute.items() if row[:2] == pair), None)
    identity = RecoveryIdentity(season, episode, titles.by_season_episode.get(pair, ""), absolute)
    result[candidates[0]].append(RecoveryEvidence(identity, 42, f"Exactly one episode slot is missing inside the surrounding S{season:02d} run: {identity.code}", "library-gap"))
    return result


def _recovery_report_path(profile: dict) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_dir = series_reports_dir(profile) / "Recovery" / f"Recovery — {stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir / "Recovery Report.txt"


def _write_recovery_report(
    report: Path,
    target: Path,
    profile: dict,
    manifest_files: List[Path],
    decisions: List[RecoveryDecision],
    ffmpeg_available: bool,
) -> None:
    lines = [
        f"{APP_NAME} v{APP_VERSION} — ORPHAN / INCOMPLETE EPISODE RECOVERY",
        "READ-ONLY IDENTIFICATION — no media file was renamed, moved, overwritten or deleted.",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"Series: {display_series_name(profile)}",
        f"Target: {target}",
        f"Historical manifests found: {len(manifest_files)}",
        f"Video-content fingerprinting: {'available' if ffmpeg_available else 'not available (ffmpeg not found)'}",
        "",
    ]
    for decision in decisions:
        lines.append("=" * 74)
        lines.append(f"FILE: {decision.path}")
        for reason in decision.reasons:
            lines.append(f"  Candidate reason: {reason}")
        if decision.identity is None:
            lines.append("  IDENTIFICATION: UNKNOWN")
            if decision.competing:
                lines.append("  Competing evidence: " + ", ".join(decision.competing))
            for item in decision.evidence:
                lines.append(f"  Evidence: {item}")
        else:
            identity = decision.identity
            lines.append(f"  IDENTIFICATION: {identity.code} — {identity.title or '(title unavailable)'}")
            if identity.absolute is not None:
                lines.append(f"  Absolute episode: {identity.absolute}")
            lines.append(f"  CONFIDENCE: {decision.confidence} ({decision.score}/100)")
            lines.append(f"  PROPOSED FILENAME: {decision.proposed_filename or '(unavailable)'}")
            for item in decision.evidence:
                lines.append(f"  ✓ {item}")
        lines.append("")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")


def recover_incomplete_outputs(script_dir: Path, target: Optional[Path] = None) -> RunOutcome:
    """Identify orphan/incomplete episodic outputs without changing any media.

    Evidence is layered: historical Kurina manifest provenance, exact Matroska
    metadata/Track UID, optional video packet fingerprints against surviving
    source/reference files, and finally conservative library-gap support.
    """
    mkvmerge = find_mkvmerge()
    if not mkvmerge:
        print("\nERROR: mkvmerge was not found. MKVToolNix must be installed in /Applications.")
        return RunOutcome("failed")
    target = target or choose_folder("Choose the folder containing the strange/incomplete episode files Kurina should identify.")
    if target is None:
        print("Cancelled. Nothing was changed.")
        return RunOutcome("cancelled")
    if not target.exists() or not target.is_dir():
        print(f"\nERROR: Recovery target is not a folder: {target}")
        return RunOutcome("failed")

    print("\nKURINA — ORPHAN / INCOMPLETE EPISODE RECOVERY")
    print("READ-ONLY: this workflow will not rename, move, overwrite or delete media.")

    profile = resolve_remux_profile(script_dir, target)
    if not profile:
        return RunOutcome("review_required")
    profile = apply_media_policy(profile)
    if media_kind(profile) != "series":
        print("Recovery is episodic-only. No media was changed.")
        return RunOutcome("review_required")
    try:
        titles = load_titles(script_dir, profile)
    except Exception as exc:
        print(f"\nERROR loading title database/cache: {exc}")
        return RunOutcome("failed")

    files, ignored_extras, _ignored_dirs = _assessment_scan_paths(target, profile)
    files = [path for path in files if path.suffix.lower() == ".mkv" and VERSIONS_DIRNAME not in path.parts]
    if not files:
        print("\nNo MKV episode candidates were found beneath the selected folder.")
        return RunOutcome("review_required")

    manifest_files = recovery_manifest_paths(target, profile)
    records = recovery_manifest_records(manifest_files)
    report_records = recovery_processing_report_records(script_dir, profile)
    if report_records:
        # Report rows supplement manifests; domain evidence de-duplicates by
        # identity and only accepts an exact deterministic alias match.
        records.extend(report_records)
    known: Dict[Tuple[int, int], Path] = {}
    candidate_rows: List[Tuple[Path, bool, List[str], dict]] = []

    print(f"\nSeries: {display_series_name(profile)}")
    print(f"Target: {target}")
    print(f"MKVs inspected: {len(files)}" + (f" · ignored recognised extras: {len(ignored_extras)}" if ignored_extras else ""))
    print(f"Historical Kurina manifests found: {len(manifest_files)}")
    print(f"Historical processing-log filename records: {len(report_records)}")

    for idx, path in enumerate(files, 1):
        tagged = has_incomplete_finder_tag(path)
        identity = _recovery_identity_from_filename(path, profile, titles)
        reasons = _recovery_candidate_reason(path, profile, titles, tagged)
        if identity is not None and not reasons:
            known[identity.key] = path
            continue
        # A canonical-looking file carrying only Kurina's quality tag is not an
        # orphan: INCOMPLETE means preferred content was missing, not that the
        # filename/operation failed. It is included only when another recovery
        # reason exists (opaque/non-identifiable/.PARTIAL).
        non_tag_reasons = [reason for reason in reasons if "Finder tag" not in reason]
        if identity is not None and not non_tag_reasons:
            known[identity.key] = path
            continue
        try:
            data = _recovery_probe(mkvmerge, path)
        except Exception as exc:
            data = {}
            reasons.append(f"Could not inspect Matroska metadata: {exc}")
        candidate_rows.append((path, tagged, reasons, data))

    if not candidate_rows:
        print(green("\n✓ No orphan/non-identifiable MKV files were found. Kurina changed nothing."))
        return RunOutcome("success")

    print(orange(f"\n◐ Recovery candidates: {len(candidate_rows)}"))
    for path, _tagged, reasons, _data in candidate_rows:
        try:
            rel = path.relative_to(target)
        except ValueError:
            rel = path
        print(f"  • {rel} — {'; '.join(reasons)}")

    gap = _recovery_gap_evidence([row[0] for row in candidate_rows], known, titles)
    decisions: List[RecoveryDecision] = []
    evidence_by_path: Dict[Path, List[RecoveryEvidence]] = {}
    for path, tagged, reasons, data in candidate_rows:
        evidence: List[RecoveryEvidence] = []
        try:
            size = int(path.stat().st_size)
        except OSError:
            size = -1
        evidence.extend(manifest_size_evidence(
            path=path,
            file_size=size,
            records=records,
            tagged_incomplete=tagged,
            title_lookup=titles.by_season_episode,
        ))
        evidence.extend(manifest_mangled_name_evidence(
            path=path,
            records=records,
            title_lookup=titles.by_season_episode,
        ))
        evidence.extend(_recovery_manifest_fingerprint_evidence(path, records, titles))
        identity = _recovery_identity_from_filename(path, profile, titles)
        if identity is not None:
            evidence.append(RecoveryEvidence(identity, 96, f"The filename/folder itself maps directly to {identity.code}", "filename"))
        evidence.extend(_recovery_embedded_title_evidence(data, titles))
        evidence.extend(gap.get(path, []))
        evidence_by_path[path] = evidence
        decisions.append(resolve_recovery_evidence(path, evidence, reasons))

    ffmpeg = find_ffmpeg()
    references = _recovery_reference_rows(target, profile, titles, records)
    unresolved = [decision for decision in decisions if decision.identity is None or decision.confidence in {"UNKNOWN", "POSSIBLE"}]

    if unresolved and references:
        print(f"\nContent identity pass: {len(references)} known episode reference(s) available" + ("; ffmpeg packet fingerprinting enabled." if ffmpeg else "."))
        for index, decision in enumerate(decisions):
            if decision not in unresolved:
                continue
            row = next(row for row in candidate_rows if row[0] == decision.path)
            content = _recovery_content_evidence(mkvmerge, ffmpeg, decision.path, row[3], references)
            if content:
                evidence_by_path[decision.path].extend(content)
                decisions[index] = resolve_recovery_evidence(decision.path, evidence_by_path[decision.path], decision.reasons)

    unresolved = [decision for decision in decisions if decision.identity is None or decision.confidence in {"UNKNOWN", "POSSIBLE"}]
    if unresolved and ffmpeg:
        print(f"\n{len(unresolved)} file(s) still lack strong identity evidence.")
        answer = input("Choose an original/source/reference folder for a deeper read-only video match? [Y/n]: ").strip().lower()
        if answer in {"", "y", "yes"}:
            extra = choose_folder("Choose a folder containing known/named episodes or the original source release. Kurina will only read it.")
            if extra is not None:
                references = _recovery_reference_rows(target, profile, titles, records, extra_root=extra)
                for index, decision in enumerate(decisions):
                    if decision.identity is not None and decision.confidence in {"CERTAIN", "HIGH"}:
                        continue
                    row = next(row for row in candidate_rows if row[0] == decision.path)
                    content = _recovery_content_evidence(mkvmerge, ffmpeg, decision.path, row[3], references)
                    if content:
                        evidence_by_path[decision.path].extend(content)
                        decisions[index] = resolve_recovery_evidence(decision.path, evidence_by_path[decision.path], decision.reasons)

    for decision in decisions:
        if decision.identity is not None:
            identity = decision.identity
            ep = EpisodeIdentity(absolute=identity.absolute, season=identity.season, episode=identity.episode, title=identity.title)
            decision.proposed_filename = canonical_episode_filename(profile, ep) or ""

    report = _recovery_report_path(profile)
    _write_recovery_report(report, target, profile, manifest_files, decisions, bool(ffmpeg))

    certain = [d for d in decisions if d.identity is not None and d.confidence == "CERTAIN"]
    high = [d for d in decisions if d.identity is not None and d.confidence == "HIGH"]
    possible = [d for d in decisions if d.identity is not None and d.confidence == "POSSIBLE"]
    unknown = [d for d in decisions if d.identity is None or d.confidence == "UNKNOWN"]

    print("\n" + "=" * 74)
    print("RECOVERY RESULTS — READ-ONLY")
    print(f"CERTAIN {len(certain)} · HIGH {len(high)} · POSSIBLE {len(possible)} · UNKNOWN {len(unknown)}")
    print("=" * 74)
    for decision in decisions:
        print(f"\n{decision.path.name}")
        if decision.identity is None:
            print(red("  UNKNOWN — Kurina will not guess."))
            if decision.competing:
                print("  Competing: " + ", ".join(decision.competing))
            for item in decision.evidence[:4]:
                print(f"  ⓘ {item}")
            continue
        identity = decision.identity
        status = green(decision.confidence) if decision.confidence == "CERTAIN" else orange(decision.confidence)
        print(f"  {identity.code} — {identity.title or '(title unavailable)'}")
        print(f"  Confidence: {status} ({decision.score}/100)")
        if decision.proposed_filename:
            print(f"  Proposed:   {decision.proposed_filename}")
        for item in decision.evidence[:5]:
            print(f"  ✓ {item}")

    print(f"\nRecovery report: {report}")
    print("No media file was renamed, moved, overwritten or deleted.")
    return RunOutcome("success" if len(certain) + len(high) == len(decisions) else "review_required", report=str(report))


def batch_sources_include_series_origin(files: List[Path], profile: dict) -> bool:
    """Detect a from-the-beginning batch before ranking can influence plans.

    v0.7.1 detected the reset only from fully built EpisodePlans.  That made the
    feature unnecessarily dependent on metadata/order mapping.  This independent
    source-name pass recognises canonical S01E01 as well as absolute Episode 1.
    """
    mode = str(profile.get("episode_detection", {}).get("mode") or "season_episode").strip().lower()
    for source in files:
        folder_season = source_folder_season(source)
        pair = extract_season_episode(source.name, folder_season)
        if pair == (1, 1):
            return True
        if mode in {"absolute", "auto"}:
            try:
                if extract_absolute_episode(source.name, profile) == 1:
                    return True
            except Exception:
                pass
    return False


def _track_decision_refresh_requested(profile: dict) -> bool:
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return False
        from kurina.storage import default_database
        value = default_database().get_user_decision(int(sid), "track_decision_refresh")
        return bool(isinstance(value, dict) and value.get("pending"))
    except Exception:
        return False


def _request_track_decision_refresh(provider_series_id: int) -> None:
    from kurina.storage import default_database
    default_database().set_user_decision(int(provider_series_id), "track_decision_refresh", {"pending": True})


def _clear_track_decision_refresh(profile: dict) -> None:
    try:
        sid = _series_id_from_profile(profile)
        if sid is None:
            return
        from kurina.storage import default_database
        default_database().clear_user_decision(int(sid), "track_decision_refresh")
    except Exception:
        pass


def batch_includes_series_origin(plans: List[EpisodePlan]) -> bool:
    """True when the selected remux batch includes the canonical first episode."""
    for plan in plans:
        if plan.identity.absolute == 1:
            return True
        if plan.identity.season == 1 and plan.identity.episode == 1:
            return True
    return False


def rebuild_plans_for_baseline_choice_review(
    plans: List[EpisodePlan], profile: dict, titles: TitleDB, output_root: Path,
    episode_inference: Optional[EpisodeBatchInference] = None,
) -> List[EpisodePlan]:
    """Rebuild already-inspected plans with ranked source choices exposed.

    No media is re-read from disk: the mkvmerge JSON captured during the first
    inspection pass is reused.  This is intentionally triggered only when a
    Remux batch includes the series origin, making a from-the-beginning pass the
    natural point to re-confirm editorial track-source choices.
    """
    rebuilt: List[EpisodePlan] = []
    for plan in plans:
        if isinstance(plan.source_json, dict):
            rebuilt.append(build_plan(
                plan.source, plan.source_json, profile, titles, output_root,
                review_ranked_choices=True,
                episode_inference=episode_inference,
            ))
            rebuilt[-1].observation_id = plan.observation_id
            _replay_decisions(plan, rebuilt[-1], profile)
        else:
            rebuilt.append(plan)
    return rebuilt


def media_workflow(script_dir: Path, input_root: Optional[Path] = None) -> RunOutcome:
    """Purpose-driven REMUX flow: understand → resolve → plan → batch → validate."""
    mkvmerge = find_mkvmerge()
    if not mkvmerge:
        print("\nERROR: mkvmerge was not found. MKVToolNix must be installed in /Applications.")
        return RunOutcome("failed")
    version = subprocess.run([mkvmerge, "--version"], stdout=subprocess.PIPE, text=True).stdout.strip()
    print(f"\nMKVToolNix: {version}")

    input_root = input_root or choose_folder("Choose the downloaded/source folder you want Kurina to make library-ready.")
    if input_root is None:
        print("Cancelled. Nothing was changed.")
        return RunOutcome("cancelled")
    if path_is_inside(input_root, kurina_output_base()):
        print("That folder is inside Kurina Output. Use Assess for managed output, or choose the downloaded/source folder you want to remux.")
        return RunOutcome("review_required")

    resolved_kind = resolve_media_kind_for_folder(script_dir, input_root)
    if resolved_kind is None:
        return RunOutcome("cancelled")
    if resolved_kind is MediaKind.MOVIE:
        return movie_collection_workflow(script_dir, input_root, remux=True)

    profile = resolve_remux_profile(script_dir, input_root)
    if not profile:
        print("\nKurina could not confirm the Series identity from the available evidence.")
        print("This does not prove the selection is a Movie; it only means the Series hypothesis remains unresolved.")
        print("  1 — Re-evaluate this selection as Movie / feature media")
        print("  0 — Stop and review the source / metadata")
        if input("Choose [0]: ").strip() == "1":
            return movie_collection_workflow(script_dir, input_root, remux=True)
        return RunOutcome("review_required")
    if not maybe_prompt_japanese_series_presentation(profile, input_root):
        return RunOutcome("cancelled")
    profile = apply_media_policy(profile)
    if media_kind(profile) == "series" and not require_valid_series_profile(profile):
        return RunOutcome("review_required")
    try:
        titles = load_titles(script_dir, profile)
    except Exception as exc:
        print(f"\nERROR loading title database/cache: {exc}")
        return RunOutcome("failed")

    output_root = resolve_output_root(input_root, profile)
    print(f"\nSource: {input_root}")
    print(f"Series: {display_series_name(profile)}")
    print(f"Kurina Output: {output_root}")
    network = network_mount_for_path(input_root)
    if network:
        print(f"Network source detected: {network[1]} mounted at {network[0]}")
        print("SAFETY: source media stays read-only; all processed output remains local.")
    else:
        print("SAFETY: source media is never overwritten; all processed output goes to the central Kurina workspace.")

    files, ignored_extra_files, _ignored_dirs = _assessment_scan_paths(input_root, profile)
    files = [p for p in files if not path_is_inside(p, kurina_output_base())]
    selection = _selection_for_folder(input_root, files, ignored_extra_files)
    verify = _output_verifier(mkvmerge, profile, selection)
    if not files:
        print(selection.coverage())
        if selection.items:
            write_batch_integrity_report(processing_reports_dir(profile) / "Selection Integrity.txt", [],
                                         selection=selection, verify=verify)
        print("\nNo supported episode-candidate media files were found beneath the selected folder.")
        return selection.outcome if selection.outcome is not None else RunOutcome("review_required")
    print(f"Found {len(files)} episode-candidate media file(s)." + (f" Ignored {len(ignored_extra_files)} recognised extra(s)." if ignored_extra_files else ""))
    episode_inference = build_episode_identity_inference(script_dir, input_root, files, profile, titles)
    confirm_episode_mapping(episode_inference)
    selection.inference = episode_inference
    print_episode_identity_inference(episode_inference)
    print("Scanning tracks and building one complete processing plan...\n")

    source_origin_refresh = batch_sources_include_series_origin(files, profile)
    manual_refresh = _track_decision_refresh_requested(profile)
    baseline_choice_review = source_origin_refresh or manual_refresh

    plans: List[EpisodePlan] = []
    for i, path in enumerate(files, start=1):
        try:
            rel = path.relative_to(input_root)
        except ValueError:
            rel = path.name
        print(f"[{i}/{len(files)}] {rel}")
        try:
            data = identify_mkv(mkvmerge, path)
            plans.append(build_plan(
                path, data, profile, titles, output_root,
                review_ranked_choices=baseline_choice_review,
                episode_inference=episode_inference,
            ))
        except Exception as exc:
            plan = EpisodePlan(source=path)
            plan.reviews.append(f"Could not inspect media: {exc}")
            plans.append(plan)

    for plan in plans:
        selection.bind(plan)
    print(selection.coverage())
    # Metadata mapping can independently establish S01E01 even if the raw filename
    # pass could not.  If that happens, rebuild once with editorial ranking disabled.
    mapped_origin_refresh = batch_includes_series_origin(plans)
    if mapped_origin_refresh and not baseline_choice_review:
        baseline_choice_review = True
        plans = rebuild_plans_for_baseline_choice_review(
            plans, profile, titles, output_root, episode_inference=episode_inference
        )

    if baseline_choice_review:
        print("\n" + "=" * 74)
        print(" SERIES BASELINE — RECONFIRM TRACK SOURCES")
        print("=" * 74)
        if manual_refresh and not (source_origin_refresh or mapped_origin_refresh):
            print("You requested a fresh track/source review for this series in Settings.")
        else:
            print("This Remux batch includes the first episode of the series.")
        print("Kurina is ignoring remembered source choices and profile ranking hints for")
        print("competing candidates. Clear semantic facts (e.g. signs vs full dialogue)")
        print("remain intact. New choices will be remembered for later episodes and runs.")

    # A baseline/re-confirmation is broader than same-file ties.  Review
    # source-lineage variants that only become visible across the full batch
    # (for example lost108 vs lost108 + modif in different Bleach episodes).
    variant_review_complete = True
    if baseline_choice_review:
        variant_review_complete = review_subtitle_source_variants(plans, profile)

    mark_duplicate_outputs(plans)

    # Resolve track ties before any file is processed. This lets a full release
    # become safe first and then run as one batch.
    if any(p.ambiguities for p in plans):
        print(orange(f"\n◐ Kurina found {sum(len(p.ambiguities) for p in plans)} track-selection ambiguity decision(s)."))
        answer = input("Resolve them now before remuxing? [Y/n]: ").strip().lower()
        if answer in {"", "y", "yes"}:
            resolve_batch_ambiguities(
                plans, profile, reuse_saved_preferences=not baseline_choice_review
            )
    elif baseline_choice_review:
        print(green("\n✓ Baseline review found no competing candidates for the same semantic role."))
        print("  Kurina therefore had no editorial track choice to ask you about in this batch.")

    if baseline_choice_review and variant_review_complete and not any(p.ambiguities for p in plans):
        _clear_track_decision_refresh(profile)

    manifest = load_manifest(output_root, profile)
    imported = merge_legacy_manifests(manifest, input_root)
    if imported:
        save_manifest(output_root, manifest)
        print(f"✓ Imported {imported} historical processing record(s) into the central series manifest.")
    _check_planned_tracks(selection, plans, profile)
    mark_processed_outputs(mkvmerge, plans, profile, manifest)
    mark_existing_central_outputs(mkvmerge, plans, profile, manifest)

    ready = [p for p in plans if p.status == "READY"]
    incomplete = [p for p in plans if p.status == "INCOMPLETE"]
    processed = [p for p in plans if p.status == "PROCESSED"]
    done = [p for p in plans if p.status == "DONE"]
    reviews = [p for p in plans if p.status == "REVIEW"]

    report_dir = processing_reports_dir(profile)
    report_dir.mkdir(parents=True, exist_ok=True)
    combined_report, stamp = report_all(report_dir, plans, profile, input_root, output_root)
    integrity_report_path = report_dir / f"Remux — {stamp}" / "Batch Integrity.txt"

    print("\n" + "-" * 74)
    print("REMUX PRE-FLIGHT")
    print(green(f"✓ SAFE / READY: {len(ready) + len(incomplete)}") if (ready or incomplete) else f"✓ SAFE / READY: 0")
    print(f"  READY: {len(ready)}")
    print(orange(f"  NEEDS WORK BUT SAFE (missing preferred content): {len(incomplete)}") if incomplete else "  NEEDS WORK BUT SAFE (missing preferred content): 0")
    print(green(f"✓ ALREADY PREPARED / COMPLIANT: {len(processed) + len(done)}"))
    print(red(f"⚠ BLOCKED / REVIEW: {len(reviews)}") if reviews else green("✓ BLOCKED / REVIEW: 0"))
    print(f"Plan report: {combined_report}")
    print("-" * 74)

    if reviews:
        print_batch_blocked(plans, context="remux")
        write_batch_integrity_report(integrity_report_path, plans, selection=selection, verify=verify, batch_blocked=True)
        print("Resolve the remaining issue(s) or obtain a better source, then run Remux again. Nothing was remuxed.")
        print(f"Batch integrity report: {integrity_report_path}")
        return selection.outcome

    targets = ready + incomplete
    if not targets:
        write_batch_integrity_report(integrity_report_path, plans, selection=selection, verify=verify, verification_clean=True)
        print("No new processing targets. See the selection verdict above.")
        print(f"Batch integrity report: {integrity_report_path}")
        return selection.outcome

    if incomplete:
        print(orange(f"\n◐ {len(incomplete)} episode(s) are safe to process but will remain NEEDS WORK because preferred content is absent from the source."))
        if input("Include these episodes in the batch? [Y/n]: ").strip().lower() not in {"", "y", "yes"}:
            write_batch_integrity_report(integrity_report_path, plans, selection=selection, verify=verify, cancelled=True)
            print("Cancelled. Nothing was remuxed so the selected folder remains one coherent batch.")
            return selection.outcome

    existing = [p for p in targets if p.output and p.output.exists()]
    conflict_action = "skip"
    if existing:
        print(f"\n{len(existing)} target(s) already have a non-validated/conflicting canonical output.")
        print("  1 — Replace only after the new version passes validation")
        print("  2 — Keep both (new version beneath _Versions)")
        print("  3 — Cancel batch")
        raw = input("Choose: ").strip()
        conflict_action = {"1": "replace", "2": "keep_both"}.get(raw, "cancel")
        if conflict_action == "cancel":
            write_batch_integrity_report(integrity_report_path, plans, selection=selection, verify=verify, cancelled=True)
            print("Cancelled. Nothing was remuxed.")
            return selection.outcome

    preserved_before = managed_output_snapshot(output_root)

    print("\nPROCESSING PLAN")
    print(green(f"✓ {len(targets)} episode(s) ready for one batch"))
    print(f"✓ {len(processed) + len(done)} episode(s) already prepared/compliant and will be left alone")
    print(green("✓ 0 unresolved blockers"))
    print(f"Output: {output_root}")
    if input("Type REMUX to start the batch: ").strip() != "REMUX":
        write_batch_integrity_report(integrity_report_path, plans, selection=selection, verify=verify, cancelled=True)
        print("Cancelled. Nothing was remuxed.")
        return selection.outcome

    if _order_gate(script_dir, selection, profile, titles, plans, integrity_report_path) is None:
        return selection.outcome
    process_log_path = report_dir / f"Remux — {stamp}" / "Processing Log.txt"
    success = 0
    process_results: Dict[str, Tuple[bool, str]] = {}
    preservation_failure = False
    with process_log_path.open("w", encoding="utf-8") as lf:
        def log(msg: str) -> None:
            print(msg)
            lf.write(msg + "\n")
            lf.flush()
        for idx, plan in enumerate(targets, start=1):
            log(f"\n[{idx}/{len(targets)}]")
            action = conflict_action if plan.output and plan.output.exists() else "skip"
            try:
                if plan.copy_only:
                    ok = copy_compliant_plan(mkvmerge, plan, profile, log, output_root=output_root, manifest=manifest, conflict_action=action)
                else:
                    assert_plan_destination_is_managed(plan, output_root, action)
                    ok = process_plan(mkvmerge, plan, profile, log, output_root=output_root, manifest=manifest, conflict_action=action)
                process_results[str(plan.source)] = (
                    bool(ok),
                    "validated managed output created" if ok else "media processing/validation did not complete successfully",
                )
                if ok:
                    success += 1
                missing_siblings = missing_preserved_outputs(
                    preserved_before, [p.output for p in targets if p.output is not None]
                )
                if missing_siblings:
                    preservation_failure = True
                    log("CRITICAL OUTPUT PRESERVATION FAILURE: a pre-existing managed episode disappeared.")
                    for missing in missing_siblings[:10]:
                        log(f"  - {missing}")
                    log("Batch stopped immediately. Existing sibling episodes must never be removed by a partial batch.")
                    for remaining in targets[idx:]:
                        process_results[str(remaining.source)] = (
                            False,
                            "not processed because the batch stopped after an output-preservation failure",
                        )
                    break
            except Exception as exc:
                message = f"FAILED INTERNAL ERROR: {type(exc).__name__}: {exc}"
                process_results[str(plan.source)] = (False, message)
                log(message)
                log("  Source was not modified.")
        log(f"\nDONE: {success}/{len(targets)} processed successfully.")
        log(f"Processing log: {process_log_path}")
        log(f"Central manifest: {manifest_path(output_root)}")

    processing_complete = success == len(targets) and not preservation_failure
    print("\n" + (
        green(f"✓ REMUX PHASE COMPLETE: {success}/{len(targets)} outputs passed media validation")
        if processing_complete
        else orange(f"◐ REMUX PHASE INCOMPLETE: {success}/{len(targets)} outputs passed media validation")
    ))
    print(f"Kurina Output: {output_root}")

    verification_clean = False
    if success:
        try:
            verification_clean = closed_loop_remux_verification(
                script_dir, output_root, profile, titles, manifest, expected_plans=plans
            )
        except Exception as exc:
            print(red(f"\n⚠ MANAGED OUTPUT VERIFICATION ERROR: {type(exc).__name__}: {exc}"))
            verification_clean = RunOutcome("failed", reasons=(str(exc),))

    identity_blockers = batch_output_identity_blockers(plans, output_root) if success else []
    if not processing_complete:
        identity_blockers.append("Processing incomplete or managed output preservation failed")
    summary = write_batch_integrity_report(
        integrity_report_path,
        plans, selection=selection, verify=verify,
        process_results=process_results,
        verification_clean=verification_clean,
        integrity_blockers=identity_blockers,
    )

    final_success = processing_complete and verification_clean and summary.complete

    if final_success:
        print("\n" + "=" * 74)
        print(green(f"✓ REMUX — {summary.verdict}"))
        print(green("✓ Remux complete → assessed → naming compliant → final assessment clean"))
        print("=" * 74)
        post_fix_completion_menu(profile, output_root)
    else:
        print("\n" + "=" * 74)
        print(red("⚠ REMUX NEEDS ATTENTION"))
        if not processing_complete:
            print(red(f"⚠ Media processing succeeded for only {success}/{len(targets)} target(s)."))
        if success and not verification_clean:
            print(red("⚠ Managed-output verification did not reach a clean final state."))
        print("Kurina has deliberately NOT declared this batch successful.")
        print("=" * 74)
    print(f"Batch integrity report: {integrity_report_path}")
    return selection.outcome




def _manifest_series_dirs() -> List[Path]:
    base = kurina_output_base()
    if not base.exists():
        return []
    result = []
    for path in sorted(base.iterdir(), key=lambda x: x.name.casefold()):
        if path.is_dir() and (path / MANIFEST_FILENAME).exists():
            result.append(path)
    return result


def reports_processing_history() -> None:
    dirs = _manifest_series_dirs()
    if not dirs:
        print("\nNo central Kurina processing history exists yet.")
        return
    print("\nChoose a series:")
    for idx, path in enumerate(dirs, 1):
        print(f"  {idx} — {path.name}")
    raw = input("Series number: ").strip()
    try:
        root = dirs[int(raw)-1]
    except (ValueError, IndexError):
        print("Invalid selection.")
        return
    try:
        data = json.loads((root / MANIFEST_FILENAME).read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"Could not read manifest: {exc}")
        return
    episodes = data.get("episodes", {}) if isinstance(data, dict) else {}
    print("\n" + "="*74)
    print(f" PROCESSING HISTORY — {root.name}")
    print("="*74)
    for key in sorted(episodes):
        node = episodes[key] if isinstance(episodes[key], dict) else {}
        canonical = node.get("canonical")
        if isinstance(canonical, dict):
            quality = str(canonical.get("quality_status") or "complete").upper()
            qtext = green(quality) if quality == "COMPLETE" else orange(quality)
            print(f"{key} — {qtext} — {canonical.get('processed_at') or 'unknown date'}")
            print(f"  Output: {canonical.get('output_path')}")
        history = [x for x in node.get("history", []) if isinstance(x, dict)]
        if history:
            print(f"  Historical/alternate records: {len(history)}")
    print(f"\nManifest: {root / MANIFEST_FILENAME}")


def reports_assessments() -> None:
    series_dirs = []
    if reports_dir().exists():
        for path in sorted(reports_dir().iterdir(), key=lambda p: p.name.casefold()):
            if path.is_dir() and (path / "Assessments").exists():
                series_dirs.append(path)
    if not series_dirs:
        print("\nNo persistent assessment reports exist yet.")
        return
    print("\nAssessment reports — choose a series:")
    for idx, path in enumerate(series_dirs, 1):
        reports = list((path / "Assessments").glob("*.html"))
        print(f"  {idx} — {path.name} ({len(reports)} assessment report(s))")
    raw = input("\nSeries number, or Return to go back: ").strip()
    if not raw:
        return
    try:
        root = series_dirs[int(raw)-1]
    except (ValueError, IndexError):
        print("Invalid selection.")
        return
    latest = root / "Latest Assessment.html"
    reports = sorted((root / "Assessments").glob("*.html"), key=lambda p: p.stat().st_mtime, reverse=True)
    print(f"\n{root.name} — assessment reports")
    options: List[Path] = []
    if latest.exists():
        options.append(latest)
        print("  1 — Latest Assessment")
    base = len(options)
    for idx, path in enumerate(reports[:30], start=base+1):
        options.append(path)
        print(f"  {idx} — {path.stem}")
    print(f"  {len(options)+1} — Open {root.name} reports folder")
    raw = input("\nChoose, or Return to go back: ").strip()
    if not raw:
        return
    try:
        number = int(raw)
    except ValueError:
        print("Invalid selection.")
        return
    if number == len(options)+1:
        if sys.platform == "darwin" and shutil.which("open"):
            subprocess.run(["open", str(root)])
        else:
            print(root)
        return
    if 1 <= number <= len(options):
        _open_file(options[number-1])
        return
    print("Invalid selection.")


def reports_menu(script_dir: Path) -> int:
    while True:
        print("\nREPORTS")
        print("  1 — Processing history")
        print("  2 — Assessment reports")
        print("  3 — Open persistent Reports folder in Finder")
        print("  4 — Back")
        choice = input("\nChoose: ").strip()
        if choice == "1":
            reports_processing_history()
        elif choice == "2":
            reports_assessments()
        elif choice == "3":
            reports_dir().mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin" and shutil.which("open"):
                subprocess.run(["open", str(reports_dir())])
            else:
                print(reports_dir())
        elif choice == "4" or not choice:
            return 0
        else:
            print("Invalid selection.")


def episode_order_settings_menu(script_dir: Path) -> int:
    profiles = metadata_profiles(script_dir)
    configured = [p for p in profiles if _series_id_from_profile(p) is not None]
    if not configured:
        print("No TheTVDB-backed series are configured yet.")
        return 0
    try:
        from kurina.storage.database import default_database
        db = default_database()
    except Exception as exc:
        print(f"Episode-order registry unavailable: {exc}")
        return 0

    while True:
        print("\nTVDB EPISODE ORDER")
        for idx, profile in enumerate(configured, start=1):
            sid = _series_id_from_profile(profile)
            default_order = str(profile.get("metadata", {}).get("default_episode_order") or "auto")
            db.register_series(sid, display_series_name(profile), default_order, episode_order_label(profile, default_order))
            current = db.get_episode_order(sid, default_order)
            print(f"  {idx} — {display_series_name(profile)}   {episode_order_label(profile, current)}")
        print(f"  {len(configured)+1} — Back")
        raw = input("\nChoose a series: ").strip()
        if not raw:
            return 0
        try:
            number = int(raw)
        except ValueError:
            continue
        if number == len(configured)+1:
            return 0
        if not (1 <= number <= len(configured)):
            continue
        profile = configured[number-1]
        sid = _series_id_from_profile(profile)
        if not ensure_profile_cache(script_dir, profile, require_selected_order=False):
            continue

        while True:
            available = available_episode_orders(script_dir, profile)
            current = db.get_episode_order(sid, str(profile.get("metadata", {}).get("default_episode_order") or "auto"))
            print(f"\n{display_series_name(profile)} — TVDB episode order")
            print(f"Current: {episode_order_label(profile, current)}")
            for idx, (key, label) in enumerate(available, start=1):
                marker = "  ✓" if key == current else ""
                print(f"  {idx} — {label}{marker}")
            print("  R — Refresh / discover TVDB episode orders")
            print("  0 — Back")
            choice = input("Choose: ").strip()
            if choice.lower() in {"r", "refresh"}:
                try:
                    update_profile_metadata(script_dir, profile, get_tvdb_token())
                    refreshed = available_episode_orders(script_dir, profile)
                    newly_available = [(k, label) for k, label in refreshed if k not in {x[0] for x in available}]
                    if newly_available:
                        print(green("✓ New TVDB order(s) discovered: " + ", ".join(label for _k, label in newly_available)))
                    else:
                        print("✓ Metadata refreshed. No additional populated TVDB orders were found.")
                except Exception as exc:
                    print(f"Refresh failed: {exc}")
                continue
            if choice in {"0", ""}:
                break
            try:
                selected = int(choice)
            except ValueError:
                continue
            if not (1 <= selected <= len(available)):
                continue
            key, label = available[selected-1]
            if key == current:
                print("That order is already active.")
                continue
            print(orange("◐ This changes how stable TVDB episode identity is represented as SxxEyy for this series."))
            print("It affects future Remux naming, season folders and completeness checks.")
            print("Existing source media is never renamed or moved automatically by changing this setting.")
            if input(f"Use {label} for {display_series_name(profile)}? [y/N]: ").strip().lower() not in {"y", "yes"}:
                continue
            db.set_episode_order(sid, key, label)
            print(green(f"✓ {display_series_name(profile)} now uses {label}."))


def _decision_preference_label(item: dict) -> str:
    key = str(item.get("decision_key") or "")
    value = item.get("value") if isinstance(item.get("value"), dict) else {}
    if key == "series_presentation_choice":
        return f"Library name → {value.get('name') or 'saved choice'}"
    if key.startswith("audio_source_family:"):
        role = key.split("audio_source_family:", 1)[-1]
        lang = role.split(":", 1)[1] if ":" in role else role
        return f"{LANG_DISPLAY.get(lang, lang)} audio → {value.get('label') or value.get('family_key') or 'saved source'}"
    if key.startswith("track_source_family:"):
        role = key.split("track_source_family:", 1)[-1]
        kind, _, lang = role.partition(":")
        role_label = "full subtitles" if kind == "sub_full" else "signs/forced subtitles"
        return f"{LANG_DISPLAY.get(lang, lang)} {role_label} → {value.get('label') or value.get('family_key') or 'saved source'}"
    if key.startswith("track_variant_policy:"):
        role = str(value.get("role") or "")
        kind, _, lang = role.partition(":")
        role_label = "full subtitles" if kind == "sub_full" else "signs/forced subtitles"
        strict = " · strict" if bool(value.get("strict")) else " · fallback allowed"
        return f"{LANG_DISPLAY.get(lang, lang)} {role_label} variant → {value.get('label') or value.get('preferred_family_key') or 'saved variant'}{strict}"
    return key


def series_preferences_menu() -> int:
    """Inspect preferences for every registered series, not only series with decisions.

    Existing remembered preferences remain the first actions for backwards UX
    compatibility. A series with no preferences (for example Bleach before the
    first explicit choice) is still visible and can request a fresh track review.
    """
    try:
        from kurina.storage.database import default_database
        db = default_database()
    except Exception as exc:
        print(f"Could not open Kurina preferences: {exc}")
        return 0
    while True:
        rows = []
        for series in db.series_rows():
            sid = int(series["provider_series_id"])
            decisions = db.user_decisions_for_series(sid)
            relevant = [d for d in decisions if (
                str(d.get("decision_key") or "").startswith("audio_source_family:")
                or str(d.get("decision_key") or "").startswith("track_source_family:")
                or str(d.get("decision_key") or "") == "series_presentation_choice"
            )]
            refresh = db.get_user_decision(sid, "track_decision_refresh")
            pending = bool(isinstance(refresh, dict) and refresh.get("pending"))
            rows.append((series, relevant, pending))

        print("\nSERIES PREFERENCES")
        if not rows:
            print("  No registered series yet. Remux or Assess a series first.")
            input("\nPress Return to go back: ")
            return 0
        for idx, (series, decisions, pending) in enumerate(rows, start=1):
            labels = [_decision_preference_label(item) for item in decisions]
            if pending:
                labels.append("track review pending")
            summary = "; ".join(labels) if labels else "no saved editorial preferences"
            print(f"  {idx} — {series['display_name']}   {summary}")
        print(f"  {len(rows)+1} — Back")
        raw = input("\nChoose a series: ").strip()
        try:
            number = int(raw)
        except ValueError:
            continue
        if number == len(rows) + 1:
            return 0
        if not (1 <= number <= len(rows)):
            continue
        series, _decisions, _pending = rows[number-1]
        sid = int(series["provider_series_id"])
        while True:
            decisions_all = db.user_decisions_for_series(sid)
            decisions = [d for d in decisions_all if (
                str(d.get("decision_key") or "").startswith("audio_source_family:")
                or str(d.get("decision_key") or "").startswith("track_source_family:")
                or str(d.get("decision_key") or "") == "series_presentation_choice"
            )]
            refresh = db.get_user_decision(sid, "track_decision_refresh")
            pending = bool(isinstance(refresh, dict) and refresh.get("pending"))
            print(f"\n{series['display_name']} — series preferences")
            for i, item in enumerate(decisions, start=1):
                print(f"  {i} — Forget {_decision_preference_label(item)}")
            refresh_no = len(decisions) + 1
            back_no = len(decisions) + 2
            print(f"  {refresh_no} — {'Cancel pending track re-confirmation' if pending else 'Reconfirm track/source choices on next media preparation'}")
            print(f"  {back_no} — Back")
            raw2 = input("Choose: ").strip()
            try:
                number2 = int(raw2)
            except ValueError:
                continue
            if number2 == back_no:
                break
            if 1 <= number2 <= len(decisions):
                item = decisions[number2-1]
                key = str(item["decision_key"])
                db.clear_user_decision(sid, key)
                if key == "series_presentation_choice":
                    db.clear_user_decision(sid, "series_name_preference")
                print(green("✓ Preference forgotten. Kurina will ask again when that choice is needed."))
                # Preserve the historical one-action preference flow.
                return 0
            if number2 == refresh_no:
                if pending:
                    db.clear_user_decision(sid, "track_decision_refresh")
                    print(green("✓ Pending track/source re-confirmation cancelled."))
                else:
                    _request_track_decision_refresh(sid)
                    print(green("✓ Kurina will ignore remembered/ranked track choices on the next Remux or Assessment Fix for this series."))
                continue

def _validate_naming_pattern(pattern: str) -> Tuple[bool, str]:
    required = ["{show}", "{season", "{episode"]
    if not all(token in pattern for token in required):
        return False, "Pattern must contain show, season and episode placeholders."
    try:
        sample = pattern.format(show="Series", season=1, episode=2, absolute=2, title="Episode")
    except Exception as exc:
        return False, f"Pattern is invalid: {exc}"
    if "/" in sample or ":" in sample:
        return False, "Filename pattern cannot create path separators or ':' characters."
    return True, sample if sample.lower().endswith(".mkv") else sample + ".mkv"


def settings_menu(script_dir: Path) -> int:
    while True:
        settings = load_user_settings()
        print("\nSETTINGS")
        print("  1 — Metadata Library")
        print(f"  2 — Kurina Output Folder   {settings.get('output_root')}")
        print(f"  3 — File Naming            {settings.get('filename_pattern')}")
        print("  4 — Series Preferences")
        print("  5 — Open Kurina Application Support folder")
        print("  6 — Back")
        choice = input("\nChoose: ").strip()
        if choice == "1":
            metadata_library_menu(script_dir)
            continue
        if choice == "2":
            print(f"\nCurrent central output: {kurina_output_base()}")
            print("Choose a LOCAL folder that will contain one subfolder per series.")
            chosen = choose_folder("Choose Kurina's central output folder")
            if chosen is None:
                continue
            if network_mount_for_path(chosen):
                print(red("⚠ Kurina Output must remain on a local filesystem in this version. Network libraries stay read-only."))
                continue
            settings["output_root"] = str(chosen)
            save_user_settings(settings)
            chosen.mkdir(parents=True, exist_ok=True)
            print(green(f"✓ Kurina Output changed to: {chosen}"))
            continue
        if choice == "3":
            print("\nFile naming")
            print(f"Current: {settings.get('filename_pattern')}")
            print("Example default: Death Note s01e01 - Rebirth.mkv")
            print("Available placeholders: {show} {season:02d} {episode:02d} {absolute} {title}")
            preference = JapaneseNamePreference.parse(settings.get("japanese_series_name_preference"))
            if bool(settings.get("japanese_series_name_prompt", True)):
                japanese_behaviour = f"Ask once per series (Return defaults to {preference.label})"
            else:
                japanese_behaviour = f"Automatic: {preference.label}"
            print(f"Japanese series titles: {japanese_behaviour}")
            print("  1 — Use Kurina default filename pattern")
            print("  2 — Enter custom filename pattern")
            print("  3 — Japanese series title behaviour")
            print("  4 — Cancel")
            raw = input("Choose: ").strip()
            if raw == "1":
                settings["filename_pattern"] = DEFAULT_FILENAME_PATTERN
                save_user_settings(settings)
                print(green("✓ Naming reset to Kurina default."))
            elif raw == "2":
                pattern = input("Pattern: ").strip()
                ok, detail = _validate_naming_pattern(pattern)
                if not ok:
                    print(red(f"⚠ {detail}"))
                else:
                    settings["filename_pattern"] = pattern
                    save_user_settings(settings)
                    print(green(f"✓ Saved. Example: {detail}"))
            elif raw == "3":
                print("\nJapanese series presentation")
                print("This affects the library-facing series name only; TVDB identity is unchanged.")
                print("  1 — Ask me once per series when both titles are available")
                print("  2 — Always prefer English, Romaji fallback")
                print("  3 — Always prefer Romaji, English fallback")
                print("  4 — Cancel")
                pref_raw = input("Choose: ").strip()
                if pref_raw == "1":
                    settings["japanese_series_name_prompt"] = True
                    save_user_settings(settings)
                    print(green("✓ Kurina will ask once per Japanese series and remember the exact choice."))
                elif pref_raw == "2":
                    settings["japanese_series_name_prompt"] = False
                    settings["japanese_series_name_preference"] = JapaneseNamePreference.ENGLISH_THEN_ROMAJI.value
                    save_user_settings(settings)
                    print(green("✓ Japanese series naming: English → Romaji automatically."))
                elif pref_raw == "3":
                    settings["japanese_series_name_prompt"] = False
                    settings["japanese_series_name_preference"] = JapaneseNamePreference.ROMAJI_THEN_ENGLISH.value
                    save_user_settings(settings)
                    print(green("✓ Japanese series naming: Romaji → English automatically."))
            continue
        if choice == "4":
            series_preferences_menu()
            continue
        if choice == "5":
            app_support_root().mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin" and shutil.which("open"):
                subprocess.run(["open", str(app_support_root())])
            else:
                print(app_support_root())
            continue
        if choice == "6" or not choice:
            return 0
        print("Invalid selection.")


def interactive_main() -> int:
    """Compatibility entry point; the canonical product UI lives in kurina.ui."""
    from kurina.ui.cli import run
    return run()


# ---------- developer/test CLI ----------

def analyse_json_cli(json_path: Path, filename: str, profile_path: Path, titles_path: Optional[Path]) -> int:
    script_dir = Path(__file__).resolve().parent
    profile = load_profile(profile_path)
    if titles_path:
        profile = dict(profile)
        profile["titles"] = dict(profile.get("titles", {}))
        try:
            rel = titles_path.resolve().relative_to(script_dir.resolve())
            profile["titles"]["csv"] = str(rel)
        except ValueError:
            # Direct external path: load manually below.
            pass
    if titles_path and not str(titles_path.resolve()).startswith(str(script_dir.resolve())):
        titles = TitleDB()
        with titles_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                season, episode = int(row["season"]), int(row["episode"])
                title = row["title"].strip()
                titles.by_season_episode[(season, episode)] = title
                if (row.get("absolute") or "").strip():
                    titles.by_absolute[int(row["absolute"])] = (season, episode, title)
    else:
        titles = load_titles(script_dir, profile)

    data = json.loads(json_path.read_text(encoding="utf-8"))
    fake_source = Path("/Test/Season 01 - Test Arc") / filename
    output_root = Path("/Test") / output_folder_name(profile)
    plan = build_plan(fake_source, data, profile, titles, output_root)
    print("\n".join(describe_plan(plan, profile)))
    print("\nStatus:", plan.status)
    if plan.roles:
        print("Track order:", [plan.roles[r].id for r in role_order(plan, profile)])
    return 0 if plan.status in {"READY", "INCOMPLETE"} else 1


def main() -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--analyse-json", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--filename", default="Bleach 01 Remaster.mkv", help=argparse.SUPPRESS)
    parser.add_argument("--profile", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--titles", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.analyse_json:
        profile = args.profile or Path(__file__).resolve().parent / "profiles" / "Bleach.json"
        return analyse_json_cli(args.analyse_json, args.filename, profile, args.titles)
    return interactive_main()


if __name__ == "__main__":
    raise SystemExit(main())
