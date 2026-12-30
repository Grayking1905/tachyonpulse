"""Exercise real local captures through the same Vite proxy the browser uses."""
import asyncio
import json
import math
import os
import time

import httpx
import psutil
from websockets.asyncio.client import connect

from tachyonpulse.config import REPO_ROOT, Settings, interpreter_env

# The dashboard (or `vite preview`) that proxies /api and /ws to the API. Override with TACHYONPULSE_UI.
UI = os.environ.get("TACHYONPULSE_UI", "http://127.0.0.1:5173").rstrip("/")
TARGET = "http://127.0.0.1:8766"
OUTPUT = REPO_ROOT / "data" / "example"


async def exercise(proc):
    token = Settings.from_env().token
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with (httpx.AsyncClient(base_url=UI, headers=headers, timeout=35, trust_env=False) as api,
                httpx.AsyncClient(base_url=TARGET, timeout=15, trust_env=False) as target):
        async def call(method, path, **body):
            response = await api.request(method, "/api/" + path, json=body if body else None)
            if not response.is_success:
                raise RuntimeError(f"{path} {response.status_code} {response.text[:400]}")
            return response.json() if response.content else None

        for _ in range(80):
            try:
                pid = (await target.get("/health")).raise_for_status().json()["pid"]
                break
            except httpx.TransportError:
                await asyncio.sleep(.25)
        else:
            raise RuntimeError("Target failed to start")
        assert pid in [proc.pid, *(p.pid for p in proc.children(recursive=True))], "Unexpected target"
        assert (await call("GET", "health"))["sampler"]["ready"]
        print("Target PID", pid, flush=True)
        summary = {"pid": pid, "captures": []}

        async def capture(name, mode, routes, windows=1):
            sid = (await call("POST", "sessions", pid=pid, mode=mode, duration_seconds=2,
                              max_session_seconds=45, label=name))["id"]
            timings = []
            done = asyncio.Event()

            async def worker():
                while not done.is_set():
                    for route in routes:
                        start = time.perf_counter()
                        (await target.get(route)).raise_for_status()
                        timings.append((time.perf_counter() - start) * 1000)
                        if done.is_set():
                            break

            start = time.perf_counter()
            tasks = [asyncio.create_task(worker()) for _ in range(4)]
            try:
                async with (asyncio.timeout(40),
                            connect(UI.replace("http", "ws", 1) + f"/ws/sessions/{sid}", origin=UI,
                                    proxy=None, max_size=20_000_000) as ws):
                    if token:
                        await ws.send(json.dumps({"type": "auth", "token": token}))
                    while True:
                        msg = json.loads(await ws.recv())
                        if msg["type"] in {"error", "session_stopped"}:
                            raise RuntimeError(msg["data"])
                        if msg["type"] == "snapshot" and msg["data"]["sequence"] >= windows:
                            snap = msg["data"]
                            break
            finally:
                done.set()
                await call("POST", f"sessions/{sid}/stop")
                await asyncio.gather(*tasks)
            elapsed = time.perf_counter() - start
            assert snap["total_samples"] > 0 and not snap["synthetic"]
            ident = snap["profile_id"]
            restored = await call("GET", f"profiles/{ident}/analysis")
            assert restored["metrics"] == snap["metrics"] and restored["flamegraph"] == snap["flamegraph"]
            await call("POST", f"profiles/{ident}/save", name=name)
            p99 = round(sorted(timings)[math.ceil(.99 * len(timings)) - 1], 2)
            await call("POST", f"sessions/{sid}/load", requests=len(timings),
                       elapsed_seconds=elapsed, latency_p99_ms=p99)
            record = dict(label=name, mode=mode, profile_id=ident, samples=snap["total_samples"],
                          p99_ms=p99, requests=len(timings), rps=round(len(timings)/elapsed, 1),
                          refresh_gap=snap["refresh_gap_seconds"],
                          alerts=[a["stack"][-1] for a in snap["alerts"]])
            print(record, flush=True)
            summary["captures"].append(record)
            return snap

        threads = await capture("Worker threads", "threads", ["/threaded", "/fast"])
        assert threads["threads"]["available"]
        tasks = await capture("Suspended tasks", "async_all", ["/fix", "/fast"])
        assert tasks["tasks"]["available"]
        healthy = await capture("Non-blocking service", "async", ["/fix", "/json", "/fast"], 2)
        slow = await capture("Blocking service", "async", ["/block", "/json", "/fast"], 2)
        assert any("block (app.py" in a["stack"][-1] for a in slow["alerts"])
        assert not any("block (app.py" in a["stack"][-1] for a in healthy["alerts"])
        diff = await call("POST", "diff", baseline_profile_id=healthy["profile_id"],
                          current_profile_id=slow["profile_id"])
        summary["change"] = next(f for f in diff["functions"] if f["name"] == "block")
        assert summary["change"]["delta_pp"] > 0
        for fmt in ["html", "json"]:
            report = await call("POST", "reports", profile_id=slow["profile_id"], format=fmt)
            data = (await api.get(report["download_url"])).raise_for_status().content
            assert b"block" in data
            (OUTPUT / f"blocking.{fmt}").write_bytes(data)
        summary["manual"] = (await call("POST", "dumps", pid=pid))["status"]
        watch = await call("POST", "health-targets", pid=pid, url=TARGET + "/health",
                           interval_seconds=.5, timeout_ms=250, failure_threshold=2)
        try:
            (await target.get("/hang")).raise_for_status()
            for _ in range(60):
                items = (await call("GET", "health-targets"))["health_targets"]
                dump_id = next(t["state"]["last_dump_id"] for t in items if t["id"] == watch["id"])
                if dump_id:
                    summary["watchdog"] = (await call("GET", f"dumps/{dump_id}"))["status"]
                    break
                await asyncio.sleep(.5)
        finally:
            await call("DELETE", "health-targets/" + watch["id"])
        assert all(summary[k] in ("complete", "partial") for k in ("watchdog", "manual"))
        assert (await target.get("/health")).json()["pid"] == pid
        assert (await call("GET", "history"))["sessions"][0]["latency_p99_ms"] == summary["captures"][-1]["p99_ms"]
        (OUTPUT / "results.json").write_text(json.dumps(summary, indent=2))
        print("Verified reports, differential, manual and watchdog dumps, target survived.", flush=True)


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    process = psutil.Popen([Settings.from_env().tachyon_python, "-m", "uvicorn", "demo_target.app:app",
                            "--port", "8766", "--host", "127.0.0.1", "--loop", "asyncio",
                            "--log-level", "warning"], cwd=REPO_ROOT, env=interpreter_env())
    try:
        asyncio.run(exercise(process))
    finally:
        for child in process.children(recursive=True):
            child.terminate()
        if process.is_running():
            process.terminate()
        process.wait(timeout=10)
