"""Merge every stored window of one session into one profile (a whole-session flame graph).

Counts are added per call path, so the result shows where the whole session spent its samples. Windows of one
session share a mode and measurement by construction; mixed inputs are refused anyway. Ordering inside a
window is already lost in folded stacks, so merging loses nothing more.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from ..errors import Conflict, InvalidRequest
from ..models.profile import ProfileSnapshot, StackRecord


@dataclass
class MergedWindows:
    stacks: list[StackRecord]
    thread_stacks: list[StackRecord] | None
    windows: int
    first_sequence: int
    last_sequence: int
    duration_seconds: float
    elapsed_seconds: float | None
    effective_sampling_rate_hz: float | None
    status: str


def _sum(records: list[list[StackRecord]]) -> list[StackRecord]:
    """Add counts of identical (frames, thread, task) records. Keeps thread and task identity for the inspectors."""
    out: dict[tuple, int] = defaultdict(int)
    for stacks in records:
        for s in stacks:
            out[(tuple(s.frames), s.thread_id, s.task)] += s.samples
    rows = [StackRecord(frames=list(f), samples=n, thread_id=t, task=k) for (f, t, k), n in out.items() if n > 0]
    rows.sort(key=lambda r: (-r.samples, r.frames))
    return rows


def merge_windows(snaps: list[ProfileSnapshot]) -> MergedWindows:
    if not snaps:
        raise InvalidRequest("This session has no stored windows to merge")
    kinds = {(s.mode, s.measurement, s.synthetic) for s in snaps}
    if len(kinds) > 1:
        raise Conflict("INCOMPATIBLE_PROFILES", "Windows differ in mode, measurement or synthetic data")
    ordered = sorted(snaps, key=lambda s: s.sequence)
    duration = sum(s.duration_seconds for s in ordered)
    elapsed = [s.elapsed_seconds for s in ordered]
    elapsed_total = sum(elapsed) if all(e is not None for e in elapsed) else None  # type: ignore[arg-type]
    # Rate averaged over time: each window's measured rate weighted by its length. Unknown if any window lacks one.
    rate = None
    if all(s.effective_sampling_rate_hz for s in ordered):
        weights = [(s.elapsed_seconds or s.duration_seconds) for s in ordered]
        if sum(weights) > 0:
            rate = sum(s.effective_sampling_rate_hz * w for s, w in zip(ordered, weights)) / sum(weights)  # type: ignore[operator]
    threads = [s.thread_stacks for s in ordered if s.thread_stacks is not None]
    stacks = _sum([s.stacks for s in ordered])
    status = "empty" if not stacks else "partial" if any(s.status == "partial" for s in ordered) else "complete"
    return MergedWindows(stacks=stacks, thread_stacks=_sum(threads) if threads else None, windows=len(ordered),
                         first_sequence=ordered[0].sequence, last_sequence=ordered[-1].sequence,
                         duration_seconds=duration, elapsed_seconds=elapsed_total,
                         effective_sampling_rate_hz=round(rate, 2) if rate else None, status=status)
