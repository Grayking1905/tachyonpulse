"""Typed access to the SQLite tables. Blocking; call via asyncio.to_thread from async code."""
from __future__ import annotations

import json
import socket
from datetime import datetime, timezone

from ..models.alert import Alert
from ..models.profile import ProfileSnapshot
from ..models.session import SessionInfo
from .database import Database
from .profile_store import ProfileStore, new_id

HOST_ID = socket.gethostname()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Repository:
    def __init__(self, db: Database, store: ProfileStore, max_dumps: int = 100,
                 max_profiles_per_session: int = 200):
        self.db, self.store = db, store
        self.max_dumps = max_dumps
        self.max_profiles_per_session = max_profiles_per_session

    # ---- processes / sessions
    def upsert_process(self, pid: int, creation_time: float, exe: str | None, version: str | None) -> str:
        row = self.db.one("SELECT id FROM processes WHERE host_id=? AND pid=? AND creation_time=?",
                          (HOST_ID, pid, creation_time))
        if row:
            return row["id"]
        pid_ = new_id("proc")
        self.db.execute("INSERT INTO processes (id, host_id, pid, creation_time, exe, python_version) "
                        "VALUES (?,?,?,?,?,?)", (pid_, HOST_ID, pid, creation_time, exe, version))
        return pid_

    def create_session(self, s: SessionInfo, process_id: str | None) -> None:
        self.db.execute(
            "INSERT INTO sessions (id, process_id, provider, synthetic, mode, sampling_rate_hz, duration_seconds, "
            "blocker_threshold_ms, max_session_seconds, status, created_at, label, scenario, pid) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (s.id, process_id, s.provider, int(s.synthetic), s.mode, s.sampling_rate_hz, s.duration_seconds,
             s.blocker_threshold_ms, s.max_session_seconds, s.status, s.created_at, s.label, s.scenario, s.pid))

    _SESSION_FIELDS = {"status", "failure_code", "failure_reason", "started_at", "ended_at"}

    def update_session(self, session_id: str, **fields) -> None:
        bad = set(fields) - self._SESSION_FIELDS
        if bad:
            raise ValueError(f"unknown session fields: {bad}")
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE sessions SET {cols} WHERE id=?", (*fields.values(), session_id))

    def _to_info(self, r: dict) -> SessionInfo:
        seq = self.db.one("SELECT COALESCE(MAX(sequence),0) AS n FROM profiles WHERE session_id=?", (r["id"],))
        return SessionInfo(
            id=r["id"], provider=r["provider"], synthetic=bool(r["synthetic"]), pid=r["pid"], mode=r["mode"],
            duration_seconds=r["duration_seconds"], sampling_rate_hz=r["sampling_rate_hz"],
            blocker_threshold_ms=r["blocker_threshold_ms"], max_session_seconds=r["max_session_seconds"],
            status=r["status"], failure_code=r["failure_code"], failure_reason=r["failure_reason"],
            created_at=r["created_at"], started_at=r["started_at"], ended_at=r["ended_at"], label=r["label"],
            scenario=r["scenario"], sequence=seq["n"] if seq else 0)

    def get_session(self, session_id: str) -> SessionInfo | None:
        r = self.db.one("SELECT * FROM sessions WHERE id=?", (session_id,))
        return self._to_info(r) if r else None

    def list_sessions(self, limit: int = 50, offset: int = 0) -> list[SessionInfo]:
        rows = self.db.query("SELECT * FROM sessions ORDER BY created_at DESC LIMIT ? OFFSET ?",
                             (min(limit, 200), max(offset, 0)))
        return [self._to_info(r) for r in rows]

    def fail_stale_sessions(self) -> int:
        """After a restart nothing can still be running; do not leave stale 'running' rows."""
        stale = self.db.query("SELECT id FROM sessions WHERE status IN ('created','validating','running','stopping')")
        for r in stale:
            self.update_session(r["id"], status="failed", failure_code="SERVER_RESTART",
                                failure_reason="Control plane restarted", ended_at=now_iso())
        return len(stale)

    # ---- profiles
    def add_profile(self, snap: ProfileSnapshot) -> None:
        path = self.store.save_profile(snap)
        self.db.execute(
            "INSERT INTO profiles (id, session_id, sequence, total_samples, duration_seconds, measurement, mode, "
            "synthetic, status, captured_at, artifact_path, schema_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (snap.profile_id, snap.session_id, snap.sequence, snap.total_samples, snap.duration_seconds,
             snap.measurement, snap.mode, int(snap.synthetic), snap.status, snap.captured_at, path,
             snap.schema_version))
        self._prune_profiles(snap.session_id)

    def _prune_profiles(self, session_id: str) -> None:
        rows = self.db.query("SELECT id FROM profiles WHERE session_id=? AND pinned=0 "
                             "ORDER BY sequence DESC LIMIT -1 OFFSET ?",
                             (session_id, self.max_profiles_per_session))
        for r in rows:
            self.db.execute("DELETE FROM profiles WHERE id=?", (r["id"],))
            self.store.delete_profile(r["id"])

    def list_profiles(self, session_id: str, limit: int = 100) -> list[dict]:
        return self.db.query("SELECT id, session_id, sequence, total_samples, duration_seconds, measurement, mode, "
                             "synthetic, status, captured_at, pinned, name FROM profiles WHERE session_id=? "
                             "ORDER BY sequence DESC LIMIT ?", (session_id, min(limit, 500)))

    def list_saved_profiles(self, limit: int = 100) -> list[dict]:
        return self.db.query("SELECT p.id, p.session_id, p.sequence, p.total_samples, p.mode, p.measurement, "
                             "p.synthetic, p.captured_at, p.name, s.pid, s.label, s.scenario FROM profiles p "
                             "JOIN sessions s ON s.id=p.session_id WHERE p.pinned=1 "
                             "ORDER BY p.captured_at DESC LIMIT ?", (min(limit, 500),))

    def pin_profile(self, profile_id: str, name: str | None) -> bool:
        if not self.db.one("SELECT 1 AS x FROM profiles WHERE id=?", (profile_id,)):
            return False
        self.db.execute("UPDATE profiles SET pinned=1, name=? WHERE id=?", (name, profile_id))
        return True

    def get_profile(self, profile_id: str) -> ProfileSnapshot | None:
        if not self.db.one("SELECT 1 AS x FROM profiles WHERE id=?", (profile_id,)):
            return None
        return self.store.load_profile(profile_id)

    def latest_profile_id(self, session_id: str) -> str | None:
        r = self.db.one("SELECT id FROM profiles WHERE session_id=? ORDER BY sequence DESC LIMIT 1", (session_id,))
        return r["id"] if r else None

    # ---- alerts
    def add_alerts(self, session_id: str, profile_id: str, alerts: list[Alert]) -> None:
        ts = now_iso()
        self.db.transaction([
            ("INSERT INTO alerts (id, session_id, profile_id, type, kind, severity, confidence, evidence, "
             "stack_json, observed_samples, estimated_observed_ms, threshold_ms, source, created_at) "
             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (new_id("alrt"), session_id, profile_id, a.type, a.kind, a.severity, a.confidence, a.evidence,
              json.dumps(a.stack), a.observed_samples, a.estimated_observed_ms, a.threshold_ms, a.source, ts))
            for a in alerts])

    def list_alerts(self, session_id: str, limit: int = 200) -> list[dict]:
        rows = self.db.query("SELECT * FROM alerts WHERE session_id=? ORDER BY created_at DESC LIMIT ?",
                             (session_id, min(limit, 1000)))
        for r in rows:
            r["stack"] = json.loads(r.pop("stack_json"))
        return rows

    # ---- dumps
    def add_dump(self, *, session_id: str | None, pid: int, creation_time: float | None, reason: str,
                 mode: str, method: str, status: str, text: str | None, error_code: str | None = None,
                 error_message: str | None = None) -> dict:
        dump_id = new_id("dump")
        path = self.store.save_dump(dump_id, text) if text is not None else None
        self.db.execute(
            "INSERT INTO dumps (id, session_id, pid, creation_time, reason, mode, method, status, error_code, "
            "error_message, captured_at, artifact_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (dump_id, session_id, pid, creation_time, reason, mode, method, status, error_code, error_message,
             now_iso(), path))
        old = self.db.query("SELECT id FROM dumps ORDER BY captured_at DESC LIMIT -1 OFFSET ?", (self.max_dumps,))
        for r in old:
            self.db.execute("DELETE FROM dumps WHERE id=?", (r["id"],))
            self.store.delete_dump(r["id"])
        return self.db.one("SELECT * FROM dumps WHERE id=?", (dump_id,)) or {}

    def list_dumps(self, limit: int = 100) -> list[dict]:
        return self.db.query("SELECT * FROM dumps ORDER BY captured_at DESC LIMIT ?", (min(limit, 500),))

    def get_dump(self, dump_id: str) -> dict | None:
        row = self.db.one("SELECT * FROM dumps WHERE id=?", (dump_id,))
        if row:
            row["text"] = self.store.load_dump(dump_id)
        return row

    # ---- health targets / reports / audit
    def add_health_target(self, **f) -> str:
        hid = new_id("hlth")
        self.db.execute("INSERT INTO health_targets (id, pid, creation_time, url, interval_seconds, timeout_ms, "
                        "failure_threshold, cooldown_seconds, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (hid, f["pid"], f["creation_time"], f["url"], f["interval_seconds"], f["timeout_ms"],
                         f["failure_threshold"], f["cooldown_seconds"], now_iso()))
        return hid

    def list_health_targets(self) -> list[dict]:
        return self.db.query("SELECT * FROM health_targets ORDER BY created_at DESC")

    def delete_health_target(self, hid: str) -> bool:
        exists = self.db.one("SELECT 1 AS x FROM health_targets WHERE id=?", (hid,))
        self.db.execute("DELETE FROM health_targets WHERE id=?", (hid,))
        return bool(exists)

    def add_report(self, report_id: str, session_id: str | None, profile_id: str | None, fmt: str, path: str) -> None:
        self.db.execute("INSERT INTO reports (id, session_id, profile_id, format, artifact_path, created_at) "
                        "VALUES (?,?,?,?,?,?)", (report_id, session_id, profile_id, fmt, path, now_iso()))

    def list_reports(self) -> list[dict]:
        return self.db.query("SELECT * FROM reports ORDER BY created_at DESC LIMIT 200")

    # ---- deletion and age-based cleanup
    # Rows go first, in one transaction; files are removed after the commit, so a failed delete
    # never leaves a row pointing at a missing file. Cascades remove alerts, load results and
    # endpoint snapshots; dumps and reports that referenced a deleted session or profile keep
    # their own data and get a NULL reference.

    def delete_session(self, session_id: str) -> bool:
        if not self.db.one("SELECT 1 AS x FROM sessions WHERE id=?", (session_id,)):
            return False
        profile_ids = [r["id"] for r in self.db.query("SELECT id FROM profiles WHERE session_id=?", (session_id,))]
        self.db.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        for pid in profile_ids:
            self.store.delete_profile(pid)
        return True

    def delete_profile(self, profile_id: str) -> bool:
        if not self.db.one("SELECT 1 AS x FROM profiles WHERE id=?", (profile_id,)):
            return False
        self.db.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
        self.store.delete_profile(profile_id)
        return True

    def delete_report(self, report_id: str) -> bool:
        if not self.db.one("SELECT 1 AS x FROM reports WHERE id=?", (report_id,)):
            return False
        self.db.execute("DELETE FROM reports WHERE id=?", (report_id,))
        self.store.delete_report(report_id)
        return True

    def delete_dump(self, dump_id: str) -> bool:
        if not self.db.one("SELECT 1 AS x FROM dumps WHERE id=?", (dump_id,)):
            return False
        self.db.execute("DELETE FROM dumps WHERE id=?", (dump_id,))
        self.store.delete_dump(dump_id)
        return True

    def cleanup(self, older_than: str) -> dict[str, int]:
        """Delete data created before the ISO timestamp `older_than`.

        Never touches an active session or its windows. Saved (pinned) profiles are kept, and so
        is the session that owns them. Health targets are configuration and are never removed.
        """
        active = "('created','validating','running','stopping')"
        profiles = [r["id"] for r in self.db.query(
            "SELECT p.id FROM profiles p JOIN sessions s ON s.id=p.session_id "
            f"WHERE p.pinned=0 AND p.captured_at < ? AND s.status NOT IN {active}", (older_than,))]
        sessions_sql = (f"FROM sessions s WHERE s.created_at < ? AND s.status NOT IN {active} "
                        "AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.session_id=s.id AND "
                        "(p.pinned=1 OR p.captured_at >= ?))")
        sessions = [r["id"] for r in self.db.query("SELECT s.id " + sessions_sql, (older_than, older_than))]
        dumps = [r["id"] for r in self.db.query("SELECT id FROM dumps WHERE captured_at < ?", (older_than,))]
        reports = [r["id"] for r in self.db.query("SELECT id FROM reports WHERE created_at < ?", (older_than,))]
        audit = self.db.one("SELECT count(*) AS n FROM audit_events WHERE ts < ?", (older_than,))["n"]
        # Sessions are deleted by id: the set was fixed above, before any profile was removed.
        self.db.transaction(
            [("DELETE FROM profiles WHERE id=?", (i,)) for i in profiles]
            + [("DELETE FROM sessions WHERE id=?", (i,)) for i in sessions]
            + [("DELETE FROM dumps WHERE id=?", (i,)) for i in dumps]
            + [("DELETE FROM reports WHERE id=?", (i,)) for i in reports]
            + [("DELETE FROM audit_events WHERE ts < ?", (older_than,))])
        for i in profiles:
            self.store.delete_profile(i)
        for i in dumps:
            self.store.delete_dump(i)
        for i in reports:
            self.store.delete_report(i)
        return {"profiles": len(profiles), "sessions": len(sessions), "dumps": len(dumps),
                "reports": len(reports), "audit_events": audit}

    def audit(self, actor: str, action: str, target: str | None = None, detail: str | None = None) -> None:
        self.db.execute("INSERT INTO audit_events (ts, actor, action, target, detail) VALUES (?,?,?,?,?)",
                        (now_iso(), actor, action, target, (detail or "")[:500]))

    def list_audit(self, limit: int = 100) -> list[dict]:
        return self.db.query("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?", (min(limit, 500),))
