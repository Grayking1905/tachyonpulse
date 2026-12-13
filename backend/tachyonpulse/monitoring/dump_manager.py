"""Manual and watchdog-triggered diagnostic snapshots.

CPython 3.15.0a6's `profiling.sampling` has no `dump` subcommand, so a dump is
a short external capture: one all-threads window and one async-all window,
taken sequentially (two observations, not an atomic view). Never pauses the
target (no --blocking).
"""
from __future__ import annotations

import asyncio
import time

from ..analysis.normalizer import aggregate_by_frames, split_label
from ..config import Settings
from ..errors import AppError, CaptureError
from ..models.profile import StackRecord
from ..samplers.base import CaptureConfig
from ..samplers.tachyon import TachyonSampler
from ..storage.repositories import Repository
from ..core.process_manager import TargetInfo

DUMP_WINDOW_SECONDS = 1
DUMP_RATE_HZ = 500
TOP_STACKS = 12


def render_section(title: str, stacks: list[StackRecord]) -> str:
    lines = [f"== {title} =="]
    if not stacks:
        return "\n".join(lines + ["(no samples observed)"])
    by_thread: dict[str, list[StackRecord]] = {}
    for s in stacks:
        by_thread.setdefault(s.thread_id or "n/a", []).append(s)
    for tid, recs in sorted(by_thread.items(), key=lambda kv: -sum(r.samples for r in kv[1])):
        lines.append(f"\n-- thread {tid} ({sum(r.samples for r in recs)} samples)")
        merged = aggregate_by_frames(recs)
        for frames, n in sorted(merged.items(), key=lambda kv: -kv[1])[:TOP_STACKS]:
            lines.append(f"  [{n} samples]")
            for depth, label in enumerate(frames):
                name, loc = split_label(label)
                lines.append(f"  {'  ' * min(depth, 40)}{name}" + (f"  ({loc})" if loc else ""))
    return "\n".join(lines)


class DumpManager:
    def __init__(self, settings: Settings, repo: Repository):
        self.settings, self.repo = settings, repo
        self._busy: set[str] = set()

    async def capture(self, target: TargetInfo, *, reason: str, session_id: str | None = None,
                      runtime_version: str | None = None) -> dict:
        if target.identity in self._busy:
            raise AppError("CAPTURE_BUSY", "A dump is already running for this target", 409)
        self._busy.add(target.identity)
        sections: list[str] = [f"# TachyonPulse dump  pid={target.pid}  reason={reason}",
                               "# method: two sequential short captures (not an atomic view)"]
        errors: list[CaptureError] = []
        got_any = False
        try:
            sampler = TachyonSampler(self.settings, target, runtime_version)
            for mode, title in (("threads", "Python threads (wall clock)"), ("async_all", "Async tasks (all)")):
                try:
                    result = await sampler.capture(CaptureConfig(pid=target.pid, mode=mode,  # type: ignore[arg-type]
                                                                 duration_seconds=DUMP_WINDOW_SECONDS,
                                                                 rate_hz=DUMP_RATE_HZ))
                    got_any = got_any or bool(result.stacks)
                    sections.append(render_section(title, result.stacks))
                except CaptureError as exc:
                    errors.append(exc)
                    sections.append(f"== {title} ==\nFAILED: {exc.code}: {exc.message}")
        finally:
            self._busy.discard(target.identity)

        status = "complete" if got_any and not errors else "partial" if got_any else "failed"
        first = errors[0] if errors else None
        return await asyncio.to_thread(
            self.repo.add_dump, session_id=session_id, pid=target.pid, creation_time=target.create_time,
            reason=reason, mode="threads+async_all", method="short_capture", status=status,
            text="\n\n".join(sections), error_code=first.code if first else None,
            error_message=first.message if first else None)
