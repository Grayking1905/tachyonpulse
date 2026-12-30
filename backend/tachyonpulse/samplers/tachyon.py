"""Tachyon adapter: runs the PID attachment engine (`tachyon_agent.py`) on the sampler interpreter.

The engine attaches once and streams one window of collapsed stacks per `duration_seconds`, so a session
gets a fresh window every 2 s by default instead of paying for a new attach each time. It runs as a
subprocess, without a shell. Stopping or cancelling only ever kills the engine, never the target.

Modes (see tachyon_agent.py): async, async_all, threads, cpu, and combined (async running tasks and all
thread stacks read in the same tick).
"""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path

from ..analysis.normalizer import ParseError, parse_folded_stacks
from ..config import Settings, interpreter_env
from ..core.process_manager import TargetInfo, still_same_process
from ..errors import CaptureError
from .base import CaptureConfig, CaptureResult, measurement_for

AGENT = Path(__file__).with_name("tachyon_agent.py")
MODES = ("async", "async_all", "threads", "cpu", "combined")
_STDERR_LIMIT = 8192
_START_GRACE_SECONDS = 20  # interpreter start plus attach
MISSED_NOTE_PCT = 1.0


def agent_command(python: str, *args: str) -> list[str]:
    return [python, str(AGENT), *args]


def stream_command(python: str, config: CaptureConfig, total_seconds: float | None, max_bytes: int) -> list[str]:
    if config.pid is None or config.pid <= 0:
        raise CaptureError("INVALID_REQUEST", "A real PID is required")
    if config.mode not in MODES:
        raise CaptureError("INVALID_REQUEST", f"Unsupported mode {config.mode}")
    args = ["stream", str(config.pid), "--mode", config.mode, "--rate", str(config.rate_hz),
            "--window", str(config.duration_seconds), "--max-bytes", str(max_bytes)]
    if total_seconds is not None:
        args += ["--duration", f"{total_seconds:.3f}"]
    return agent_command(python, *args)


def classify_failure(returncode: int, stderr: str, target_alive: bool) -> CaptureError:
    low = stderr.lower()
    if any(s in low for s in ("permission", "access is denied", "operation not permitted", "ptrace")):
        return CaptureError("ATTACH_DENIED", "Target inspection permission denied", detail=stderr)
    if returncode == 3 or not target_alive or any(s in low for s in ("no such process", "process exited",
                                                                     "not found")):
        return CaptureError("TARGET_EXITED", "Target process exited during capture", detail=stderr)
    if any(s in low for s in ("version", "incompatible", "unsupported", "profiling.sampling is unavailable")):
        return CaptureError("INCOMPATIBLE_RUNTIME", "Target runtime is incompatible with the sampler",
                            detail=stderr)
    return CaptureError("CAPTURE_FAILED", f"Sampler exited with code {returncode}", detail=stderr)


def window_result(msg: dict, config: CaptureConfig, runtime: str | None) -> CaptureResult:
    """Turn one `window` line from the engine into a CaptureResult."""
    if msg.get("oversized"):
        raise CaptureError("CAPTURE_FAILED", "Profile output exceeds the size limit")
    try:
        stacks = parse_folded_stacks(msg.get("stacks") or "")
        thread_text = msg.get("thread_stacks")
        thread_stacks = parse_folded_stacks(thread_text) if thread_text is not None else None
    except ParseError as exc:
        raise CaptureError("PARSE_ERROR", "Sampler output could not be parsed", detail=str(exc)) from exc
    elapsed = float(msg.get("elapsed") or 0)
    ticks, expected = int(msg.get("ticks") or 0), int(msg.get("expected") or 0)
    rate = ticks / elapsed if elapsed > 0 and ticks > 0 else None
    diagnostics = []
    if expected > 0:
        missed = max(0, expected - ticks)
        if 100 * missed / expected >= MISSED_NOTE_PCT:
            diagnostics.append(f"Sampler missed {missed:,} of {expected:,} expected samples "
                               f"({100 * missed / expected:.1f}%). Time estimates use the measured rate.")
    if not stacks and not thread_stacks:
        diagnostics.append("Sampler produced no samples (target may have been idle).")
    return CaptureResult(
        provider="tachyon", stacks=stacks, thread_stacks=thread_stacks, started_at=msg["started_at"],
        ended_at=msg["ended_at"], elapsed_seconds=round(elapsed, 3), measurement=measurement_for(config.mode),
        runtime=runtime, status="complete" if stacks or thread_stacks else "empty", diagnostics=diagnostics,
        effective_rate_hz=round(rate, 2) if rate else None)


