"""Manual and watchdog-triggered one-shot dumps: full tracebacks of every thread and asyncio task.

The PID attachment engine (`samplers/tachyon_agent.py dump`) reads the target once from outside with
Tachyon's RemoteUnwinder: every OS thread's complete Python stack, then every asyncio task with its
coroutine stack and the tasks waiting on it. The two reads happen back to back in one process, a few
milliseconds apart. The target is never paused (no `--blocking`).
"""
from __future__ import annotations

import asyncio
import json

from ..config import Settings, interpreter_env
from ..core.process_manager import TargetInfo
from ..errors import AppError, CaptureError
from ..samplers.tachyon import agent_command, classify_failure
from ..storage.repositories import Repository

DUMP_TIMEOUT_SECONDS = 20
_LIMIT = 20 * 1024 * 1024


def _frame_line(f: dict) -> str:
    return f'  File "{f["file"]}", line {f["line"]}, in {f["func"]}'


def render_dump(data: dict, *, reason: str | None = None) -> str:
    """Python-traceback-style text: oldest call first, most recent call last."""
    lines = [f"# TachyonPulse dump  pid={data['pid']}  captured_at={data['captured_at']}"
             + (f"  reason={reason}" if reason else ""),
             f"# engine: Tachyon RemoteUnwinder on Python {data.get('python')}; one read per section, target not paused",
             "", f"== Threads ({len(data['threads'])}) =="]
    for t in data["threads"]:
        status = ", ".join(t.get("status") or []) or "no status flags"
        lines += ["", f"Thread {t['thread_id']} ({status}) - most recent call last:"]
        lines += [_frame_line(f) for f in reversed(t["frames"])] or ["  (no Python frames)"]
    lines += ["", f"== Asyncio tasks ({len(data['tasks'])}) =="]
    if not data["tasks"]:
        lines.append("(no asyncio tasks found)")
    for task in data["tasks"]:
        lines += ["", f"Task {task['name']!r} (id {task['task_id']}, thread {task['thread_id']}) - await chain, "
                      "most recent call last:"]
        for coro in task["coroutine_stack"]:
            lines += [_frame_line(f) for f in reversed(coro)]
        for waiter in task["awaited_by"]:
            lines.append(f"  awaited by task id {waiter['task_id']} at:")
            lines += ["  " + _frame_line(f) for f in reversed(waiter["frames"])]
    if data.get("errors"):
        lines += ["", "== Partial capture ==", *data["errors"]]
    return "\n".join(lines) + "\n"


async def read_dump(python: str, pid: int) -> dict:
    """Run the engine's one-shot dump and return its JSON. Raises CaptureError."""
    try:
        proc = await asyncio.create_subprocess_exec(*agent_command(python, "dump", str(pid)),
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                    limit=_LIMIT, env=interpreter_env())
    except OSError as exc:
        raise CaptureError("SAMPLER_UNAVAILABLE", "Could not start the sampler interpreter", detail=str(exc)) from exc
    try:
        out, err = await asyncio.wait_for(proc.communicate(), DUMP_TIMEOUT_SECONDS)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()  # the engine only
        await proc.wait()
        raise CaptureError("CAPTURE_TIMEOUT", "Dump did not finish in time") from None
    if proc.returncode != 0:
        raise classify_failure(proc.returncode, err.decode(errors="replace")[:8192], proc.returncode != 3)
    try:
        return json.loads(out)
    except ValueError as exc:
        raise CaptureError("PARSE_ERROR", "Dump output could not be parsed", detail=out[:200].decode(errors="replace"))


class DumpManager:
    def __init__(self, settings: Settings, repo: Repository):
        self.settings, self.repo = settings, repo
        self._busy: set[str] = set()

    async def capture(self, target: TargetInfo, *, reason: str, session_id: str | None = None,
                      runtime_version: str | None = None) -> dict:
        if target.identity in self._busy:
            raise AppError("CAPTURE_BUSY", "A dump is already running for this target", 409)
        self._busy.add(target.identity)
        try:
            data = await read_dump(self.settings.tachyon_python, target.pid)
            text = render_dump(data, reason=reason)
            status = "partial" if data.get("errors") else "complete"
            error_code = "PARTIAL_DUMP" if data.get("errors") else None
            error_message = "; ".join(data["errors"])[:500] if data.get("errors") else None
        except CaptureError as exc:
            text, status, error_code, error_message = None, "failed", exc.code, exc.message
        finally:
            self._busy.discard(target.identity)
        return await asyncio.to_thread(
            self.repo.add_dump, session_id=session_id, pid=target.pid, creation_time=target.create_time,
            reason=reason, mode="threads+tasks", method="tachyon_dump", status=status, text=text,
            error_code=error_code, error_message=error_message)
