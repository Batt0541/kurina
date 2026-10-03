from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from kurina.domain.presentation import JapaneseNamePreference
from .database import app_support_root

DEFAULT_FILENAME_PATTERN = "{show} s{season:02d}e{episode:02d} - {title}.mkv"


class SettingsError(RuntimeError):
    """Persistent settings exist but cannot be trusted."""



def settings_dir() -> Path:
    return app_support_root() / "Settings"


def settings_path() -> Path:
    return settings_dir() / "settings.json"


def default_settings() -> dict:
    return {
        "output_root": str(Path.home() / "Downloads" / "Kurina Output"),
        "filename_pattern": DEFAULT_FILENAME_PATTERN,
        # Ask once per Japanese series when both trusted English and Romaji titles
        # exist. The fallback preference is used when the user presses Return or
        # when only one presentation candidate is available.
        "japanese_series_name_prompt": True,
        "japanese_series_name_preference": JapaneseNamePreference.ENGLISH_THEN_ROMAJI.value,
    }


def load_user_settings() -> dict:
    data = default_settings()
    path = settings_path()
    if not path.exists():
        return data
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SettingsError(
            f"Kurina settings exist but could not be read safely: {path} ({type(exc).__name__})"
        ) from exc
    if not isinstance(loaded, dict):
        raise SettingsError(f"Kurina settings must contain a JSON object: {path}")
    data.update({k: v for k, v in loaded.items() if v not in {None, ""}})
    return data


def save_user_settings(data: dict) -> None:
    directory = settings_dir()
    directory.mkdir(parents=True, exist_ok=True)
    target = settings_path()
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    # Atomic replacement prevents a crash/power interruption from leaving a
    # half-written settings file that could silently redirect managed output.
    fd, temp_name = tempfile.mkstemp(prefix="settings.", suffix=".tmp", dir=str(directory))
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink(missing_ok=True)


def kurina_output_base() -> Path:
    raw = load_user_settings().get("output_root") or (Path.home() / "Downloads" / "Kurina Output")
    return Path(str(raw)).expanduser()
