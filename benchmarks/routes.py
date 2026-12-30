"""Unprofiled latency and throughput of each demo route, one route at a time.

Usage: python benchmarks/routes.py --seconds 10 --out benchmarks/results/routes.json
Starts its own demo target on the CPython 3.15 environment and stops it afterwards.
"""
import argparse
import asyncio
import json
import subprocess
import time
from pathlib import Path

import httpx
import psutil

from load_test import run
from tachyonpulse.config import REPO_ROOT, Settings, interpreter_env

PORT = 8768
ROUTES = ["/fast", "/fix", "/threaded", "/block", "/json", "/cpu", "/leak"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "benchmarks" / "results" / "routes.json")
    args = parser.parse_args()
    base = f"http://127.0.0.1:{PORT}"
    target = psutil.Popen([Settings.from_env().tachyon_python, "-m", "uvicorn", "demo_target.app:app", "--host",
                           "127.0.0.1", "--port", str(PORT), "--loop", "asyncio", "--log-level", "warning"],
                          cwd=REPO_ROOT, env=interpreter_env(), stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                httpx.get(base + "/health", timeout=1, trust_env=False).raise_for_status()
                break
            except httpx.TransportError:
                time.sleep(.2)
        else:
            raise SystemExit("Target unavailable")
        rows = []
        for route in ROUTES:
            rows.append({"route": route, **asyncio.run(run(base, args.seconds, args.concurrency, [route]))})
            print(rows[-1], flush=True)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"seconds": args.seconds, "concurrency": args.concurrency, "routes": rows},
                                       indent=2), encoding="utf-8")
    finally:
        for process in [*target.children(recursive=True), target]:
            try:
                process.terminate()
            except psutil.NoSuchProcess:
                pass
        target.wait(timeout=10)


if __name__ == "__main__":
    main()
