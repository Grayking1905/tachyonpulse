"""Small paired throughput audit. Uses a disposable profile store and its own target."""
import argparse
import json
import os
import platform
import random
import statistics
import tempfile
import time
from pathlib import Path

import httpx
import psutil
from fastapi.testclient import TestClient
from tachyonpulse.api import create_app
from tachyonpulse.config import Settings, REPO_ROOT, interpreter_env
from load_test import run
import asyncio


def audit(count, seconds, rate, mode, work, paths):
    base = "http://127.0.0.1:8767"
    for _ in range(100):
        try:
            pid = httpx.get(base + "/health", timeout=1, trust_env=False).raise_for_status().json()["pid"]
            break
        except httpx.TransportError:
            time.sleep(.2)
    else:
        raise RuntimeError("Target unavailable")
    assert pid in [work.pid, *(p.pid for p in work.children(recursive=True))]
    rows = []
    with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(Settings(data_dir=Path(tmp)))) as c:
        runtime = c.get("/api/health").json()["sampler"]
        assert runtime["ready"]
        asyncio.run(run(base, 2, 4, paths))
        for i in range(count):
            pair = {}
            for profiled in ([False, True] if i % 2 == 0 else [True, False]):
                if profiled:
                    sid = c.post("/api/sessions", json=dict(pid=pid, mode=mode, duration_seconds=2,
                                                            sampling_rate=rate)).raise_for_status().json()["id"]
                data = asyncio.run(run(base, seconds, 4, paths))
                if data["errors"]:
                    raise RuntimeError("Workload errors")
                if profiled:
                    c.post(f"/api/sessions/{sid}/stop").raise_for_status()
                    captures = c.get(f"/api/sessions/{sid}/profiles").json()["profiles"]
                    data["samples"] = sum(r["total_samples"] for r in captures)
                    assert data["samples"] > 0, "No samples"
                pair["profiled" if profiled else "baseline"] = data
            pair["overhead_pct"] = 100 * (1 - pair["profiled"]["throughput_rps"]/pair["baseline"]["throughput_rps"])
            rows.append(pair)
            print(i + 1, round(pair["overhead_pct"], 2), flush=True)
    rng = random.Random(42)
    values = [row["overhead_pct"] for row in rows]
    medians = sorted(statistics.median(rng.choices(values, k=count)) for _ in range(10000))
    return dict(os=platform.platform(), cores=os.cpu_count(), runtime=runtime["version"], rate_hz=rate,
                mode=mode, concurrency=4, seconds=seconds, routes=paths, trials=rows,
                median_overhead_pct=statistics.median(values), bootstrap95_pct=[medians[249], medians[9749]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument("--seconds", type=int, default=6)
    parser.add_argument("--rate", type=int, default=1000)
    parser.add_argument("--mode", choices=["threads","async"], default="async")
    parser.add_argument("--paths", nargs="+", default=["/fast", "/threaded", "/block", "/fast"])
    parser.add_argument("--out", type=Path, help="Result file (default: benchmarks/results/<mode>-<rate>.json)")
    args = parser.parse_args()
    work = psutil.Popen([Settings.from_env().tachyon_python, "-m", "uvicorn", "demo_target.app:app",
                         "--host", "127.0.0.1", "--port", "8767", "--loop", "asyncio",
                         "--log-level", "warning"], cwd=REPO_ROOT, env=interpreter_env())
    try:
        result = audit(args.pairs, args.seconds, args.rate, args.mode, work, args.paths)
        path = args.out or REPO_ROOT / "benchmarks" / "results" / f"{args.mode}-{args.rate}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2))
        print(result["median_overhead_pct"], result["bootstrap95_pct"])
    finally:
        for child in work.children(recursive=True):
            child.terminate()
        if work.is_running():
            work.terminate()
        work.wait(timeout=10)
