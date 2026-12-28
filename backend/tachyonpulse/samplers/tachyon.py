"""Tachyon (`python -m profiling.sampling attach`) adapter.

Runs the sampler as a subprocess, without a shell, writing collapsed stacks to
a private temp file. Stopping/cancelling only ever kills the sampler process,
never the target.

Mode -> flags (verified against `attach --help` on CPython 3.15.0a6):
  async      --async-aware --async-mode running   (wall clock)
  async_all  --async-aware --async-mode all       (wall clock)
  threads    --all-threads --mode wall
  cpu        --all-threads --mode cpu
`--async-aware` is incompatible with `--mode` and `--all-threads`.
"""
from __future__ import annotations

import asyncio
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from ..config import Settings
from ..errors import CaptureError
from ..analysis.normalizer import ParseError, parse_folded_stacks
from ..core.process_manager import still_same_process, TargetInfo
from .base import CaptureConfig, CaptureResult, measurement_for

_STDERR_LIMIT = 8192
_STDOUT_LIMIT = 8192
# Summary lines printed by `attach` on CPython 3.15.0a6, e.g.
#   Sample rate: 966.48 samples/sec
#   Warning: missed 33 samples from the expected total of 1012 (3.26%)
_RATE_RE = re.compile(r"Sample rate:\s*([\d,]+(?:\.\d+)?)\s*samples/sec", re.IGNORECASE)
_MISSED_RE = re.compile(r"missed\s+([\d,]+)\s+samples from the expected total of\s+([\d,]+)", re.IGNORECASE)


def parse_summary(stdout: str) -> tuple[float | None, list[str]]:
    """Return the sampler's measured rate (Hz) and notes about missed samples.

    The measured rate counts sampling ticks, so it is the right basis for count -> time
    estimates even when some ticks found no running task. None when the line is absent.
    """
    rate = None
    if match := _RATE_RE.search(stdout):
        value = float(match.group(1).replace(",", ""))
        rate = value if value > 0 else None
    notes = []
    if match := _MISSED_RE.search(stdout):
        missed, expected = (int(g.replace(",", "")) for g in match.groups())
        if expected > 0:
            notes.append(f"Sampler missed {missed:,} of {expected:,} expected samples "
                         f"({100 * missed / expected:.1f}%). Time estimates use the measured rate.")
    return rate, notes


def build_command(python: str, config: CaptureConfig, output: Path) -> list[str]:
    if config.pid is None or config.pid <= 0:
        raise CaptureError("INVALID_REQUEST", "A real PID is required")
    cmd = [python, "-m", "profiling.sampling", "attach", "-d", str(config.duration_seconds),
           "-r", str(config.rate_hz), "--collapsed", "-o", str(output)]
    if config.mode == "async":
        cmd += ["--async-aware", "--async-mode", "running"]
    elif config.mode == "async_all":
        cmd += ["--async-aware", "--async-mode", "all"]
    elif config.mode == "threads":
        cmd += ["--all-threads", "--mode", "wall"]
    elif config.mode == "cpu":
        cmd += ["--all-threads", "--mode", "cpu"]
    else:
        raise CaptureError("INVALID_REQUEST", f"Unsupported mode {config.mode}")
    cmd.append(str(config.pid))
    return cmd


def classify_failure(returncode: int, stderr: str, target_alive: bool) -> CaptureError:
    low = stderr.lower()
    if any(s in low for s in ("permission", "access is denied", "operation not permitted", "ptrace")):
        return CaptureError("ATTACH_DENIED", "Target inspection permission denied", detail=stderr)
    if not target_alive or any(s in low for s in ("no such process", "process exited", "not found")):
        return CaptureError("TARGET_EXITED", "Target process exited during capture", detail=stderr)
    if any(s in low for s in ("version", "incompatible", "unsupported")):
        return CaptureError("INCOMPATIBLE_RUNTIME", "Target runtime is incompatible with the sampler",
                            detail=stderr)
    return CaptureError("CAPTURE_FAILED", f"Sampler exited with code {returncode}", detail=stderr)


class TachyonSampler:
    name = "tachyon"

    def __init__(self, settings: Settings, target: TargetInfo, runtime_version: str | None = None):
        self.settings = settings
        self.target = target
        self.runtime_version = runtime_version

    async def capture(self, config: CaptureConfig) -> CaptureResult:
        if not still_same_process(self.target):
            raise CaptureError("TARGET_EXITED", "Target process exited or PID was reused")
        started = datetime.now(timezone.utc)
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="tachyonpulse-") as directory:
            output = Path(directory) / "profile.collapsed"
            cmd = build_command(self.settings.tachyon_python, config, output)
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            except OSError as exc:
                raise CaptureError("SAMPLER_UNAVAILABLE", "Could not start the sampler interpreter",
                                   detail=str(exc)) from exc
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=config.duration_seconds + 20)
            except asyncio.TimeoutError:
                await self._reap(proc)
                raise CaptureError("CAPTURE_TIMEOUT", "Sampler did not finish in time") from None
            except asyncio.CancelledError:
                await self._reap(proc)
                raise
            err_text = (stderr or b"")[:_STDERR_LIMIT].decode(errors="replace")
            if proc.returncode != 0:
                raise classify_failure(proc.returncode or 1, err_text, still_same_process(self.target))

            effective_rate, diagnostics = parse_summary(
                (stdout or b"")[:_STDOUT_LIMIT].decode(errors="replace"))
            if not output.exists() or output.stat().st_size == 0:
                stacks, status = [], "empty"
                diagnostics.append("Sampler produced no samples (target may have been idle).")
            else:
                if output.stat().st_size > self.settings.max_artifact_bytes:
                    raise CaptureError("CAPTURE_FAILED", "Profile output exceeds the size limit")
                text = await asyncio.to_thread(output.read_text, "utf-8", "replace")
                try:
                    stacks = await asyncio.to_thread(parse_folded_stacks, text)
                except ParseError as exc:
                    raise CaptureError("PARSE_ERROR", "Sampler output could not be parsed",
                                       detail=str(exc)) from exc
                status = "complete" if stacks else "empty"
        return CaptureResult(
            provider=self.name, stacks=stacks, started_at=started.isoformat(),
            ended_at=datetime.now(timezone.utc).isoformat(), elapsed_seconds=round(time.monotonic() - t0, 3),
            measurement=measurement_for(config.mode), runtime=self.runtime_version, status=status,
            diagnostics=diagnostics, effective_rate_hz=effective_rate)

    @staticmethod
    async def _reap(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is None:
            try:
                proc.kill()  # sampler only; the target is never touched
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(proc.communicate(), timeout=5)
        except (asyncio.TimeoutError, Exception):
            pass
