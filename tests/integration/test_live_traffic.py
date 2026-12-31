"""Attach to a worker launched with stock Uvicorn and drive real HTTP clients."""
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import psutil
import pytest
from fastapi.testclient import TestClient

from tachyonpulse.api import create_app
from tachyonpulse.config import Settings

from ..conftest import attach_allowed

APP = """
import os
import asyncio
import time
from fastapi import FastAPI
import uvicorn

app = FastAPI(title="Live inventory")

@app.get("/health")
async def health():
    return {"pid": os.getpid()}

def slow_inventory_lookup():
    time.sleep(.12)

@app.get("/items/{item}")
async def items(item: str):
    slow_inventory_lookup()
    return {"item": item}

@app.post("/orders/{order}")
async def orders(order: str):
    await asyncio.sleep(.07)
    return {"order": order, "status": "accepted"}

uvicorn.run(app, host="127.0.0.1", port=int(os.environ["TP_TRAFFIC_TEST_PORT"]),
            http="h11", log_level="warning")
"""


def wait_for(check, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = check()
        except httpx.TransportError:
            result = None
        if result:
            return result
        time.sleep(.15)
    raise AssertionError("Condition did not become ready")


@pytest.mark.skipif(not hasattr(sys, "remote_exec"), reason="CPython runtime debugger required")
@pytest.mark.skipif(not attach_allowed(), reason="this OS does not let a process attach to a sibling (ptrace)")
def test_attach_request_correlation_and_detach(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    worker = psutil.Popen(
        [sys.executable, "-c", APP], env={**os.environ, "TP_TRAFFIC_TEST_PORT": str(port)},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        with (httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as http,
              TestClient(create_app(Settings(data_dir=tmp_path)), base_url="http://127.0.0.1",
                         client=("127.0.0.1", 1)) as api):
            pid = wait_for(lambda: http.get("/health").raise_for_status().json())["pid"]
            assert pid in [worker.pid, *(p.pid for p in worker.children(recursive=True))]
            creation = psutil.Process(pid).create_time()
            endpoint = f"/api/processes/{pid}/traffic"
            result = api.post(endpoint, json={"creation_time": creation - 1})
            assert result.status_code == 409
            result = api.post(endpoint, json={"creation_time": creation, "duration_seconds":30})
            assert result.status_code == 202, result.text
            ident = result.json()["id"]

            def read_status():
                return api.get(f"/api/traffic/{ident}").raise_for_status().json()

            def attached():
                http.get("/health").raise_for_status()
                status = read_status()
                assert status["state"] != "failed", status
                return status["state"] == "running"

            wait_for(attached)
            before = api.post(endpoint, json={"creation_time": creation})
            assert before.status_code == 409, before.text
            with ThreadPoolExecutor(max_workers=2) as pool:
                for index in range(4):
                    order = pool.submit(http.post, "/orders/private", json={"secret": "body-secret"})
                    item = pool.submit(http.get, f"/items/{index}?token=query-secret")
                    assert order.result().status_code == 200
                    assert item.result().status_code == 200

            def window():
                status = read_status()
                assert status["state"] != "failed", status
                return next((r for r in status["reports"] if any(
                    e["endpoint"] == "GET /items/{item}" for e in r["endpoints"])), None)

            report = wait_for(window)
            api.post(f"/api/traffic/{ident}/stop").raise_for_status()
            done = wait_for(lambda: (s if (s := read_status())["state"] in {"failed","completed"} else None))
            assert done["state"] == "completed", done
            assert http.get("/health").json()["pid"] == pid
            assert psutil.Process(pid).create_time() == creation
            saved = api.get("/api/reports/" + report["id"]).raise_for_status()
            assert saved.json()["source"] == "pid_traffic"
            rows = {e["endpoint"]: e for e in saved.json()["endpoints"]}
            assert "slow_inventory_lookup" in rows["GET /items/{item}"]["leaf"]
            assert rows["GET /items/{item}"]["p95"] >= 100
            assert not any("slow_inventory_lookup" in frame for row in rows["POST /orders/{order}"]["observations"]
                           for frame in row["stack"])
            assert all(value not in saved.text for value in ("body-secret", "query-secret", "/orders/private"))
            # A second capture on the same worker verifies the first detached.
            again = api.post(endpoint, json={"creation_time": creation, "duration_seconds":10})
            assert again.status_code == 202, again.text
            new_id = again.json()["id"]
            def second_attached():
                http.get("/health").raise_for_status()
                status = api.get(f"/api/traffic/{new_id}").json()
                assert status["state"] != "failed", status
                return status["state"] == "running"
            wait_for(second_attached)
            api.post(f"/api/traffic/{new_id}/stop").raise_for_status()
    finally:
        for process in worker.children(recursive=True):
            process.terminate()
        if worker.is_running():
            worker.terminate()
        worker.wait(timeout=10)
