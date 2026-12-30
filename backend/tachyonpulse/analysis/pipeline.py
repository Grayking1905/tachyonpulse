"""Turn a ProfileSnapshot into the analysis payload sent to the dashboard."""
from __future__ import annotations

from ..models.alert import Alert
from ..models.profile import ProfileSnapshot
from .async_analyzer import summarize_tasks
from .blocker_detector import detect_blockers
from .flamegraph import build_flamegraph, hotspots
from .normalizer import aggregate_by_frames
from .thread_analyzer import summarize_threads


def analyze(snap: ProfileSnapshot, threshold_ms: float) -> tuple[dict, list[Alert]]:
    folded = aggregate_by_frames(snap.stacks)
    # Prefer the rate the sampler achieved: when it falls behind, the requested rate overstates time.
    measured = snap.effective_sampling_rate_hz
    rate, basis = (measured, "measured_rate") if measured and measured > 0 else \
        (snap.requested_sampling_rate_hz, "requested_rate")
    detection = detect_blockers(snap.stacks, mode=snap.mode, measurement=snap.measurement,
                                rate_hz=rate, threshold_ms=threshold_ms, rate_basis=basis)
    tree = build_flamegraph(folded) if folded else None
    payload = {
        "profile_id": snap.profile_id,
        "session_id": snap.session_id,
        "sequence": snap.sequence,
        "captured_at": snap.captured_at,
        "provider": snap.provider,
        "synthetic": snap.synthetic,
        "pid": snap.pid,
        "mode": snap.mode,
        "measurement": snap.measurement,
        "status": snap.status,
        "runtime": snap.runtime,
        "duration_seconds": snap.duration_seconds,
        "elapsed_seconds": snap.elapsed_seconds,
        "requested_sampling_rate_hz": snap.requested_sampling_rate_hz,
        "effective_sampling_rate_hz": snap.effective_sampling_rate_hz,
        "total_samples": snap.total_samples,
        "metrics": snap.metrics,
        "diagnostics": snap.diagnostics,
        "refresh_gap_seconds": snap.refresh_gap_seconds,
        "count_unit": snap.count_unit,
        "flamegraph": tree,
        "hotspots": hotspots(folded) if folded else [],
        # `combined` mode carries every OS thread from the same ticks as the async await chains.
        "threads": summarize_threads(snap.thread_stacks if snap.thread_stacks is not None else snap.stacks),
        "thread_flamegraph": build_flamegraph(aggregate_by_frames(snap.thread_stacks))
        if snap.thread_stacks else None,
        "tasks": summarize_tasks(snap.stacks),
        "alerts": [a.model_dump() for a in detection.alerts],
        "blocker_detection": {"available": detection.available, "reason": detection.reason,
                              "threshold_ms": threshold_ms},
    }
    return payload, detection.alerts
