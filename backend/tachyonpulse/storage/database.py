"""SQLite metadata store. Parameterized SQL only, foreign keys on, WAL, one
serialized connection (writes are short and rare relative to captures)."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS processes (
    id TEXT PRIMARY KEY, host_id TEXT NOT NULL, pid INTEGER NOT NULL, creation_time REAL NOT NULL,
    exe TEXT, python_version TEXT, label TEXT,
    UNIQUE (host_id, pid, creation_time)
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, process_id TEXT REFERENCES processes(id), provider TEXT NOT NULL,
    synthetic INTEGER NOT NULL, mode TEXT NOT NULL, sampling_rate_hz INTEGER NOT NULL,
    duration_seconds INTEGER NOT NULL, blocker_threshold_ms REAL NOT NULL, max_session_seconds INTEGER NOT NULL,
    status TEXT NOT NULL, failure_code TEXT, failure_reason TEXT, created_at TEXT NOT NULL,
    started_at TEXT, ended_at TEXT, label TEXT, scenario TEXT, pid INTEGER
);
CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL, total_samples INTEGER NOT NULL, duration_seconds REAL NOT NULL,
    measurement TEXT NOT NULL, mode TEXT NOT NULL, synthetic INTEGER NOT NULL, status TEXT NOT NULL,
    captured_at TEXT NOT NULL, artifact_path TEXT NOT NULL, schema_version INTEGER NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0, name TEXT,
    UNIQUE (session_id, sequence)
);
CREATE INDEX IF NOT EXISTS idx_profiles_session ON profiles(session_id, captured_at);
CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    profile_id TEXT REFERENCES profiles(id) ON DELETE SET NULL, type TEXT NOT NULL, kind TEXT,
    severity TEXT NOT NULL, confidence TEXT NOT NULL, evidence TEXT NOT NULL, stack_json TEXT NOT NULL,
    observed_samples INTEGER NOT NULL, estimated_observed_ms REAL, threshold_ms REAL NOT NULL,
    source TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alerts_session ON alerts(session_id, created_at);
CREATE TABLE IF NOT EXISTS dumps (
    id TEXT PRIMARY KEY, session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL, pid INTEGER NOT NULL,
    creation_time REAL, reason TEXT NOT NULL, mode TEXT NOT NULL, method TEXT NOT NULL, status TEXT NOT NULL,
    error_code TEXT, error_message TEXT, captured_at TEXT NOT NULL, artifact_path TEXT
);
CREATE INDEX IF NOT EXISTS idx_dumps_time ON dumps(captured_at);
CREATE TABLE IF NOT EXISTS health_targets (
    id TEXT PRIMARY KEY, pid INTEGER NOT NULL, creation_time REAL NOT NULL, url TEXT NOT NULL,
    interval_seconds REAL NOT NULL, timeout_ms INTEGER NOT NULL, failure_threshold INTEGER NOT NULL,
    cooldown_seconds INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY, session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    profile_id TEXT REFERENCES profiles(id) ON DELETE SET NULL, format TEXT NOT NULL,
    artifact_path TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    target TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS load_results (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    requests INTEGER NOT NULL, elapsed_seconds REAL NOT NULL, latency_p99_ms REAL NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS endpoint_snapshots (
    report_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    application TEXT NOT NULL, endpoint TEXT NOT NULL, requests INTEGER NOT NULL,
    p95_ms REAL NOT NULL, server_errors INTEGER NOT NULL, severity TEXT NOT NULL,
    anomaly REAL, PRIMARY KEY (report_id,endpoint)
);
"""


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if version < SCHEMA_VERSION:
                self._conn.executescript(_SCHEMA)
                self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> None:
        with self._lock:
            self._conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def transaction(self, statements: list[tuple[str, Iterable[Any]]]) -> None:
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                for sql, params in statements:
                    self._conn.execute(sql, tuple(params))
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()
