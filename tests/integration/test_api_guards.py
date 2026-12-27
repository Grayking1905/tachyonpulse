"""API guard rails: traffic access, watchdog targets, missing resources and limits."""
import time

import pytest
from fastapi.testclient import TestClient

from tachyonpulse import api
from tachyonpulse.api import create_app
from tachyonpulse.config import Settings
from tachyonpulse.core.process_manager import TargetInfo
from tachyonpulse.core.runtime_validator import SamplerRuntime

MISSING = "000000000000"


@pytest.mark.parametrize("host, base, origin", [
    ("10.0.0.9", "http://127.0.0.1", None),
    ("127.0.0.1", "http://dashboard.example", None),
    ("127.0.0.1", "http://127.0.0.1", "http://evil.example"),
])
def test_traffic_endpoints_are_local_only(tmp_path, host, base, origin):
    with TestClient(create_app(Settings(data_dir=tmp_path)), base_url=base, client=(host, 1)) as c:
        r = c.get("/api/traffic", headers={"Origin": origin} if origin else {})
        assert r.status_code == 403 and r.json()["error"]["code"] == "TRAFFIC_LOCAL_ONLY"


def test_local_dashboard_may_list_traffic(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path)), base_url="http://127.0.0.1",
                    client=("127.0.0.1", 1)) as c:
        assert c.get("/api/traffic").json() == {"recordings": []}
        assert c.get("/api/traffic/traffic_000000000000").status_code == 404


def test_health_target_lifecycle(client, monkeypatch):
    async def require(_):
        return SamplerRuntime("py", "3.15.0", True, False)

    async def resolve(pid, *_):
        return TargetInfo(pid=pid, create_time=5.0, name="python", exe=None, cmdline="", username="me")

    monkeypatch.setattr(api, "require_sampler", require)
    monkeypatch.setattr(api, "resolve_target", resolve)
    body = {"pid": 123, "url": "http://127.0.0.1:1/health", "interval_seconds": 300}
    created = client.post("/api/health-targets", json=body)
    assert created.status_code == 201, created.text
    hid = created.json()["id"]
    assert [t["id"] for t in client.get("/api/health-targets").json()["health_targets"]] == [hid]
    assert client.delete(f"/api/health-targets/{hid}").status_code == 204
    assert client.delete(f"/api/health-targets/{hid}").status_code == 404
    assert client.get("/api/audit").json()["events"][0]["action"] == "health_target_add"


@pytest.mark.parametrize("change", [{"url": "http://example.com/"}, {"interval_seconds": 0.1}, {"timeout_ms": 1},
                                    {"failure_threshold": 0}, {"cooldown_seconds": 1}, {"pid": 0}])
def test_health_target_limits(client, change):
    body = {"pid": 1, "url": "http://127.0.0.1:1/h"} | change
    assert client.post("/api/health-targets", json=body).status_code == 422


@pytest.mark.parametrize("path", [
    f"/api/sessions/sess_{MISSING}/profiles", f"/api/sessions/sess_{MISSING}/alerts",
    f"/api/sessions/sess_{MISSING}/metrics", f"/api/profiles/prof_{MISSING}",
    f"/api/profiles/prof_{MISSING}/analysis", f"/api/dumps/dump_{MISSING}", "/api/dumps/not-an-id",
    f"/api/reports/rept_{MISSING}", "/api/reports/not-an-id",
])
def test_missing_resources_are_404(client, path):
    r = client.get(path)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("path", ["/api/sessions?limit=0", "/api/sessions?limit=201", "/api/sessions?offset=-1",
                                  "/api/alerts?limit=1001", "/api/reports?kind=other"])
def test_list_limits(client, path):
    assert client.get(path).status_code == 422


@pytest.mark.parametrize("body", [
    {"duration_seconds": 0}, {"duration_seconds": 61}, {"blocker_threshold_ms": 0},
    {"max_session_seconds": 3601}, {"label": "x" * 81}, {"mode": "everything"}, {"provider": "pyspy"},
])
def test_session_input_limits(client, body):
    assert client.post("/api/sessions", json={"provider": "demo"} | body).status_code == 422


def test_demo_session_cannot_be_dumped_and_is_audited(client):
    sid = client.post("/api/sessions", json={"provider": "demo", "duration_seconds": 1,
                                             "scenario": "regressed"}).json()["id"]
    assert client.post(f"/api/sessions/{sid}/dump").json()["error"]["code"] == "SYNTHETIC_SESSION"
    assert client.get(f"/api/sessions/{sid}/metrics").json()["available"] is False
    deadline = time.monotonic() + 15
    while not client.get(f"/api/sessions/{sid}/alerts").json()["alerts"]:
        assert time.monotonic() < deadline, "no alerts stored"
        time.sleep(0.2)
    assert client.get("/api/alerts").json()["alerts"][0]["stack"]
    client.post(f"/api/sessions/{sid}/stop")
    actions = [e["action"] for e in client.get("/api/audit").json()["events"]]
    assert {"session_start", "session_stop"} <= set(actions)


def test_cors_allows_only_the_dashboard(client):
    def preflight(origin):
        return client.options("/api/sessions", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})

    assert preflight("http://localhost:5173").headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in preflight("http://evil.example").headers
