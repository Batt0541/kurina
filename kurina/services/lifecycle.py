from __future__ import annotations

import os
from kurina.domain.batch import RunOutcome
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from kurina.adapters import EngineAdapter
from kurina.domain import Intent, ScopeType
from kurina.services.session import finish_session, start_session
from kurina.storage import default_database


@contextmanager
def _session_environment(session_id: str):
    previous = os.environ.get("KURINA_SESSION_ID")
    os.environ["KURINA_SESSION_ID"] = session_id
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("KURINA_SESSION_ID", None)
        else:
            os.environ["KURINA_SESSION_ID"] = previous


class LifecycleService:
    """One product lifecycle: understand → assess → plan → execute → verify.

    v0.7 keeps the validated compatibility engine behind ``EngineAdapter`` while
    lifecycle/session ownership stays reusable by future interfaces.
    """

    def __init__(self, engine: Optional[EngineAdapter] = None):
        self.engine = engine or EngineAdapter()

    def bootstrap_series_registry(self) -> None:
        db = default_database()
        for profile in self.engine.metadata_profiles():
            sid = self.engine.series_id(profile)
            if sid is None:
                continue
            meta = profile.get("metadata", {}) if isinstance(profile.get("metadata"), dict) else {}
            identity = profile.get("series_identity", {}) if isinstance(profile.get("series_identity"), dict) else {}
            presentation = profile.get("series_presentation", {}) if isinstance(profile.get("series_presentation"), dict) else {}
            default_order = str(meta.get("default_episode_order") or "auto")
            db.register_series(
                sid,
                self.engine.display_series_name(profile),
                default_order,
                self.engine.episode_order_label(profile, default_order),
                provider_name=str(identity.get("provider_name") or meta.get("provider_name") or profile.get("profile_name") or ""),
                original_language=str(identity.get("original_language") or profile.get("original_language") or ""),
                presentation_source=str(presentation.get("source") or meta.get("presentation_name_source") or ""),
                presentation_preference=str(presentation.get("preference") or meta.get("presentation_preference") or ""),
            )
        db.migrate_v050_episode_order_defaults_once()
        db.import_legacy_assessment_states_once(Path.home() / "Library" / "Application Support" / "Kurina" / "Library State")

    def _run(self, session, operation) -> RunOutcome:
        with _session_environment(session.id):
            try:
                outcome = operation()
                if not isinstance(outcome, RunOutcome):
                    raise TypeError("Workflow returned no explicit outcome")
            except KeyboardInterrupt:
                outcome = RunOutcome("cancelled")
            except Exception:
                self._finish(session, RunOutcome("failed"))
                raise
            self._finish(session, outcome)
            return outcome

    @staticmethod
    def _finish(session, outcome):
        finish_session(session, outcome.status)
        default_database().record_action(session.id, session.intent.value, outcome.verdict,
                                         outcome.status, vars(outcome))

    def remux(self, target: Path) -> RunOutcome:
        session = start_session(intent=Intent.REMUX, target=target, scope_type=ScopeType.BATCH)
        return self._run(session, lambda: self.engine.remux(target))

    def assess(self, target: Path, scope_choice: str, scope_season: Optional[int] = None) -> RunOutcome:
        scope_type = ScopeType.SEASON if scope_choice.startswith("season:") else ScopeType(scope_choice)
        session = start_session(intent=Intent.ASSESS, target=target, scope_type=scope_type,
                                scope_season=scope_season)
        return self._run(session, lambda: self.engine.assess(target, scope_choice))

    def recover(self, target: Path) -> RunOutcome:
        session = start_session(intent=Intent.RECOVER, target=target, scope_type=ScopeType.BATCH)
        return self._run(session, lambda: self.engine.recover(target))
