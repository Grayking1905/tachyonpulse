"""Async view: preserves profiler-provided task markers; invents no task IDs."""
from __future__ import annotations

from collections import defaultdict

from ..models.profile import StackRecord
from .flamegraph import build_flamegraph
from .normalizer import TASK_LABEL, split_label


def _after_task(frames: list[str]) -> list[str]:
    idx = len(frames) - 1 - frames[::-1].index(TASK_LABEL)
    return frames[idx + 1:]


def summarize_tasks(stacks: list[StackRecord], top_tasks: int = 25) -> dict:
    records = [s for s in stacks if TASK_LABEL in s.frames]
    if not records:
        return {"available": False, "tasks": [], "tree": None, "total_samples": 0,
                "note": "No <task> markers in this profile. Use an async capture mode."}

    per_task: dict[str, dict] = defaultdict(lambda: {"samples": 0, "leaves": defaultdict(int)})
    logical: dict[tuple[str, ...], int] = defaultdict(int)
    total = 0
    for rec in records:
        total += rec.samples
        chain = _after_task(rec.frames)
        logical[tuple(chain) if chain else (TASK_LABEL,)] += rec.samples
        name = rec.task or "unnamed"
        t = per_task[name]
        t["samples"] += rec.samples
        t["leaves"][chain[-1] if chain else TASK_LABEL] += rec.samples

    tasks = []
    for name, t in sorted(per_task.items(), key=lambda kv: -kv[1]["samples"])[:top_tasks]:
        leaf, leaf_n = max(t["leaves"].items(), key=lambda kv: kv[1])
        tasks.append({"name": name, "samples": t["samples"],
                      "share_pct": round(100 * t["samples"] / total, 2),
                      "top_leaf": split_label(leaf)[0], "top_leaf_location": split_label(leaf)[1],
                      "top_leaf_samples": leaf_n})
    return {"available": True, "tasks": tasks, "task_count": len(per_task),
            "tree": build_flamegraph(dict(logical)) if logical else None, "total_samples": total,
            "note": "Running tasks only unless mode is async_all; a waiting task is not evidence of a blocker."}
