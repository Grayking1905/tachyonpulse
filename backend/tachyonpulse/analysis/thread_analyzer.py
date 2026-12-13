"""Thread view: groups observations by the profiler's thread marker."""
from __future__ import annotations

from collections import defaultdict

from ..models.profile import StackRecord
from .normalizer import split_label


def summarize_threads(stacks: list[StackRecord], top_stacks: int = 5) -> dict:
    by_thread: dict[str, list[StackRecord]] = defaultdict(list)
    for rec in stacks:
        by_thread[rec.thread_id or "unknown"].append(rec)
    total = sum(s.samples for s in stacks)
    threads = []
    for tid, recs in by_thread.items():
        samples = sum(r.samples for r in recs)
        merged: dict[tuple, int] = defaultdict(int)
        for r in recs:
            merged[tuple(r.frames)] += r.samples
        top = sorted(merged.items(), key=lambda kv: -kv[1])[:top_stacks]
        leaf_counts: dict[str, int] = defaultdict(int)
        for frames, n in merged.items():
            leaf_counts[frames[-1]] += n
        leaf = max(leaf_counts.items(), key=lambda kv: kv[1])[0]
        threads.append({
            "thread_id": tid, "samples": samples,
            "share_pct": round(100 * samples / total, 2) if total else 0.0,
            "top_leaf": split_label(leaf)[0], "top_leaf_location": split_label(leaf)[1],
            "stacks": [{"frames": list(f), "samples": n} for f, n in top],
        })
    threads.sort(key=lambda t: -t["samples"])
    return {"available": bool(threads), "threads": threads, "thread_count": len(threads),
            "total_samples": total,
            "note": "Thread IDs are as reported by the profiler. Wall-clock mode includes idle/sleeping threads."}
