"""SQLite metadata, artifact files and retention rules."""
import pytest

from tachyonpulse.models.alert import Alert
from tachyonpulse.models.profile import ProfileSnapshot, StackRecord
from tachyonpulse.models.session import SessionInfo
from tachyonpulse.storage.database import Database
from tachyonpulse.storage.profile_store import ProfileStore, new_id, valid_id
from tachyonpulse.storage.repositories import Repository, now_iso


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    yield Repository(db, ProfileStore(tmp_path, 1_000_000), max_dumps=2, max_profiles_per_session=2)
    db.close()


def _session(repo, status="running"):
    info = SessionInfo(id=new_id("sess"), provider="demo", synthetic=True, pid=None, mode="async",
                       duration_seconds=1, sampling_rate_hz=1000, blocker_threshold_ms=20,
                       max_session_seconds=60, status=status, created_at=now_iso())
    repo.create_session(info, None)
    return info


def _snapshot(session_id, sequence):
    return ProfileSnapshot(profile_id=new_id("prof"), session_id=session_id, sequence=sequence, provider="demo",
                           synthetic=True, mode="async", duration_seconds=1, requested_sampling_rate_hz=1000,
                           total_samples=5, captured_at=now_iso(), stacks=[StackRecord(frames=["a"], samples=5)])


def test_generated_ids_are_valid_and_paths_are_not():
    assert valid_id(new_id("prof"))
    for bad in ("", "prof_123", "../prof_000000000000", "prof_000000000000.json", "PROF_000000000000",
                "prof_00000000000g"):
        assert not valid_id(bad), bad


@pytest.mark.parametrize("call", [
    lambda s: s.save_dump("../escape", "x"),
    lambda s: s.load_profile("..\\escape"),
    lambda s: s.report_path("a/b", ".html"),
])
def test_artifact_store_rejects_caller_supplied_paths(tmp_path, call):
    with pytest.raises(ValueError, match="invalid artifact id"):
        call(ProfileStore(tmp_path, 1000))


def test_artifact_size_cap_writes_nothing(tmp_path):
    store = ProfileStore(tmp_path, max_bytes=4)
    with pytest.raises(ValueError, match="size cap"):
        store.save_dump(new_id("dump"), "too long")
    assert list((tmp_path / "dumps").iterdir()) == []


def test_failed_write_leaves_no_temp_file(tmp_path, monkeypatch):
    store = ProfileStore(tmp_path, 1000)

    def boom(*_):
        raise OSError("disk full")

    monkeypatch.setattr("tachyonpulse.storage.profile_store.os.replace", boom)
    with pytest.raises(OSError):
        store.save_dump(new_id("dump"), "x")
    assert list((tmp_path / "dumps").iterdir()) == []


def test_missing_artifacts_read_as_none(tmp_path):
    store = ProfileStore(tmp_path, 1000)
    assert store.load_profile(new_id("prof")) is None
    assert store.load_dump(new_id("dump")) is None
    store.delete_profile(new_id("prof"))  # deleting a missing file is not an error


def test_profile_round_trip(repo):
    session = _session(repo)
    snap = _snapshot(session.id, 1)
    repo.add_profile(snap)
    assert repo.get_profile(snap.profile_id) == snap
    assert repo.latest_profile_id(session.id) == snap.profile_id
    assert repo.get_session(session.id).sequence == 1


def test_retention_prunes_oldest_but_keeps_pinned(repo):
    session = _session(repo)
    snaps = [_snapshot(session.id, i) for i in range(1, 5)]
    repo.add_profile(snaps[0])
    assert repo.pin_profile(snaps[0].profile_id, "baseline")
    for snap in snaps[1:]:
        repo.add_profile(snap)
    assert [p["sequence"] for p in repo.list_profiles(session.id)] == [4, 3, 1]
    assert repo.get_profile(snaps[1].profile_id) is None
    assert repo.store.load_profile(snaps[1].profile_id) is None  # artifact removed with the row
    assert [p["name"] for p in repo.list_saved_profiles()] == ["baseline"]


def test_pin_unknown_profile_returns_false(repo):
    assert repo.pin_profile(new_id("prof"), None) is False


def test_dump_retention_removes_row_and_file(repo):
    dumps = [repo.add_dump(session_id=None, pid=1, creation_time=1.0, reason=str(i), mode="m", method="short",
                           status="complete", text=f"body {i}") for i in range(3)]
    assert [d["reason"] for d in repo.list_dumps()] == ["2", "1"]
    assert repo.get_dump(dumps[0]["id"]) is None
    assert repo.store.load_dump(dumps[0]["id"]) is None
    assert repo.get_dump(dumps[2]["id"])["text"] == "body 2"


def test_session_updates_are_limited_to_known_columns(repo):
    session = _session(repo)
    with pytest.raises(ValueError, match="unknown session fields"):
        repo.update_session(session.id, pid=1)
    repo.update_session(session.id)  # no fields: no-op
    assert repo.get_session(session.id).status == "running"


def test_stale_sessions_are_failed_once(repo):
    for status in ("created", "validating", "running", "stopping", "completed"):
        _session(repo, status)
    assert repo.fail_stale_sessions() == 4
    assert repo.fail_stale_sessions() == 0
    statuses = sorted(s.status for s in repo.list_sessions())
    assert statuses == ["completed", "failed", "failed", "failed", "failed"]


def test_process_identity_includes_creation_time(repo):
    first = repo.upsert_process(10, 1.0, None, None)
    assert repo.upsert_process(10, 1.0, None, None) == first
    assert repo.upsert_process(10, 2.0, None, None) != first  # reused PID is a different process


def test_alerts_round_trip_and_transaction_rollback(repo):
    session = _session(repo)
    snap = _snapshot(session.id, 1)
    repo.add_profile(snap)
    alert = Alert(stack=["a", "b"], observed_samples=30, threshold_ms=20, evidence="seen")
    repo.add_alerts(session.id, snap.profile_id, [alert])
    assert repo.list_alerts(session.id)[0]["stack"] == ["a", "b"]

    insert = "INSERT INTO audit_events (ts, actor, action) VALUES (?,?,?)"
    with pytest.raises(Exception):
        repo.db.transaction([(insert, ("t", "a", "kept?")), ("INSERT INTO no_such_table VALUES (1)", ())])
    assert repo.list_audit() == []


def test_audit_detail_is_truncated(repo):
    repo.audit("local", "dump", "1", "x" * 2000)
    assert len(repo.list_audit()[0]["detail"]) == 500


def test_health_target_delete_reports_existence(repo):
    hid = repo.add_health_target(pid=1, creation_time=1.0, url="http://127.0.0.1/h", interval_seconds=1,
                                 timeout_ms=100, failure_threshold=1, cooldown_seconds=5)
    assert [t["id"] for t in repo.list_health_targets()] == [hid]
    assert repo.delete_health_target(hid) is True
    assert repo.delete_health_target(hid) is False
