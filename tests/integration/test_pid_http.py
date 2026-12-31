"""Probe an ordinary, uninstrumented FastAPI server running in a child process."""
import socket
import subprocess
import sys
import time

import httpx
import psutil
import pytest


def _ipv6_loopback() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as sock:
            sock.bind(("::1", 0))
        return True
    except OSError:
        return False


@pytest.mark.parametrize("host", ["127.0.0.1", pytest.param("::1", marks=pytest.mark.skipif(
    not _ipv6_loopback(), reason="no IPv6 loopback on this machine"))])
def test_catalog_and_snapshots_by_pid(client, host):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family) as sock:
        sock.bind((host, 0))
        port = sock.getsockname()[1]
    url = f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
    code = """
import os
from fastapi import FastAPI
import uvicorn
app = FastAPI(title="Uninstrumented orders")

@app.get("/health")
def health():
    return {"pid": os.getpid()}

@app.get("/items/{item_id}")
def item(item_id: str):
    return {"id": item_id}

@app.post("/items")
def create():
    return {}

uvicorn.run(app, host=os.environ["TP_TEST_HOST"], port=int(os.environ["TP_TEST_PORT"]), log_level="warning")
"""
    import os
    child = psutil.Popen([sys.executable, "-c", code], env={**os.environ, "TP_TEST_PORT": str(port), "TP_TEST_HOST": host},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(trust_env=False, timeout=1) as http:
            for _ in range(60):
                try:
                    pid = http.get(f"{url}/health").raise_for_status().json()["pid"]
                    break
                except httpx.TransportError:
                    time.sleep(.1)
            else:
                raise AssertionError("Target did not start")
        assert pid in [child.pid, *(p.pid for p in child.children(recursive=True))]
        creation = psutil.Process(pid).create_time()
        base = f"/api/processes/{pid}"
        payload = {"creation_time": creation}
        discovery = client.post(base + "/routes", json=payload)
        assert discovery.status_code == 200, discovery.text
        assert discovery.json()["host"] == host
        assert discovery.json()["routes"] == [
            {"method":"GET", "path":"/health", "eligible":True},
            {"method":"POST", "path":"/items", "eligible":False},
            {"method":"GET", "path":"/items/{item_id}", "eligible":False},
        ]
        assert client.post(base + "/routes", json={"creation_time":creation-1}).status_code == 409
        assert client.post(base + "/probe", json={**payload, "port":port, "paths":["/items"]}).status_code == 422
        assert client.post(base + "/probe", json={**payload, "port":port, "paths":["//elsewhere/"]}).status_code == 422
        result = client.post(base + "/probe", json={**payload, "port":port, "paths":["/health"]})
        assert result.status_code == 201, result.text
        report = result.json()
        assert report["source"] == "pid_probe"
        assert report["endpoints"][0]["observations"][0]["status"] == 200
        assert report["endpoints"][0]["observations"][0]["ms"] > 0
        assert report["uncovered"] == ["GET /items/{item_id}", "POST /items"]
        assert client.get("/api/reports/" + report["id"]).json() == report
    finally:
        for process in child.children(recursive=True):
            process.terminate()
        if child.is_running():
            child.terminate()
        child.wait(timeout=10)
