"""Where does profiling overhead come from? Paired runs that add one piece at a time.

Every arm is compared with an unprofiled run right before or after it (the order alternates), on the
same demo target and the same CPU-bound workload (`/json`, 4 clients). Arms:

  sampler-async    only `profiling.sampling attach --async-aware`, 2 s windows back to back, output unused
  sampler-threads  the same with `--all-threads --mode wall`
  spin             no sampler: another process keeps one core busy (CPU competition only)
  full-inproc      a real async session with the control plane inside this process, next to the load
                   generator (the setup paired.py uses)
  full-api         a real async session with the control plane in its own API server process

Usage: python benchmarks/overhead_breakdown.py --pairs 6 --seconds 6 --out benchmarks/results/<date>/overhead-breakdown.json
"""
import argparse
import asyncio
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import psutil
from fastapi.testclient import TestClient

from load_test import run
from tachyonpulse.api import create_app
from tachyonpulse.config import REPO_ROOT, Settings, interpreter_env

TARGET_PORT, API_PORT = 8770, 8772
PATHS = ["/json"]
CLIENTS = 4
SAMPLER_FLAGS = {"async": ["--async-aware", "--async-mode", "running"],
                 "threads": ["--all-threads", "--mode", "wall"]}
ARMS = ["sampler-async", "sampler-threads", "spin", "full-inproc", "full-api"]


