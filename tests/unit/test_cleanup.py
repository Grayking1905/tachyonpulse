"""Deleting stored data and age-based cleanup in the repository."""
import pytest

from tachyonpulse.models.alert import Alert
from tachyonpulse.models.profile import ProfileSnapshot, StackRecord
from tachyonpulse.models.session import SessionInfo
from tachyonpulse.storage.database import Database
from tachyonpulse.storage.profile_store import ProfileStore, new_id
from tachyonpulse.storage.repositories import Repository

OLD, CUTOFF, NEW = "2020-01-01T00:00:00+00:00", "2025-01-01T00:00:00+00:00", "2026-12-01T00:00:00+00:00"


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    yield Repository(db, ProfileStore(tmp_path, 1_000_000))
    db.close()


def _session(repo, created=OLD, status="completed"):
    info = SessionInfo(id=new_id("sess"), provider="demo", synthetic=True, pid=None, mode="async",
                       duration_seconds=1, sampling_rate_hz=1000, blocker_threshold_ms=20,
                       max_session_seconds=60, status=status, created_at=created)
    repo.create_session(info, None)
    return info.id


def _profile(repo, sid, captured=OLD, sequence=1, pinned=False):
    snap = ProfileSnapshot(profile_id=new_id("prof"), session_id=sid, sequence=sequence, provider="demo",
                           synthetic=True, mode="async", duration_seconds=1, requested_sampling_rate_hz=1000,
                           total_samples=1, captured_at=captured, stacks=[StackRecord(frames=["a"], samples=1)])
    repo.add_profile(snap)
    if pinned:
        repo.pin_profile(snap.profile_id, "keep")
    return snap.profile_id


def _dump(repo, captured):
    dump = repo.add_dump(session_id=None, pid=1, creation_time=1.0, reason="r", mode="m", method="short",
                         status="complete", text="body")
    repo.db.execute("UPDATE dumps SET captured_at=? WHERE id=?", (captured, dump["id"]))
    return dump["id"]


def _report(repo, created, session_id=None, profile_id=None):
    rid = new_id("rept")
    path = repo.store.save_report(rid, b"<html></html>", ".html")
    repo.add_report(rid, session_id, profile_id, "html", path)
    repo.db.execute("UPDATE reports SET created_at=? WHERE id=?", (created, rid))
    return rid


def _count(repo, table):
    return repo.db.one(f"SELECT count(*) AS n FROM {table}")["n"]


def test_delete_session_removes_windows_alerts_and_files_but_keeps_dumps_and_reports(repo):
    sid = _session(repo)
    pid = _profile(repo, sid)
    repo.add_alerts(sid, pid, [Alert(stack=["a"], observed_samples=30, threshold_ms=20, evidence="e")])
    dump = repo.add_dump(session_id=sid, pid=1, creation_time=1.0, reason="r", mode="m", method="short",
                         status="complete", text="body")
    rid = _report(repo, NEW, sid, pid)

    assert repo.delete_session(sid) is True
    assert repo.get_session(sid) is None and repo.store.load_profile(pid) is None
    assert _count(repo, "profiles") == 0 and _count(repo, "alerts") == 0
    assert repo.get_dump(dump["id"])["session_id"] is None  # evidence outlives the session
    assert repo.db.one("SELECT * FROM reports WHERE id=?", (rid,))["profile_id"] is None
    assert repo.delete_session(sid) is False


def test_delete_profile_report_and_dump(repo):
    sid = _session(repo)
    pid = _profile(repo, sid)
    rid = _report(repo, NEW)
    did = _dump(repo, NEW)
    repo.db.execute("INSERT INTO endpoint_snapshots VALUES (?,?,?,?,?,?,?,?)",
                    (rid, "app", "GET /", 1, 1.0, 0, "Normal", None))

    assert repo.delete_profile(pid) and repo.store.load_profile(pid) is None
    assert repo.get_session(sid) is not None
    assert repo.delete_report(rid) and not repo.store.report_path(rid, ".html").exists()
    assert _count(repo, "endpoint_snapshots") == 0
    assert repo.delete_dump(did) and repo.store.load_dump(did) is None
    assert not any((repo.delete_profile(pid), repo.delete_report(rid), repo.delete_dump(did)))


def test_cleanup_removes_only_old_unsaved_data(repo):
    old = _session(repo)
    old_window = _profile(repo, old)
    kept_by_save = _session(repo)
    saved = _profile(repo, kept_by_save, pinned=True)
    pruned_window = _profile(repo, kept_by_save, sequence=2)
    long_running = _session(repo)
    recent_window = _profile(repo, long_running, captured=NEW)
    running = _session(repo, status="running")
    running_window = _profile(repo, running)
    new = _session(repo, created=NEW)
    old_dump, new_dump = _dump(repo, OLD), _dump(repo, NEW)
    old_report, new_report = _report(repo, OLD), _report(repo, NEW)
    repo.audit("local", "old")
    repo.db.execute("UPDATE audit_events SET ts=?", (OLD,))
    repo.audit("local", "new")

    counts = repo.cleanup(CUTOFF)

    assert counts == {"profiles": 2, "sessions": 1, "dumps": 1, "reports": 1, "audit_events": 1}
    assert repo.get_session(old) is None and repo.store.load_profile(old_window) is None
    assert repo.get_profile(saved) is not None and repo.get_profile(pruned_window) is None
    assert repo.get_session(kept_by_save) is not None
    assert repo.get_session(long_running) is not None and repo.get_profile(recent_window) is not None
    assert repo.get_session(running) is not None and repo.get_profile(running_window) is not None
    assert repo.get_session(new) is not None
    assert repo.get_dump(old_dump) is None and repo.store.load_dump(old_dump) is None
    assert repo.get_dump(new_dump) is not None
    assert not repo.store.report_path(old_report, ".html").exists()
    assert repo.store.report_path(new_report, ".html").exists()
    assert [e["action"] for e in repo.list_audit()] == ["new"]
    assert repo.cleanup(CUTOFF) == dict.fromkeys(counts, 0)


def test_cleanup_keeps_health_targets(repo):
    repo.add_health_target(pid=1, creation_time=1.0, url="http://127.0.0.1/h", interval_seconds=1,
                           timeout_ms=100, failure_threshold=1, cooldown_seconds=5)
    repo.cleanup("9999-01-01T00:00:00+00:00")
    assert len(repo.list_health_targets()) == 1
