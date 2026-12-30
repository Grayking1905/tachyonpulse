"""Conservative external potential-blocker detector.

Works only on async *running-task* wall-clock profiles: every sample is then an
observation of the task that was executing on the loop thread, so cumulative
observed time at a call path can be approximated as count / rate. Folded stacks
lose ordering and timestamps, so this can never prove a contiguous block.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from ..models.alert import Alert
from ..models.profile import StackRecord
from .normalizer import TASK_LABEL, split_label

# (kind, regex on function label, human description)
_SYNC_PATTERNS: list[tuple[str, re.Pattern, str]] = [
    ("sync_json", re.compile(r"\b(loads|raw_decode|JSONDecoder\.decode|load)\b"), "synchronous JSON parsing"),
    ("sync_sleep", re.compile(r"\bsleep\b"), "synchronous sleep"),
    ("sync_io", re.compile(r"\b(recv|recv_into|send|sendall|connect|accept|read|readline|write|flush|"
                           r"StreamHandler\.emit|urlopen|getaddrinfo)\b"), "synchronous I/O"),
    ("sync_lock", re.compile(r"\b(acquire|Lock\.|wait)\b"), "blocking lock/wait"),
    ("sync_cpu", re.compile(r"\b(sha\d*|pbkdf2|compress|decompress|sort|sorted|dumps|findall|"
                            r"re\.\w+|hashlib)\b"), "CPU-heavy library call"),
]
# Frames that mean the loop is merely idle or delegating work; never alert on these.
_IDLE = re.compile(r"\b(select|_run_once|_poll|run_forever|run_in_executor|to_thread|_worker|"
                   r"epoll|GetQueuedCompletionStatus)\b")
# Machinery frames: a leaf here means framework glue, not suspect user code.
_FRAMEWORK_FILES = re.compile(r"^(routing|applications|errors|exceptions|_exception_handler|"
                              r"h11_impl|httptools_impl|proxy_headers|base_events|events|tasks|"
                              r"runners|streams|selector_events|proactor_events)\.py:")


# asyncio's own awaitable machinery: never a synchronous blocker.
# This includes the event loops' own transports: IocpProactor.send / recv are overlapped (non-blocking) calls.
_ASYNCIO_FILES = re.compile(r"^(tasks|futures|locks|queues|events|base_events|streams|proactor_events|"
                            r"selector_events|windows_events|windows_utils|unix_events)\.py:")


@dataclass
class DetectionResult:
    available: bool
    reason: str | None
    alerts: list[Alert]


def detect_blockers(stacks: list[StackRecord], *, mode: str, measurement: str, rate_hz: float,
                    threshold_ms: float, max_alerts: int = 20,
                    rate_basis: str = "requested_rate") -> DetectionResult:
    if mode not in ("async", "combined") or measurement != "wall":
        return DetectionResult(False, "Blocker detection needs async running-task wall-clock sampling "
                                      "(mode 'async' or 'combined'). Other modes cannot attribute samples "
                                      "to the event loop.", [])
    if rate_hz <= 0:
        return DetectionResult(False, "Unknown sampling rate", [])

    grouped: dict[tuple, dict] = defaultdict(lambda: {"samples": 0, "stack": None, "kind": None, "desc": None})
    for rec in stacks:
        if TASK_LABEL not in rec.frames:
            continue
        frames = rec.frames[len(rec.frames) - rec.frames[::-1].index(TASK_LABEL):]  # after last <task>
        if not frames:
            continue
        leaf = frames[-1]
        leaf_name, leaf_loc = split_label(leaf)
        if _IDLE.search(leaf_name) or (leaf_loc and _ASYNCIO_FILES.match(leaf_loc)):
            continue
        kind = desc = None
        # Inspect leaf first, then ancestors, so the deepest sync-looking frame wins.
        for label in reversed(frames):
            name, loc = split_label(label)
            if loc and _ASYNCIO_FILES.match(loc):
                continue
            for k, pattern, d in _SYNC_PATTERNS:
                if pattern.search(name):
                    kind, desc = k, d
                    break
            if kind:
                break
        if kind is None:
            if leaf_loc and _FRAMEWORK_FILES.match(leaf_loc):
                continue
            kind, desc = "hot_leaf", "code running on the event loop with no await in the observed path"
        key = (kind, leaf)
        entry = grouped[key]
        entry["samples"] += rec.samples
        entry["kind"], entry["desc"] = kind, desc
        if entry["stack"] is None or rec.samples > entry.get("best", 0):
            entry["stack"], entry["best"] = frames, rec.samples

    alerts: list[Alert] = []
    for (kind, leaf), e in grouped.items():
        est_ms = e["samples"] / rate_hz * 1000
        if est_ms < threshold_ms:
            continue
        confidence = "low" if kind == "hot_leaf" else "medium"
        severity = "critical" if est_ms >= threshold_ms * 5 else "warning"
        alerts.append(Alert(
            kind=kind, severity=severity, confidence=confidence, stack=e["stack"],
            observed_samples=e["samples"], threshold_ms=threshold_ms,
            estimated_observed_ms=round(est_ms, 1), rate_basis=rate_basis,
            evidence=f"{e['desc'].capitalize()} observed in a running asyncio task "
                     f"({e['samples']} samples at {rate_hz:g} Hz"
                     f"{' measured' if rate_basis == 'measured_rate' else ''})."))
    alerts.sort(key=lambda a: -a.observed_samples)
    return DetectionResult(True, None, alerts[:max_alerts])
