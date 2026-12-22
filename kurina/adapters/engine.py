from __future__ import annotations

from pathlib import Path
from typing import Optional

from kurina.engine import runtime
from kurina.domain.batch import RunOutcome

APP_ROOT = Path(__file__).resolve().parents[2]


class EngineAdapter:
    """Strangler boundary around Kurina's validated compatibility runtime.

    v0.7 keeps proven media-processing behaviour behind one adapter while domain
    and application policy are extracted incrementally. New product code should
    depend on this boundary rather than importing ``engine.runtime`` directly.
    """

    @property
    def app_root(self) -> Path:
        return APP_ROOT

    def initialise(self):
        return runtime.initialise_persistent_storage(APP_ROOT)

    def choose_folder(self, prompt: str) -> Optional[Path]:
        return runtime.choose_folder(prompt)

    def remux(self, target: Path) -> RunOutcome:
        return runtime.media_workflow(APP_ROOT, input_root=target)

    def assess(self, target: Path, scope_choice: Optional[str] = None) -> RunOutcome:
        return runtime.assess_existing_library(APP_ROOT, library_root=target, scope_choice=scope_choice)

    def recover(self, target: Path) -> RunOutcome:
        return runtime.recover_incomplete_outputs(APP_ROOT, target=target)

    def choose_scope(self, target: Path):
        return runtime.choose_assessment_scope(target)

    def reports(self) -> int:
        return runtime.reports_menu(APP_ROOT)

    def settings(self) -> int:
        return runtime.settings_menu(APP_ROOT)

    def metadata_profiles(self):
        return runtime.metadata_profiles(APP_ROOT)

    def display_series_name(self, profile: dict) -> str:
        return runtime.display_series_name(profile)

    def series_id(self, profile: dict):
        return runtime._series_id_from_profile(profile)

    def episode_order_label(self, profile: dict, key: Optional[str] = None) -> str:
        return runtime.episode_order_label(profile, key)

    def open_path(self, path: Path) -> None:
        runtime._open_file(path)
