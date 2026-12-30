"""Placebo check for paired.py: the same paired design, but the "profiled" arm runs no profiler.

`spin`  : an unrelated process keeps one core busy.
`timer` : an unrelated idle process asks Windows for 1 ms timer resolution (Windows only).
If either changes throughput the way profiling appears to, the harness is measuring the machine, not the profiler.

Usage: python benchmarks/control.py --kind spin --out benchmarks/results/control-spin.json
"""
import argparse
import asyncio
import json
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psutil

from load_test import run
from tachyonpulse.config import REPO_ROOT, Settings, interpreter_env

PORT = 8769
PATHS = ["/fast", "/threaded", "/block", "/fast"]  # the paired.py mix
PLACEBOS = {
    "spin": "while True: pass",
    "timer": "import ctypes, time; ctypes.windll.winmm.timeBeginPeriod(1); time.sleep(3600)",
}


def stop(process):
    for p in [*process.children(recursive=True), process]:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=sorted(PLACEBOS), required=True)
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument("--seconds", type=int, default=6)
    parser.add_argument("--out", type=Path, required=True)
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
        asyncio.run(run(base, 2, 4, PATHS))
        rows = []
        for i in range(args.pairs):
            pair = {}
            for placebo in ([False, True] if i % 2 == 0 else [True, False]):
                extra = psutil.Popen([sys.executable, "-c", PLACEBOS[args.kind]]) if placebo else None
                try:
                    pair["placebo" if placebo else "baseline"] = asyncio.run(run(base, args.seconds, 4, PATHS))
                finally:
                    if extra:
                        stop(extra)
            pair["overhead_pct"] = 100 * (1 - pair["placebo"]["throughput_rps"] / pair["baseline"]["throughput_rps"])
            rows.append(pair)
            print(i + 1, round(pair["overhead_pct"], 2), flush=True)
        values = [r["overhead_pct"] for r in rows]
        rng = random.Random(42)
        medians = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(10000))
        result = {"kind": args.kind, "pairs": args.pairs, "seconds": args.seconds, "routes": PATHS, "trials": rows,
                  "median_overhead_pct": statistics.median(values), "bootstrap95_pct": [medians[249], medians[9749]]}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(result["median_overhead_pct"], result["bootstrap95_pct"])
    finally:
        stop(target)


if __name__ == "__main__":
    main()
