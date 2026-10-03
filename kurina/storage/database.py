from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional

DB_SCHEMA_VERSION = 3


def app_support_root() -> Path:
    return Path.home() / "Library" / "Application Support" / "Kurina"


def default_database_path() -> Path:
    return app_support_root() / "Kurina.db"


class KurinaDatabase:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or default_database_path())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialise()

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def _initialise(self) -> None:
        with self.connect() as con:
            con.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS series (
                    series_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider TEXT NOT NULL DEFAULT 'thetvdb',
                    provider_series_id INTEGER,
                    provider_name TEXT NOT NULL DEFAULT '',
                    original_language TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL,
                    presentation_source TEXT NOT NULL DEFAULT '',
                    presentation_preference TEXT NOT NULL DEFAULT '',
                    episode_order TEXT NOT NULL DEFAULT 'auto',
                    episode_order_label TEXT NOT NULL DEFAULT 'Auto (TheTVDB default)',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(provider, provider_series_id)
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    intent TEXT NOT NULL,
                    target_path TEXT NOT NULL,
                    provider_series_id INTEGER,
                    series_name TEXT,
                    scope_type TEXT NOT NULL,
                    scope_season INTEGER,
                    episode_order TEXT,
                    output_root TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assessments (
                    assessment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    provider_series_id INTEGER,
                    target_path TEXT NOT NULL,
                    scope_type TEXT NOT NULL,
                    scope_season INTEGER,
                    report_path TEXT,
                    generated_at TEXT NOT NULL,
                    pass_count INTEGER NOT NULL DEFAULT 0,
                    needs_work_count INTEGER NOT NULL DEFAULT 0,
                    critical_count INTEGER NOT NULL DEFAULT 0,
                    missing_count INTEGER NOT NULL DEFAULT 0,
                    payload_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS actions (
                    action_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    kind TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_decisions (
                    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_series_id INTEGER,
                    decision_key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(provider_series_id, decision_key)
                );
                CREATE TABLE IF NOT EXISTS episode_order_maps (
                    provider_series_id INTEGER NOT NULL,
                    tvdb_episode_id INTEGER NOT NULL,
                    order_key TEXT NOT NULL,
                    season INTEGER NOT NULL,
                    episode INTEGER NOT NULL,
                    absolute INTEGER,
                    title TEXT,
                    PRIMARY KEY(provider_series_id, tvdb_episode_id, order_key)
                );
                """
            )
            # Additive schema migration: older Kurina databases keep all state.
            existing_columns = {row[1] for row in con.execute("PRAGMA table_info(series)").fetchall()}
            for column, ddl in {
                "provider_name": "TEXT NOT NULL DEFAULT ''",
                "original_language": "TEXT NOT NULL DEFAULT ''",
                "presentation_source": "TEXT NOT NULL DEFAULT ''",
                "presentation_preference": "TEXT NOT NULL DEFAULT ''",
            }.items():
                if column not in existing_columns:
                    con.execute(f"ALTER TABLE series ADD COLUMN {column} {ddl}")
            con.execute(
                "INSERT OR REPLACE INTO schema_meta(key,value) VALUES('schema_version',?)",
                (str(DB_SCHEMA_VERSION),),
            )

    def register_series(self, provider_series_id: int, display_name: str,
                        default_order: str = "auto", default_label: str = "Auto (TheTVDB default)",
                        *, provider_name: str = "", original_language: str = "",
                        presentation_source: str = "", presentation_preference: str = "") -> None:
        """Register stable provider identity separately from library presentation."""
        now = datetime.now().isoformat(timespec="seconds")
        with self.connect() as con:
            row = con.execute(
                "SELECT series_id FROM series WHERE provider='thetvdb' AND provider_series_id=?",
                (int(provider_series_id),),
            ).fetchone()
            if row:
                con.execute(
                    """UPDATE series SET display_name=?, provider_name=?, original_language=?,
                       presentation_source=?, presentation_preference=?, updated_at=?
                       WHERE provider='thetvdb' AND provider_series_id=?""",
                    (display_name, provider_name, original_language, presentation_source,
                     presentation_preference, now, int(provider_series_id)),
                )
            else:
                con.execute(
                    """INSERT INTO series(provider,provider_series_id,provider_name,original_language,display_name,
                       presentation_source,presentation_preference,episode_order,episode_order_label,created_at,updated_at)
                       VALUES('thetvdb',?,?,?,?,?,?,?,?,?,?)""",
                    (int(provider_series_id), provider_name, original_language, display_name, presentation_source,
                     presentation_preference, default_order, default_label, now, now),
                )

    def get_episode_order(self, provider_series_id: int, fallback: str = "auto") -> str:
        with self.connect() as con:
            row = con.execute(
                "SELECT episode_order FROM series WHERE provider='thetvdb' AND provider_series_id=?",
                (int(provider_series_id),),
            ).fetchone()
        return str(row["episode_order"]) if row and row["episode_order"] else fallback

    def get_episode_order_label(self, provider_series_id: int, fallback: str = "Auto (TheTVDB default)") -> str:
        with self.connect() as con:
            row = con.execute(
                "SELECT episode_order_label FROM series WHERE provider='thetvdb' AND provider_series_id=?",
                (int(provider_series_id),),
            ).fetchone()
        return str(row["episode_order_label"]) if row and row["episode_order_label"] else fallback

    def set_episode_order(self, provider_series_id: int, order_key: str, label: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.connect() as con:
            con.execute(
                "UPDATE series SET episode_order=?, episode_order_label=?, updated_at=? WHERE provider='thetvdb' AND provider_series_id=?",
                (order_key, label, now, int(provider_series_id)),
            )

    def migrate_v050_episode_order_defaults_once(self) -> int:
        """Undo the v0.5.0 One Piece Streaming default without touching media.

        v0.5.0 automatically seeded One Piece as regional/Streaming Order before
        alternate-order retrieval had been validated. v0.5.1 moves that specific
        generated default back to Auto once. Future user choices remain persistent.
        """
        marker = "v051_episode_order_default_migration"
        if self.get_meta(marker) == "done":
            return 0
        changed = 0
        now = datetime.now().isoformat(timespec="seconds")
        with self.connect() as con:
            row = con.execute(
                "SELECT episode_order,episode_order_label FROM series WHERE provider='thetvdb' AND provider_series_id=81797"
            ).fetchone()
            if row and str(row["episode_order"]) == "regional" and str(row["episode_order_label"]) == "Streaming Order":
                con.execute(
                    "UPDATE series SET episode_order='auto', episode_order_label='Auto (TheTVDB default)', updated_at=? "
                    "WHERE provider='thetvdb' AND provider_series_id=81797",
                    (now,),
                )
                changed = 1
        self.set_meta(marker, "done")
        return changed

    def series_rows(self) -> List[sqlite3.Row]:
        with self.connect() as con:
            return list(con.execute("SELECT * FROM series ORDER BY lower(display_name)"))

    def get_meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self.connect() as con:
            row = con.execute("SELECT value FROM schema_meta WHERE key=?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as con:
            con.execute("INSERT OR REPLACE INTO schema_meta(key,value) VALUES(?,?)", (key, value))

    def import_legacy_assessment_states_once(self, state_dir: Path) -> int:
        """Index pre-v0.5 JSON assessment state without deleting or rewriting it."""
        marker = "legacy_assessment_state_import_v1"
        if self.get_meta(marker) == "done":
            return 0
        imported = 0
        if state_dir.exists():
            for path in sorted(state_dir.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        continue
                    counts = data.get("counts", {}) if isinstance(data.get("counts"), dict) else {}
                    scope = data.get("scope", {}) if isinstance(data.get("scope"), dict) else {}
                    target = str(data.get("library_path") or "")
                    if not target:
                        continue
                    series_name = str(data.get("series_name") or data.get("profile") or "")
                    provider_series_id = None
                    with self.connect() as con:
                        row = con.execute("SELECT provider_series_id FROM series WHERE lower(display_name)=lower(?)", (series_name,)).fetchone()
                        if row:
                            provider_series_id = row["provider_series_id"]
                    self.record_assessment(
                        session_id=None, provider_series_id=provider_series_id, target_path=target,
                        scope_type=str(scope.get("type") or "series"), scope_season=scope.get("season"),
                        report_path=str(data.get("report_html") or "") or None,
                        pass_count=int(counts.get("quality_pass") or 0),
                        needs_work_count=int(counts.get("quality_needs_work") or 0),
                        critical_count=int(counts.get("quality_critical") or 0),
                        missing_count=int(counts.get("missing") or 0),
                        payload={"legacy_state_path": str(path), "imported_from_version": data.get("app_version")},
                    )
                    imported += 1
                except Exception:
                    continue
        self.set_meta(marker, "done")
        return imported


    def get_user_decision(self, provider_series_id: int, decision_key: str):
        with self.connect() as con:
            row = con.execute(
                "SELECT value_json FROM user_decisions WHERE provider_series_id=? AND decision_key=?",
                (int(provider_series_id), str(decision_key)),
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(str(row["value_json"]))
        except Exception:
            return None

    def set_user_decision(self, provider_series_id: int, decision_key: str, value) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        payload = json.dumps(value, ensure_ascii=False)
        with self.connect() as con:
            con.execute(
                """INSERT INTO user_decisions(provider_series_id,decision_key,value_json,created_at,updated_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(provider_series_id,decision_key) DO UPDATE SET
                       value_json=excluded.value_json, updated_at=excluded.updated_at""",
                (int(provider_series_id), str(decision_key), payload, now, now),
            )

    def clear_user_decision(self, provider_series_id: int, decision_key: str) -> None:
        with self.connect() as con:
            con.execute(
                "DELETE FROM user_decisions WHERE provider_series_id=? AND decision_key=?",
                (int(provider_series_id), str(decision_key)),
            )

    def user_decisions_for_series(self, provider_series_id: int) -> List[dict]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT decision_key,value_json,updated_at FROM user_decisions WHERE provider_series_id=? ORDER BY decision_key",
                (int(provider_series_id),),
            ).fetchall()
        result = []
        for row in rows:
            try:
                value = json.loads(str(row["value_json"]))
            except Exception:
                value = None
            result.append({"decision_key": str(row["decision_key"]), "value": value, "updated_at": str(row["updated_at"])})
        return result

    def create_session(self, *, session_id: str, intent: str, target_path: str,
                       provider_series_id: Optional[int], series_name: str, scope_type: str,
                       scope_season: Optional[int], episode_order: str, output_root: Optional[str]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.connect() as con:
            con.execute(
                """INSERT OR REPLACE INTO sessions(session_id,intent,target_path,provider_series_id,series_name,scope_type,scope_season,episode_order,output_root,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,'active',COALESCE((SELECT created_at FROM sessions WHERE session_id=?),?),?)""",
                (session_id, intent, target_path, provider_series_id, series_name, scope_type,
                 scope_season, episode_order, output_root, session_id, now, now),
            )

    def finish_session(self, session_id: str, status: str = "complete") -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.connect() as con:
            con.execute("UPDATE sessions SET status=?, updated_at=? WHERE session_id=?", (status, now, session_id))

    def record_action(self, session_id: Optional[str], kind: str, summary: str,
                      status: str = "complete", payload: Optional[Dict] = None) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.connect() as con:
            con.execute(
                "INSERT INTO actions(session_id,kind,summary,status,payload_json,created_at) VALUES(?,?,?,?,?,?)",
                (session_id, kind, summary, status, json.dumps(payload or {}, ensure_ascii=False), now),
            )

    def record_assessment(self, *, session_id: Optional[str], provider_series_id: Optional[int],
                          target_path: str, scope_type: str, scope_season: Optional[int],
                          report_path: Optional[str], pass_count: int, needs_work_count: int,
                          critical_count: int, missing_count: int, payload: Optional[Dict] = None) -> None:
        with self.connect() as con:
            con.execute(
                """INSERT INTO assessments(session_id,provider_series_id,target_path,scope_type,scope_season,report_path,generated_at,pass_count,needs_work_count,critical_count,missing_count,payload_json)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (session_id, provider_series_id, target_path, scope_type, scope_season, report_path,
                 datetime.now().isoformat(timespec="seconds"), pass_count, needs_work_count,
                 critical_count, missing_count, json.dumps(payload or {}, ensure_ascii=False)),
            )
            if session_id and provider_series_id is not None:
                series = con.execute("SELECT display_name,episode_order FROM series WHERE provider='thetvdb' AND provider_series_id=?", (int(provider_series_id),)).fetchone()
                if series:
                    con.execute("UPDATE sessions SET provider_series_id=?, series_name=?, episode_order=?, updated_at=? WHERE session_id=?",
                                (int(provider_series_id), series["display_name"], series["episode_order"], datetime.now().isoformat(timespec="seconds"), session_id))

    def store_order_map(self, provider_series_id: int, order_key: str, rows: Iterable[Dict]) -> None:
        with self.connect() as con:
            for row in rows:
                try:
                    eid = int(row.get("tvdb_episode_id"))
                    season = int(row.get("season"))
                    episode = int(row.get("episode"))
                except (TypeError, ValueError):
                    continue
                con.execute(
                    """INSERT OR REPLACE INTO episode_order_maps(provider_series_id,tvdb_episode_id,order_key,season,episode,absolute,title)
                       VALUES(?,?,?,?,?,?,?)""",
                    (int(provider_series_id), eid, order_key, season, episode,
                     row.get("absolute"), row.get("title") or ""),
                )


_default_db: Optional[KurinaDatabase] = None


def default_database() -> KurinaDatabase:
    global _default_db
    if _default_db is None:
        _default_db = KurinaDatabase()
    return _default_db
