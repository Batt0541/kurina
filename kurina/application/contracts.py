from __future__ import annotations

from dataclasses import dataclass
from typing import List

from kurina.domain.presentation import JapaneseNamePreference
from kurina.domain.text import is_latin_presentation_text


@dataclass(frozen=True)
class ContractIssue:
    code: str
    message: str


def validate_series_profile_contract(profile: dict) -> List[ContractIssue]:
    """Validate identity/presentation invariants before a series workflow acts.

    This is intentionally independent of Terminal, TVDB and MKVToolNix.  It
    catches internally contradictory state even if an upstream resolver made a
    mistake.
    """
    issues: List[ContractIssue] = []
    metadata = profile.get("metadata", {}) if isinstance(profile.get("metadata"), dict) else {}
    media_kind = str(profile.get("media_kind") or metadata.get("media_kind") or "series").strip().lower()
    if media_kind != "series":
        return issues

    provider = str(metadata.get("provider") or "").strip().lower()
    series_id = metadata.get("series_id")
    if provider == "thetvdb":
        try:
            if int(series_id) <= 0:
                raise ValueError
        except (TypeError, ValueError):
            issues.append(ContractIssue("identity.tvdb_id", "TheTVDB series identity is missing or invalid"))

    identity = profile.get("series_identity") if isinstance(profile.get("series_identity"), dict) else {}
    if identity:
        identity_provider = str(identity.get("provider") or "").strip().lower()
        if provider and identity_provider and provider != identity_provider:
            issues.append(ContractIssue(
                "identity.provider_mismatch",
                f"Profile identity disagrees about provider ({provider} vs {identity_provider})",
            ))
        embedded_id = identity.get("provider_series_id")
        try:
            if series_id is not None and embedded_id is not None and int(series_id) != int(embedded_id):
                issues.append(ContractIssue(
                    "identity.provider_id_mismatch",
                    f"Profile identity disagrees about provider series ID ({series_id} vs {embedded_id})",
                ))
        except (TypeError, ValueError):
            issues.append(ContractIssue("identity.provider_id_invalid", "Embedded provider series identity is invalid"))

    presentation_obj = profile.get("series_presentation") if isinstance(profile.get("series_presentation"), dict) else {}
    presentation = str(profile.get("library_name") or profile.get("show_name") or profile.get("profile_name") or "").strip()
    if not presentation:
        issues.append(ContractIssue("presentation.missing", "Library-facing series name is missing"))
    explicit_name = str(presentation_obj.get("name") or "").strip()
    if explicit_name and presentation and explicit_name != presentation:
        issues.append(ContractIssue(
            "presentation.name_mismatch",
            f"Explicit series presentation disagrees with library name ({explicit_name!r} vs {presentation!r})",
        ))
    legacy_source = str(metadata.get("presentation_name_source") or "").strip()
    explicit_source = str(presentation_obj.get("source") or "").strip()
    if legacy_source and explicit_source and legacy_source != explicit_source:
        issues.append(ContractIssue(
            "presentation.source_mismatch",
            f"Presentation provenance disagrees ({legacy_source} vs {explicit_source})",
        ))

    original = str(identity.get("original_language") or profile.get("original_language") or "").strip().lower()
    generated = bool(metadata.get("generated"))
    if generated and original in {"ja", "jpn", "japanese"}:
        if presentation and not is_latin_presentation_text(presentation):
            issues.append(ContractIssue(
                "presentation.non_latin_japanese",
                "Japanese series presentation must be English or trusted Latin-script romaji",
            ))
        source = str(presentation_obj.get("source") or metadata.get("presentation_name_source") or "").strip()
        trusted_sources = {"tvdb:eng", "identity-hint", "tvdb:jpn-romaji", "provider:jpn-romaji", "user-choice"}
        if source and source not in trusted_sources:
            issues.append(ContractIssue(
                "presentation.untrusted_source",
                f"Generated Japanese presentation has untrusted provenance: {source}",
            ))
        pref = presentation_obj.get("preference") or metadata.get("presentation_preference")
        if pref:
            parsed = JapaneseNamePreference.parse(pref)
            if str(pref) not in {p.value for p in JapaneseNamePreference}:
                issues.append(ContractIssue(
                    "presentation.preference_invalid",
                    f"Unknown Japanese naming preference: {pref} (resolved fallback would be {parsed.value})",
                ))

    return issues
