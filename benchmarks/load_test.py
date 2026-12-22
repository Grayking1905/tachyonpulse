"""Concurrent traffic generator for the demo target.

Usage: python benchmarks/load_test.py --base http://127.0.0.1:8001 --seconds 30 --concurrency 8
Reports throughput and p50/p95/p99 latency.
"""
from __future__ import annotations

import argparse
import asyncio
import statistics
import time

import httpx

DEFAULT_MIX = ["/fast", "/fast", "/block", "/json", "/threaded", "/fix"]


async def worker(client: httpx.AsyncClient, paths: list[str], deadline: float, out: list[float]) -> int:
    i = 0
    errors = 0
    while time.monotonic() < deadline:
        path = paths[i % len(paths)]
        i += 1
        start = time.perf_counter()
        try:
            (await client.get(path)).raise_for_status()
        except httpx.HTTPError:
            errors += 1
            continue
        out.append((time.perf_counter() - start) * 1000)
    return errors


def pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * p))]


async def run(base: str, seconds: float, concurrency: int, paths: list[str]) -> dict:
    latencies: list[float] = []
    async with httpx.AsyncClient(base_url=base, timeout=10, trust_env=False) as client:
        start = time.monotonic()
        errors = await asyncio.gather(*(worker(client, paths, start+seconds, latencies) for _ in range(concurrency)))
        elapsed = time.monotonic() - start
    if not latencies:
        raise SystemExit("no successful requests")
    return {
        "requests": len(latencies),
        "errors": sum(errors),
        "throughput_rps": round(len(latencies) / elapsed, 2),
        "mean_ms": round(statistics.fmean(latencies), 2),
        "p50_ms": round(pct(latencies, 0.50), 2),
        "p95_ms": round(pct(latencies, 0.95), 2),
        "p99_ms": round(pct(latencies, 0.99), 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8001")
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--paths", nargs="*", default=DEFAULT_MIX)
    args = ap.parse_args()
    print(asyncio.run(run(args.base, args.seconds, args.concurrency, args.paths)))


if __name__ == "__main__":
    main()
