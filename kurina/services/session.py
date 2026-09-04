from __future__ import annotations

import uuid
from pathlib import Path
from typing import Optional

from kurina.domain import Intent, KurinaSession, ScopeType
from kurina.storage import default_database


def start_session(*, intent: Intent, target: Path, series_tvdb_id: Optional[int] = None,
                  series_name: str = "", scope_type: ScopeType = ScopeType.BATCH,
                  scope_season: Optional[int] = None, episode_order: str = "auto",
                  output_root: Optional[Path] = None) -> KurinaSession:
    session = KurinaSession(
        id=str(uuid.uuid4()), intent=intent, target=target, series_tvdb_id=series_tvdb_id,
        series_name=series_name, scope_type=scope_type, scope_season=scope_season,
        episode_order=episode_order, output_root=output_root,
    )
    default_database().create_session(
        session_id=session.id, intent=session.intent.value, target_path=str(session.target),
        provider_series_id=session.series_tvdb_id, series_name=session.series_name,
        scope_type=session.scope_type.value, scope_season=session.scope_season,
        episode_order=session.episode_order,
        output_root=str(session.output_root) if session.output_root else None,
    )
    return session


def finish_session(session: KurinaSession, status: str = "complete") -> None:
    session.status = status
    default_database().finish_session(session.id, status)
