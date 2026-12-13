"""External process metrics via psutil. HTTP latency/throughput are NOT derivable
from stack samples, so they are reported as unavailable (null)."""
from __future__ import annotations

import psutil


class ProcessMetrics:
    def __init__(self, pid: int | None, create_time: float | None):
        self._proc: psutil.Process | None = None
        if pid is not None:
            try:
                proc = psutil.Process(pid)
                if create_time is None or abs(proc.create_time() - create_time) < 0.01:
                    self._proc = proc
                    proc.cpu_percent(None)  # prime the interval counter
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                self._proc = None

    def sample(self) -> dict:
        base = {"available": False, "cpu_percent": None, "rss_bytes": None, "num_threads": None,
                "cpu_basis": "percent of one logical core since the previous sample",
                "latency_p99_ms": None, "throughput_rps": None,
                "latency_note": "Needs an external load generator or app metrics; not derivable from samples."}
        if self._proc is None:
            return base
        try:
            with self._proc.oneshot():
                return base | {"available": True, "cpu_percent": round(self._proc.cpu_percent(None), 1),
                               "rss_bytes": self._proc.memory_info().rss,
                               "num_threads": self._proc.num_threads()}
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return base
