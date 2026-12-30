"""Session lifecycle: created -> validating -> running -> stopping -> completed/failed.

One capture loop per session. A per-target-identity lock prevents concurrent
sessions on the same process, and a global semaphore bounds real captures.
Stopping cancels and reaps only the sampler subprocess, never the target.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import aclosing
from typing import Any

from ..analysis.pipeline import analyze
from ..analysis.normalizer import total_samples
from ..config import Settings
from ..errors import AppError, CaptureError, Conflict, InvalidRequest, NotFound
from ..models.profile import ProfileSnapshot
from ..models.session import SessionCreate, SessionInfo
from ..monitoring.system_metrics import ProcessMetrics
from ..samplers.base import CaptureConfig, Sampler
from ..samplers.demo import DemoSampler
from ..samplers.tachyon import TachyonSampler
from ..storage.profile_store import new_id
from ..storage.repositories import Repository, now_iso
from ..streaming.websocket_manager import Hub
from .process_manager import TargetInfo, resolve_target
from .runtime_validator import SamplerRuntime, require_sampler

log = logging.getLogger("tachyonpulse.sessions")
RETRYABLE = {"CAPTURE_FAILED", "CAPTURE_TIMEOUT", "PARSE_ERROR"}
MAX_RETRIES = 3
ACTIVE = {"created", "validating", "running", "stopping"}


class SessionManager:
    def __init__(self, settings: Settings, repo: Repository, hub: Hub):
        self.settings, self.repo, self.hub = settings, repo, hub
        self._tasks: dict[str, asyncio.Task] = {}
        self._targets: dict[str, str] = {}  # target identity -> session id
        self._session_target: dict[str, str] = {}
        self._real_active = 0
        self._sem = asyncio.Semaphore(settings.max_concurrent_captures)
        self.runtime: SamplerRuntime | None = None

    # ---- start
    async def create(self, req: SessionCreate, actor: str = "local") -> SessionInfo:
        target: TargetInfo | None = None
        sampler: Sampler
        if req.provider == "demo":
            if req.pid is not None:
                raise InvalidRequest("Demo sessions must not specify a PID (data is synthetic)")
            sampler = DemoSampler()
        else:
            if req.pid is None:
                raise InvalidRequest("A PID is required for the tachyon provider")
            self.runtime = await require_sampler(self.settings.tachyon_python)
            target = await resolve_target(req.pid, req.target_create_time, self.settings, self.runtime.version)
            if target.compatible is False:
                raise AppError("INCOMPATIBLE_RUNTIME", target.note or "Target runtime is incompatible", 422)
            if target.compatible is None and not req.confirm_unverified:
                raise Conflict("UNVERIFIED_RUNTIME",
                               "Could not verify the target's Python version; resend with confirm_unverified=true")
            if target.identity in self._targets:
                raise Conflict("SESSION_ACTIVE", "A session is already profiling this process")
            if self._real_active >= self.settings.max_concurrent_captures:
                raise AppError("CAPACITY", "Too many concurrent profiling sessions", 429)
            sampler = TachyonSampler(self.settings, target, self.runtime.version)

        info = SessionInfo(
            id=new_id("sess"), provider=req.provider, synthetic=req.provider == "demo",
            pid=target.pid if target else None, mode=req.mode, duration_seconds=req.duration_seconds,
            sampling_rate_hz=req.rate_hz, blocker_threshold_ms=req.blocker_threshold_ms,
            max_session_seconds=min(req.max_session_seconds, self.settings.max_session_seconds),
            status="validating", created_at=now_iso(), label=req.label,
            scenario=req.scenario if req.provider == "demo" else None)
        process_id = None
        if target:
            # Reserve before the first await so simultaneous starts cannot both win.
            self._targets[target.identity] = info.id
            self._session_target[info.id] = target.identity
            self._real_active += 1
        try:
            if target:
                process_id = await asyncio.to_thread(self.repo.upsert_process, target.pid, target.create_time,
                                                     target.exe, target.python_version)
            await asyncio.to_thread(self.repo.create_session, info, process_id)
            await asyncio.to_thread(self.repo.audit, actor, "session_start", info.id,
                                    f"{req.provider} pid={info.pid} mode={req.mode}")
        except BaseException:
            self._release(info.id)
            raise
        self._tasks[info.id] = asyncio.create_task(self._run(info, sampler, target), name=info.id)
        return info

    # ---- loop
    async def _run(self, info: SessionInfo, sampler: Sampler, target: TargetInfo | None) -> None:
        sid = info.id
        metrics = ProcessMetrics(target.pid if target else None, target.create_time if target else None)
        status, code, reason = "completed", None, None
        started = now_iso()
        try:
            await asyncio.to_thread(self.repo.update_session, sid, status="running", started_at=started)
            info = info.model_copy(update={"status": "running", "started_at": started})
            self.hub.publish(sid, "session_started", info.model_dump(), session_id=sid)
            deadline = time.monotonic() + info.max_session_seconds
            failures = 0
            state = {"seq": 0, "last_t": None}
            while time.monotonic() < deadline:
                try:
                    async with aclosing(self._windows(sampler, info, deadline, state["seq"])) as windows:
                        async for result in windows:
                            failures = 0
                            state["seq"] += 1
                            await self._publish_window(info, result, state, metrics)
                    if time.monotonic() >= deadline - 0.5:
                        break  # the engine stops itself at the deadline
                    raise CaptureError("CAPTURE_FAILED", "Sampler stopped before the session deadline")
                except CaptureError as exc:
                    log.warning("capture failed: %s %s", exc.code, exc.detail or exc.message)
                    self.hub.publish(sid, "error", {"code": exc.code, "message": exc.message}, session_id=sid)
                    if exc.code in RETRYABLE and failures < MAX_RETRIES:
                        failures += 1
                        await asyncio.sleep(2 ** failures)
                        continue  # re-attach for the time that is left
                    status, code, reason = "failed", exc.code, exc.message
                    break
            if status == "completed":
                reason = "Session deadline reached"
        except asyncio.CancelledError:
            reason = "Stopped by user"
        except Exception as exc:  # unexpected: record, never leave the session "running"
            log.exception("session %s crashed", sid)
            status, code, reason = "failed", "INTERNAL_ERROR", "Unexpected internal error"
        finally:
            await asyncio.shield(self._finish(sid, status, code, reason))

    async def _windows(self, sampler: Sampler, info: SessionInfo, deadline: float, seq: int):
        """Yield capture windows until the deadline.

        A real target is attached once and streams a window every `duration_seconds`, so the dashboard
        refreshes on that cadence. The demo provider has no process and captures window by window.
        """
        def config(sequence: int) -> CaptureConfig:
            return CaptureConfig(pid=info.pid, mode=info.mode, duration_seconds=info.duration_seconds,
                                 rate_hz=info.sampling_rate_hz, scenario=info.scenario or "baseline",
                                 sequence=sequence)

        if isinstance(sampler, TachyonSampler):
            async with self._sem:
                remaining = max(info.duration_seconds, deadline - time.monotonic())
                async with aclosing(sampler.stream(config(seq + 1), total_seconds=remaining)) as stream:
                    async for result in stream:
                        yield result
            return
        while time.monotonic() < deadline:
            seq += 1
            yield await sampler.capture(config(seq))

    async def _publish_window(self, info: SessionInfo, result, state: dict, metrics: ProcessMetrics) -> None:
        sid, seq = info.id, state["seq"]
        snap = ProfileSnapshot(
            profile_id=new_id("prof"), session_id=sid, sequence=seq, provider=result.provider,
            synthetic=result.synthetic, pid=info.pid, mode=info.mode, measurement=result.measurement,
            duration_seconds=info.duration_seconds, elapsed_seconds=result.elapsed_seconds,
            requested_sampling_rate_hz=info.sampling_rate_hz, effective_sampling_rate_hz=result.effective_rate_hz,
            total_samples=total_samples(result.stacks), captured_at=result.ended_at, runtime=result.runtime,
            status=result.status, stacks=result.stacks, thread_stacks=result.thread_stacks)
        snap.metrics = metrics.sample()
        snap.diagnostics = result.diagnostics
        now = time.monotonic()
        snap.refresh_gap_seconds = round(now - state["last_t"], 2) if state["last_t"] else None
        state["last_t"] = now
        payload, alerts = await asyncio.to_thread(analyze, snap, info.blocker_threshold_ms)
        await asyncio.to_thread(self.repo.add_profile, snap)
        if alerts:
            await asyncio.to_thread(self.repo.add_alerts, sid, snap.profile_id, alerts)
        # The sampled stacks themselves travel with each window, merged by call path (top 1000).
        live = payload | {"stacks": [s.model_dump() for s in sorted(snap.stacks, key=lambda s: -s.samples)[:1000]]}
        self.hub.publish(sid, "snapshot", live, session_id=sid)
        for alert in alerts:
            self.hub.publish(sid, "alert", alert.model_dump(), session_id=sid)

    async def _finish(self, sid: str, status: str, code: str | None, reason: str | None) -> None:
        try:
            await asyncio.to_thread(self.repo.update_session, sid, status=status, failure_code=code,
                                    failure_reason=reason, ended_at=now_iso())
        finally:
            self._release(sid)
        self.hub.publish(sid, "session_stopped", {"status": status, "failure_code": code, "reason": reason},
                         session_id=sid)

    def _release(self, sid: str) -> None:
        identity = self._session_target.pop(sid, None)
        if identity:
            self._targets.pop(identity, None)
            self._real_active = max(0, self._real_active - 1)
        self._tasks.pop(sid, None)

    # ---- stop / query
    async def stop(self, sid: str, actor: str = "local") -> SessionInfo:
        info = await asyncio.to_thread(self.repo.get_session, sid)
        if info is None:
            raise NotFound("Session")
        task = self._tasks.get(sid)
        if task and not task.done():
            await asyncio.to_thread(self.repo.update_session, sid, status="stopping")
            self.hub.publish(sid, "status", {"status": "stopping"}, session_id=sid)
            task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=15)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            await asyncio.to_thread(self.repo.audit, actor, "session_stop", sid)
        return await asyncio.to_thread(self.repo.get_session, sid) or info

    def is_active(self, sid: str) -> bool:
        return sid in self._tasks

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
