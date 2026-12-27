"""Time the control plane's hot paths on fixed inputs. No target process or sampler needed.

Usage: python benchmarks/components.py --out benchmarks/results/components.json
"""
import argparse
import asyncio
import gzip
import json
import os
import platform
import random
import statistics
import tempfile
import time
from pathlib import Path

from tachyonpulse.analysis.blocker_detector import detect_blockers
from tachyonpulse.analysis.differential import diff_profiles
from tachyonpulse.analysis.flamegraph import build_flamegraph, hotspots
from tachyonpulse.analysis.normalizer import aggregate_by_frames, parse_folded_stacks, total_samples
from tachyonpulse.analysis.pipeline import analyze
from tachyonpulse.config import REPO_ROOT, Settings
from tachyonpulse.core.process_manager import list_python_processes
from tachyonpulse.models.profile import ProfileSnapshot
from tachyonpulse.models.session import SessionInfo
from tachyonpulse.recorder import RouteRecorder
from tachyonpulse.storage.database import Database
from tachyonpulse.storage.profile_store import ProfileStore, new_id
from tachyonpulse.storage.repositories import Repository, now_iso
from tachyonpulse.streaming.websocket_manager import Hub

FIXTURES = REPO_ROOT / "tests" / "fixtures"


def stats(times_ms):
    ordered = sorted(times_ms)
    return {"runs": len(ordered), "median_ms": statistics.median(ordered),
            "p95_ms": ordered[int(0.95 * (len(ordered) - 1))], "min_ms": ordered[0], "max_ms": ordered[-1]}


def measure(fn, runs=30):
    fn()  # warm-up
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        fn()
        times.append((time.perf_counter() - start) * 1000)
    return stats(times)


def synthetic_text(rows, depth=30, seed=42):
    rng = random.Random(seed)
    lines = []
    for i in range(rows):
        frames = [f"mod{d}.py:func{d}_{rng.randint(0, 3 if d < depth - 3 else 200)}:{d + 1}" for d in range(depth)]
        lines.append(f"tid:{i % 8};<task>:Task-{i % 100}:0;{';'.join(frames)} {rng.randint(1, 50)}")
    return "\n".join(lines)


def snapshot(text, session_id="sess_000000000000", sequence=1):
    stacks = parse_folded_stacks(text)
    return ProfileSnapshot(profile_id=new_id("prof"), session_id=session_id, sequence=sequence, provider="tachyon",
                           mode="async", duration_seconds=2, requested_sampling_rate_hz=1000,
                           total_samples=total_samples(stacks), captured_at=now_iso(), stacks=stacks)


def analysis_cases(name, text):
    stacks = parse_folded_stacks(text)
    folded = aggregate_by_frames(stacks)
    snap, other = snapshot(text), snapshot(text, sequence=2)
    info = {"lines": len(text.splitlines()), "unique_records": len(stacks), "bytes": len(text.encode())}
    cases = {
        "parse_folded_stacks": lambda: parse_folded_stacks(text),
        "aggregate_by_frames": lambda: aggregate_by_frames(stacks),
        "build_flamegraph": lambda: build_flamegraph(folded),
        "hotspots": lambda: hotspots(folded),
        "detect_blockers": lambda: detect_blockers(stacks, mode="async", measurement="wall", rate_hz=1000,
                                                   threshold_ms=20),
        "analyze (all of the above + views)": lambda: analyze(snap, 20),
        "diff_profiles": lambda: diff_profiles(snap, other),
    }
    return {"input": name, **info, "results": {k: measure(fn) for k, fn in cases.items()}}


def compression_cases(text):
    raw = snapshot(text).model_dump_json().encode()
    rows = []
    for level in (1, 3, 6, 9):
        timing = measure(lambda level=level: gzip.compress(raw, level))
        rows.append({"level": level, "bytes_in": len(raw), "bytes_out": len(gzip.compress(raw, level)), **timing})
    return rows


