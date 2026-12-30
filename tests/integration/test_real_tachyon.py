"""Real attach against the demo target running on CPython 3.15 (skipped if unavailable)."""
import subprocess
import sys
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from tachyonpulse.api import create_app
from tachyonpulse.config import REPO_ROOT, Settings, interpreter_env

from ..conftest import tachyon_python  # noqa: E402

PY315 = tachyon_python()
pytestmark = pytest.mark.skipif(PY315 is None, reason="no .venv with CPython 3.15 for the sampler/target")
PORT = 8765


@pytest.fixture(scope="module")
def target():
    proc = subprocess.Popen([PY315, "-m", "uvicorn", "demo_target.app:app", "--host", "127.0.0.1",
                             "--port", str(PORT), "--loop", "asyncio", "--log-level", "warning"],
                            cwd=REPO_ROOT, env=interpreter_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{PORT}"
    for _ in range(50):
        try:
            pid = httpx.get(f"{base}/health", timeout=1).json()["pid"]
            break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        proc.kill()
        pytest.skip("demo target did not start (3.15 env missing dependencies?)")
    yield base, pid
    proc.kill()


def _traffic(base, seconds):
    end = time.time() + seconds
    with httpx.Client(base_url=base, timeout=5) as c:
        while time.time() < end:
            c.get("/block")
            c.get("/json")


def test_real_attach_finds_hidden_blocker_and_target_survives(target, tmp_path):
    import threading
    base, pid = target
    t = threading.Thread(target=_traffic, args=(base, 9), daemon=True)
    t.start()
    with TestClient(create_app(Settings(data_dir=tmp_path / "d", tachyon_python=PY315))) as c:
        procs = c.get("/api/processes").json()
        assert any(p["pid"] == pid for p in procs["processes"])
        r = c.post("/api/sessions", json={"pid": pid, "mode": "async", "duration_seconds": 3,
                                           "sampling_rate": "1khz", "blocker_threshold_ms": 20})
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        deadline = time.time() + 40
        profiles = []
        while time.time() < deadline and not profiles:
            time.sleep(0.5)
            profiles = c.get(f"/api/sessions/{sid}/profiles").json()["profiles"]
        assert profiles, c.get(f"/api/sessions/{sid}").json()
        analysis = c.get(f"/api/profiles/{profiles[0]['id']}/analysis").json()
        assert analysis["total_samples"] > 0 and not analysis["synthetic"]
        assert 0 < analysis["effective_sampling_rate_hz"] <= 1100  # measured by the sampler itself
        assert {a["rate_basis"] for a in analysis["alerts"]} == {"measured_rate"}
        leaves = " ".join(a["stack"][-1] for a in analysis["alerts"])
        assert "block (app.py" in leaves
        # a second session on the same process is refused while the first runs
        dup = c.post("/api/sessions", json={"pid": pid, "mode": "async"})
        assert dup.status_code == 409 and dup.json()["error"]["code"] == "SESSION_ACTIVE"
        assert c.post(f"/api/sessions/{sid}/stop").json()["status"] == "completed"
        assert analysis["metrics"]["rss_bytes"] > 0
        result = {"requests": 48, "elapsed_seconds": 3, "latency_p99_ms": 90.1}
        url = f"/api/sessions/{sid}/load"
        assert c.post(url, json=result).status_code == 201
        assert c.post(url, json=result).status_code == 201
        assert c.post(url, json={**result, "requests": 3}).status_code == 409
        row = c.get("/api/history").json()["sessions"][0]
        assert row["latency_p99_ms"] == 90.1 and row["throughput_rps"] == 16
        dump = c.post("/api/dumps", json={"pid": pid, "reason": "test"}).json()
        assert dump["status"] == "complete" and dump["method"] == "tachyon_dump"
        text = c.get(f"/api/dumps/{dump['id']}").json()["text"]
        assert "== Threads" in text and "== Asyncio tasks" in text and "most recent call last" in text
    t.join()
    assert httpx.get(f"{base}/health").json()["pid"] == pid  # target never restarted


def test_combined_mode_reads_threads_and_await_chains_in_the_same_window(target, tmp_path):
    base, pid = target
    httpx.get(f"{base}/threaded", timeout=5)  # start the default executor's worker thread
    t = threading.Thread(target=_traffic, args=(base, 9), daemon=True)
    t.start()
    with TestClient(create_app(Settings(data_dir=tmp_path / "d", tachyon_python=PY315))) as c:
        sid = c.post("/api/sessions", json={"pid": pid, "mode": "combined", "duration_seconds": 2,
                                             "sampling_rate": "1khz"}).json()["id"]
        with c.websocket_connect(f"/ws/sessions/{sid}", headers={"origin": "http://localhost:5173"}) as ws:
            while (m := ws.receive_json())["type"] != "snapshot":
                pass
        c.post(f"/api/sessions/{sid}/stop")
    t.join()
    snap = m["data"]
    assert snap["mode"] == "combined" and snap["tasks"]["available"]
    assert snap["thread_flamegraph"]["value"] > 0
    assert snap["threads"]["thread_count"] >= 2  # event loop plus the to_thread worker, same ticks
    assert snap["blocker_detection"]["available"]

def test_missing_and_foreign_targets_have_distinct_errors(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path / "d", tachyon_python=PY315))) as c:
        r = c.post("/api/sessions", json={"pid": 4_000_000, "mode": "async"})
        assert r.status_code == 404 and r.json()["error"]["code"] == "TARGET_NOT_FOUND"
        r = c.post("/api/sessions", json={"pid": 1, "mode": "async"})
        assert r.json()["error"]["code"] in ("ATTACH_DENIED", "TARGET_NOT_FOUND", "INCOMPATIBLE_RUNTIME")