def wait_http(url, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            return httpx.get(url, timeout=1, trust_env=False).raise_for_status().json()
        except httpx.HTTPError:
            time.sleep(0.2)
    raise SystemExit(f"{url} did not answer")


def stop(proc):
    for p in [*proc.children(recursive=True), proc]:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    try:
        proc.wait(timeout=10)
    except psutil.TimeoutExpired:
        pass


class SamplerCpu:
    """Adds up the CPU seconds of every `profiling.sampling` process below `root` while it runs."""

    def __init__(self, root):
        self.root, self.seen, self._stop = root, {}, threading.Event()
        self._thread = threading.Thread(target=self._poll, daemon=True)

    def _poll(self):
        while not self._stop.wait(0.1):
            try:
                children = self.root.children(recursive=True)
            except psutil.Error:
                continue
            for p in children:
                try:
                    if "profiling.sampling" in " ".join(p.cmdline()):
                        t = p.cpu_times()
                        self.seen[p.pid] = t.user + t.system
                except psutil.Error:
                    pass

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join()

    @property
    def seconds(self):
        return sum(self.seen.values())


@contextmanager
def sampler_loop(python, pid, mode, rate, out):
    done = threading.Event()

    def loop():
        while not done.is_set():
            proc = subprocess.Popen([python, "-m", "profiling.sampling", "attach", "-d", "2", "-r", str(rate),
                                     "--collapsed", "-o", str(out), *SAMPLER_FLAGS[mode], str(pid)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=interpreter_env())
            while proc.poll() is None:
                if done.wait(0.05):
                    proc.kill()  # the sampler only, never the target
                    proc.wait()
                    return

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield {}
    finally:
        done.set()
        thread.join()


@contextmanager
def spin():
    proc = psutil.Popen([sys.executable, "-c", "while True: pass"])
    try:
        yield {}
    finally:
        stop(proc)


@contextmanager
def session(post, get, pid, rate):
    sid = post("/api/sessions", {"pid": pid, "mode": "async", "duration_seconds": 2, "sampling_rate": rate})["id"]
    info = {}
    try:
        yield info
    finally:
        post(f"/api/sessions/{sid}/stop", {})
        info["windows"] = len(get(f"/api/sessions/{sid}/profiles")["profiles"])


def tree_cpu(proc):
    """CPU seconds of a process and its children, leaving out sampler processes.

    On Windows a venv python.exe is a launcher that runs the real interpreter as a child.
    """
    total = 0.0
    for p in [proc, *proc.children(recursive=True)]:
        try:
            if "profiling.sampling" not in " ".join(p.cmdline()):
                total += sum(p.cpu_times()[:2])
        except psutil.Error:
            pass
    return total


def bootstrap(values):
    rng = random.Random(42)
    medians = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(10000))
    return [medians[249], medians[9749]]


def measure(name, make_on, root, base, pairs, seconds, control_plane=None):
    rows = []
    for i in range(pairs):
        pair = {}
        for on in ([False, True] if i % 2 == 0 else [True, False]):
            if not on:
                pair["off"] = asyncio.run(run(base, seconds, CLIENTS, PATHS))
                continue
            cp_before = tree_cpu(control_plane) if control_plane else None
            with SamplerCpu(root) as cpu:
                with make_on() as info:
                    start = time.monotonic()
                    pair["on"] = asyncio.run(run(base, seconds, CLIENTS, PATHS))
                    wall = time.monotonic() - start
            pair.update(info)
            pair["sampler_cpu_pct"] = round(100 * cpu.seconds / wall, 1)
            if control_plane:
                pair["control_plane_cpu_pct"] = round(100 * (tree_cpu(control_plane) - cp_before) / wall, 1)
        pair["overhead_pct"] = 100 * (1 - pair["on"]["throughput_rps"] / pair["off"]["throughput_rps"])
        rows.append(pair)
        print(f"{name} {i + 1}: {pair['overhead_pct']:.2f}% sampler cpu {pair.get('sampler_cpu_pct')}%", flush=True)
    values = [r["overhead_pct"] for r in rows]
    med = lambda key, side: statistics.median(r[side][key] for r in rows)  # noqa: E731
    summary = {"median_overhead_pct": statistics.median(values), "bootstrap95_pct": bootstrap(values),
               "rps_off": med("throughput_rps", "off"), "rps_on": med("throughput_rps", "on"),
               "p50_off": med("p50_ms", "off"), "p50_on": med("p50_ms", "on"),
               "sampler_cpu_pct": statistics.median(r["sampler_cpu_pct"] for r in rows)}
    if control_plane:
        summary["control_plane_cpu_pct"] = statistics.median(r["control_plane_cpu_pct"] for r in rows)
    return {"summary": summary, "trials": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--seconds", type=int, default=6)
    parser.add_argument("--rate", type=int, default=1000)
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=ARMS)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    python = Settings.from_env().tachyon_python
    me = psutil.Process()
    base = f"http://127.0.0.1:{TARGET_PORT}"
    target = psutil.Popen([python, "-m", "uvicorn", "demo_target.app:app", "--host", "127.0.0.1", "--port",
                           str(TARGET_PORT), "--loop", "asyncio", "--log-level", "warning"],
                          cwd=REPO_ROOT, env=interpreter_env(), stdout=subprocess.DEVNULL)
    results = {"created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "os": platform.platform(), "cores": os.cpu_count(),
               "workload": {"paths": PATHS, "clients": CLIENTS, "seconds": args.seconds, "pairs": args.pairs,
                            "rate_hz": args.rate}, "arms": {}}
    try:
        pid = wait_http(base + "/health")["pid"]
        asyncio.run(run(base, 2, CLIENTS, PATHS))  # warm-up
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for arm in args.arms:
                print("==", arm, flush=True)
                if arm.startswith("sampler-"):
                    mode = arm.split("-")[1]
                    results["arms"][arm] = measure(arm, lambda m=mode: sampler_loop(python, pid, m, args.rate,
                                                                                    tmp / "out.collapsed"),
                                                   me, base, args.pairs, args.seconds)
                elif arm == "spin":
                    results["arms"][arm] = measure(arm, spin, me, base, args.pairs, args.seconds)
                elif arm == "full-inproc":
                    with TestClient(create_app(Settings(data_dir=tmp / "inproc"))) as c:
                        def post(path, body):
                            return c.post(path, json=body).raise_for_status().json()

                        def get(path):
                            return c.get(path).raise_for_status().json()

                        results["arms"][arm] = measure(arm, lambda: session(post, get, pid, args.rate), me, base,
                                                       args.pairs, args.seconds)
                else:
                    api = psutil.Popen([sys.executable, "-m", "uvicorn", "tachyonpulse.api:app", "--host",
                                        "127.0.0.1", "--port", str(API_PORT), "--log-level", "warning"],
                                       env={**os.environ, "TACHYONPULSE_DATA_DIR": str(tmp / "api")},
                                       stdout=subprocess.DEVNULL)
                    try:
                        api_base = f"http://127.0.0.1:{API_PORT}"
                        wait_http(api_base + "/api/health")
                        with httpx.Client(base_url=api_base, timeout=30, trust_env=False) as h:
                            def post(path, body):
                                return h.post(path, json=body).raise_for_status().json()

                            def get(path):
                                return h.get(path).raise_for_status().json()

                            results["arms"][arm] = measure(arm, lambda: session(post, get, pid, args.rate), api,
                                                           base, args.pairs, args.seconds, control_plane=api)
                    finally:
                        stop(api)
                print(json.dumps(results["arms"][arm]["summary"]), flush=True)
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")  # keep partial results
    finally:
        stop(target)
    print("wrote", args.out)


if __name__ == "__main__":
    main()
