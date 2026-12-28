"""Delete routes, the cleanup route and scheduled retention through the API."""
import time

import pytest
from fastapi.testclient import TestClient

from tachyonpulse.api import create_app
from tachyonpulse.config import Settings
from tachyonpulse.models.session import SessionInfo
from tachyonpulse.storage.profile_store import new_id

MISSING = "000000000000"


def _wait_for_profile(client, sid, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        profiles = client.get(f"/api/sessions/{sid}/profiles").json()["profiles"]
        if profiles:
            return profiles[0]["id"]
        time.sleep(0.2)
    raise AssertionError("no profile")


def test_delete_session_refuses_while_running_then_succeeds(client):
    sid = client.post("/api/sessions", json={"provider": "demo", "duration_seconds": 1}).json()["id"]
    r = client.delete(f"/api/sessions/{sid}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "SESSION_ACTIVE"
    pid = _wait_for_profile(client, sid)
    client.post(f"/api/sessions/{sid}/stop")
    assert client.delete(f"/api/sessions/{sid}").status_code == 204
    assert client.get(f"/api/sessions/{sid}").status_code == 404
    assert client.get(f"/api/profiles/{pid}").status_code == 404
    assert client.delete(f"/api/sessions/{sid}").status_code == 404
    assert client.get("/api/audit").json()["events"][0]["action"] == "session_delete"


def test_delete_profile_report_and_dump_routes(client):
    sid = client.post("/api/sessions", json={"provider": "demo", "duration_seconds": 1}).json()["id"]
    pid = _wait_for_profile(client, sid)
    client.post(f"/api/sessions/{sid}/stop")
    report = client.post("/api/reports", json={"profile_id": pid, "format": "html"}).json()
    assert client.delete(f"/api/reports/{report['id']}").status_code == 204
    assert client.get(report["download_url"]).status_code == 404
    assert client.delete(f"/api/profiles/{pid}").status_code == 204
    assert client.get(f"/api/profiles/{pid}/analysis").status_code == 404
    repo = client.app.state.tp.repo
    dump = repo.add_dump(session_id=None, pid=1, creation_time=1.0, reason="r", mode="m", method="short",
                         status="complete", text="x")
    assert client.delete(f"/api/dumps/{dump['id']}").status_code == 204


@pytest.mark.parametrize("path", [f"/api/sessions/sess_{MISSING}", f"/api/profiles/prof_{MISSING}",
                                  f"/api/reports/rept_{MISSING}", f"/api/dumps/dump_{MISSING}",
                                  "/api/sessions/not-an-id", "/api/reports/..%2Fescape"])
def test_delete_missing_is_404(client, path):
    assert client.delete(path).status_code == 404


def test_delete_needs_the_token(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, token="t"))) as c:
        assert c.delete(f"/api/sessions/sess_{MISSING}").status_code == 401
        assert c.post("/api/cleanup", json={"older_than_days": 1}).status_code == 401


def test_cleanup_route(client):
    assert client.post("/api/cleanup", json={}).json()["error"]["code"] == "INVALID_REQUEST"
    for days in (0, 3651):
        assert client.post("/api/cleanup", json={"older_than_days": days}).status_code == 422
    repo = client.app.state.tp.repo
    old = SessionInfo(id=new_id("sess"), provider="demo", synthetic=True, pid=None, mode="async",
                      duration_seconds=1, sampling_rate_hz=1000, blocker_threshold_ms=20, max_session_seconds=60,
                      status="completed", created_at="2020-01-01T00:00:00+00:00")
    repo.create_session(old, None)
    r = client.post("/api/cleanup", json={"older_than_days": 30})
    assert r.status_code == 200 and r.json()["deleted"]["sessions"] == 1
    assert client.get(f"/api/sessions/{old.id}").status_code == 404
    assert client.get("/api/audit").json()["events"][0]["action"] == "cleanup"


def test_retention_runs_at_startup(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as c:
        old = SessionInfo(id=new_id("sess"), provider="demo", synthetic=True, pid=None, mode="async",
                          duration_seconds=1, sampling_rate_hz=1000, blocker_threshold_ms=20,
                          max_session_seconds=60, status="completed", created_at="2020-01-01T00:00:00+00:00")
        c.app.state.tp.repo.create_session(old, None)
        assert c.get("/api/settings").json()["retention_days"] == 0
    with TestClient(create_app(Settings(data_dir=tmp_path, retention_days=7))) as c:
        assert c.get("/api/settings").json()["retention_days"] == 7
        end = time.monotonic() + 5
        while c.get(f"/api/sessions/{old.id}").status_code != 404:
            assert time.monotonic() < end, "retention did not run"
            time.sleep(0.05)
        assert c.post("/api/cleanup", json={}).json()["older_than_days"] == 7
