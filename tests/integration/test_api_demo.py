"""API flow using the synthetic demo provider (no target process needed)."""
import time


def _wait_for(predicate, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError("timed out")


def _start(client, **kw):
    body = {"provider": "demo", "mode": "async", "duration_seconds": 1, "sampling_rate": "1khz"} | kw
    r = client.post("/api/sessions", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_health_and_settings(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/settings").json()["rate_limits_hz"] == [100, 5000]


def test_history_and_load_guards(client):
    assert client.get("/api/history").json() == {"sessions": []}
    assert client.get("/api/history?limit=0").status_code == 422
    s = _start(client)
    url = f"/api/sessions/{s['id']}/load"
    result = {"requests": 42, "elapsed_seconds": 2, "latency_p99_ms": 70}
    assert client.post(url, json={**result, "requests": -1}).status_code == 422
    assert client.post(url, json=result).status_code == 409
    row = _wait_for(lambda: client.get("/api/history").json()["sessions"])[0]
    assert row["id"] == s["id"] and row["throughput_rps"] is None
    assert row["synthetic"] and row["total_samples"] > 0
    client.post(f"/api/sessions/{s['id']}/stop")
    assert client.post(url, json=result).status_code == 409
    assert client.post("/api/sessions/missing/load", json=result).status_code == 404


def test_demo_session_streams_snapshots_over_websocket(client):
    s = _start(client)
    assert s["synthetic"] is True and s["pid"] is None
    with client.websocket_connect(f"/ws/sessions/{s['id']}", headers={"origin": "http://localhost:5173"}) as ws:
        seen = {}
        while "snapshot" not in seen:
            m = ws.receive_json()
            seen[m["type"]] = m
        snap = seen["snapshot"]
    assert snap["v"] == 1 and snap["sequence"] >= 1 and snap["ts"]
    d = snap["data"]
    assert d["synthetic"] and d["total_samples"] > 0 and d["flamegraph"]["value"] == d["total_samples"]
    assert d["mode"] == "async" and d["tasks"]["available"]
    client.post(f"/api/sessions/{s['id']}/stop")


def test_stop_is_idempotent_and_session_completes(client):
    s = _start(client)
    _wait_for(lambda: client.get(f"/api/sessions/{s['id']}/profiles").json()["profiles"])
    first = client.post(f"/api/sessions/{s['id']}/stop").json()
    second = client.post(f"/api/sessions/{s['id']}/stop").json()
    assert first["status"] == second["status"] == "completed"
    assert second["ended_at"]


def test_profile_save_analysis_diff_and_reports(client):
    base = _start(client, scenario="baseline")
    cur = _start(client, scenario="regressed")
    ids = {}
    for name, s in (("base", base), ("cur", cur)):
        ids[name] = _wait_for(lambda s=s: client.get(f"/api/sessions/{s['id']}/profiles").json()["profiles"])[0]["id"]
        client.post(f"/api/sessions/{s['id']}/stop")
    assert client.post(f"/api/profiles/{ids['base']}/save", json={"name": "before"}).json()["pinned"]
    assert [p["name"] for p in client.get("/api/profiles/saved").json()["profiles"]] == ["before"]

    analysis = client.get(f"/api/profiles/{ids['cur']}/analysis").json()
    assert analysis["alerts"], "regressed scenario contains a blocker"

    diff = client.post("/api/diff", json={"baseline_profile_id": ids["base"], "current_profile_id": ids["cur"]})
    assert diff.status_code == 200
    top = diff.json()["functions"][0]
    assert top["delta_pp"] != 0 and diff.json()["unit"] == "percentage_points"

    html = client.post("/api/reports", json={"profile_id": ids["cur"], "format": "html"}).json()
    body = client.get(html["download_url"])
    assert body.status_code == 200 and "SYNTHETIC DATA" in body.text
    assert "<script" not in body.text and "http://" not in body.text.replace("http://www.w3.org", "")
    js = client.post("/api/reports", json={"profile_id": ids["cur"], "format": "json"}).json()
    assert client.get(js["download_url"]).json()["schema_version"] == 1


def test_diff_rejects_incompatible_modes(client):
    a, b = _start(client, mode="async"), _start(client, mode="threads")
    pa = _wait_for(lambda: client.get(f"/api/sessions/{a['id']}/profiles").json()["profiles"])[0]["id"]
    pb = _wait_for(lambda: client.get(f"/api/sessions/{b['id']}/profiles").json()["profiles"])[0]["id"]
    r = client.post("/api/diff", json={"baseline_profile_id": pa, "current_profile_id": pb})
    assert r.status_code == 409 and r.json()["error"]["code"] == "INCOMPATIBLE_PROFILES"
    for s in (a, b):
        client.post(f"/api/sessions/{s['id']}/stop")


def test_validation_and_error_shapes(client):
    assert client.post("/api/sessions", json={"provider": "demo", "pid": 123}).status_code == 422
    assert client.post("/api/sessions", json={"provider": "tachyon"}).json()["error"]["code"] == "INVALID_REQUEST"
    assert client.post("/api/sessions", json={"provider": "demo", "sampling_rate": "fast"}).status_code == 422
    assert client.get("/api/sessions/sess_000000000000").json()["error"]["code"] == "NOT_FOUND"
    assert client.get("/api/profiles/../../etc/passwd").status_code == 404
    assert client.get("/api/profiles/not-an-id").status_code == 404


def test_unknown_session_websocket_closes(client):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/sessions/sess_000000000000") as ws:
            ws.receive_json()


def test_foreign_origin_websocket_rejected(client):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/events", headers={"origin": "http://evil.example"}) as ws:
            ws.receive_json()


def test_token_required_when_configured(tmp_path):
    from fastapi.testclient import TestClient
    from tachyonpulse.api import create_app
    from tachyonpulse.config import Settings
    with TestClient(create_app(Settings(data_dir=tmp_path / "d", token="s3cret"))) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/sessions").status_code == 401
        assert c.get("/api/sessions", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert c.get("/api/sessions", headers={"Authorization": "Bearer s3cret"}).status_code == 200


def test_stale_sessions_failed_on_restart(tmp_path):
    from fastapi.testclient import TestClient
    from tachyonpulse.api import create_app
    from tachyonpulse.config import Settings
    settings = Settings(data_dir=tmp_path / "d")
    with TestClient(create_app(settings)) as c:
        sid = c.post("/api/sessions", json={"provider": "demo", "duration_seconds": 5}).json()["id"]
        c.app.state.tp.repo.update_session(sid, status="running")  # simulate crash mid-run
        c.app.state.tp.db.close()
    with TestClient(create_app(settings)) as c2:
        s = c2.get(f"/api/sessions/{sid}").json()
        assert s["status"] == "failed" and s["failure_code"] == "SERVER_RESTART"