def storage_cases(text, tmp):
    db = Database(Path(tmp) / "bench.sqlite3")
    repo = Repository(db, ProfileStore(Path(tmp), 20 * 1024 * 1024), max_profiles_per_session=200)

    def session():
        info = SessionInfo(id=new_id("sess"), provider="demo", synthetic=True, pid=None, mode="async",
                           duration_seconds=2, sampling_rate_hz=1000, blocker_threshold_ms=20,
                           max_session_seconds=300, status="completed", created_at=now_iso())
        repo.create_session(info, None)
        return info.id

    sid = session()
    base = snapshot(text, sid)
    counter = iter(range(2, 10_000))

    def add():
        repo.add_profile(base.model_copy(update={"profile_id": new_id("prof"), "sequence": next(counter)}))

    add_result = measure(add)
    repo.add_profile(base)
    load_result = measure(lambda: repo.get_profile(base.profile_id))
    results = {"add_profile": add_result, "get_profile": load_result}
    for target in (50, 200):
        while len(db.query("SELECT id FROM sessions")) < target:
            session()
        results[f"list_sessions({target})"] = measure(lambda target=target: repo.list_sessions(target))
    db.close()
    return results


def hub_cases(payload):
    rows = []
    for clients in (1, 10, 50):
        hub = Hub(8)
        subs = [hub.subscribe("s") for _ in range(clients)]

        async def cycle():
            hub.publish("s", "snapshot", payload)
            for sub in subs:
                json.dumps(await sub.get(1))  # what send_json does per client

        loop = asyncio.new_event_loop()
        rows.append({"clients": clients, **measure(lambda: loop.run_until_complete(cycle()))})
        loop.close()
    return rows


def recorder_cases(requests=2000, rounds=15):
    async def app(scope, receive, send):
        sum(range(2000))  # a little handler work
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        return {"type": "http.request"}

    async def send(_):
        pass

    async def drive(target):
        start = time.perf_counter()
        for _ in range(requests):
            await target({"type": "http", "method": "GET"}, receive, send)
        return (time.perf_counter() - start) / requests * 1_000_000

    async def run():
        recorder = RouteRecorder(app)
        await drive(app), await drive(recorder)  # warm-up
        plain, wrapped = [], []
        for i in range(rounds):
            for target, bucket in ((app, plain), (recorder, wrapped))[::1 if i % 2 == 0 else -1]:
                bucket.append(await drive(target))
        recorder.close()
        return plain, wrapped

    plain, wrapped = asyncio.run(run())
    return {"requests_per_round": requests, "rounds": rounds, "plain_median_us": statistics.median(plain),
            "recorded_median_us": statistics.median(wrapped),
            "added_median_us": statistics.median(w - p for p, w in zip(plain, wrapped))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "benchmarks" / "results" / "components.json")
    args = parser.parse_args()

    inputs = {"real_async fixture": (FIXTURES / "real_async.collapsed.txt").read_text(encoding="utf-8"),
              "synthetic 1,000 stacks": synthetic_text(1000),
              "synthetic 10,000 stacks": synthetic_text(10_000)}
    report = {"created_at": now_iso(), "os": platform.platform(), "cores": os.cpu_count(),
              "python": platform.python_version(), "analysis": []}
    for name, text in inputs.items():
        print("analysis:", name, flush=True)
        report["analysis"].append(analysis_cases(name, text))
    print("compression / storage / hub / recorder", flush=True)
    medium = inputs["synthetic 1,000 stacks"]
    report["gzip"] = compression_cases(medium)
    with tempfile.TemporaryDirectory() as tmp:
        report["storage"] = storage_cases(medium, tmp)
    report["websocket_fanout"] = hub_cases(analyze(snapshot(medium), 20)[0])
    report["recorder"] = recorder_cases()
    processes = []
    report["process_listing"] = measure(
        lambda: processes.append(len(asyncio.run(list_python_processes(Settings(), None)))), runs=10)
    report["process_listing"]["python_processes_found"] = processes[-1]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