class TachyonSampler:
    name = "tachyon"

    def __init__(self, settings: Settings, target: TargetInfo, runtime_version: str | None = None):
        self.settings = settings
        self.target = target
        self.runtime_version = runtime_version

    async def stream(self, config: CaptureConfig, total_seconds: float | None = None) -> AsyncIterator[CaptureResult]:
        """Attach once and yield one CaptureResult per window until `total_seconds` or cancellation."""
        if not still_same_process(self.target):
            raise CaptureError("TARGET_EXITED", "Target process exited or PID was reused")
        cmd = stream_command(self.settings.tachyon_python, config, total_seconds, self.settings.max_artifact_bytes)
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=interpreter_env(),
                limit=self.settings.max_artifact_bytes + 1024 * 1024)
        except OSError as exc:
            raise CaptureError("SAMPLER_UNAVAILABLE", "Could not start the sampler interpreter",
                               detail=str(exc)) from exc
        stderr_task = asyncio.create_task(proc.stderr.read(_STDERR_LIMIT))
        exited = False
        try:
            timeout = config.duration_seconds + _START_GRACE_SECONDS
            while True:
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
                except asyncio.TimeoutError:
                    raise CaptureError("CAPTURE_TIMEOUT", "Sampler did not deliver a window in time") from None
                except ValueError as exc:  # a line longer than the stream limit
                    raise CaptureError("CAPTURE_FAILED", "Profile output exceeds the size limit",
                                       detail=str(exc)) from exc
                if not line:
                    break
                if len(line) > self.settings.max_artifact_bytes:
                    raise CaptureError("CAPTURE_FAILED", "Profile output exceeds the size limit")
                timeout = config.duration_seconds + 10  # after the first window, no startup cost
                try:
                    msg = json.loads(line)
                except ValueError as exc:
                    raise CaptureError("PARSE_ERROR", "Sampler output could not be parsed",
                                       detail=line[:200].decode(errors="replace")) from exc
                if msg.get("type") == "window":
                    yield await asyncio.to_thread(window_result, msg, config, self.runtime_version)
                elif msg.get("type") == "end" and msg.get("reason") == "exited":
                    exited = True
            rc = await asyncio.wait_for(proc.wait(), timeout=10)
            err = (await stderr_task).decode(errors="replace")
            if exited or rc != 0:
                raise classify_failure(rc or 1, err, not exited and still_same_process(self.target))
        finally:
            if proc.returncode is None:
                await self._reap(proc)
            stderr_task.cancel()

    async def capture(self, config: CaptureConfig) -> CaptureResult:
        """One window of `config.duration_seconds` (used by the CLI and the benchmarks)."""
        t0 = time.monotonic()
        result = None
        async for window in self.stream(config, total_seconds=config.duration_seconds):
            result = window if result is None else _merge(result, window)
        if result is None:
            raise CaptureError("CAPTURE_FAILED", "Sampler delivered no window")
        # elapsed_seconds stays the sampled time (used to turn samples into time); startup is not included.
        result.diagnostics.append(f"Attach and capture took {time.monotonic() - t0:.2f} s in total.")
        return result

    @staticmethod
    async def _reap(proc: asyncio.subprocess.Process) -> None:
        try:
            proc.kill()  # the engine only; the target is never touched
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except (asyncio.TimeoutError, Exception):
            pass


def _merge(a: CaptureResult, b: CaptureResult) -> CaptureResult:
    """Join a short trailing window into the previous one (only `capture` can produce two)."""
    a.stacks = a.stacks + b.stacks
    if a.thread_stacks is not None or b.thread_stacks is not None:
        a.thread_stacks = (a.thread_stacks or []) + (b.thread_stacks or [])
    a.ended_at = b.ended_at
    a.diagnostics = a.diagnostics + [d for d in b.diagnostics if d not in a.diagnostics]
    a.status = "complete" if a.stacks or a.thread_stacks else "empty"
    return a
