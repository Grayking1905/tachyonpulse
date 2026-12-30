"""Control bounded live request recording through CPython's public attach API."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Settings, interpreter_env
from ..core.process_manager import TargetInfo, still_same_process
from ..errors import Conflict, InvalidRequest, NotFound
from ..reports.application import Recording, save_recording
from ..storage.profile_store import new_id
from ..storage.repositories import Repository

log = logging.getLogger(__name__)
STARTUP_SECONDS = 12
FINAL_STATES = {"completed", "failed"}


def _read_status(path: Path) -> dict:
    """The worker's status file, or {} while it is missing or being replaced.

    On Windows, reading a file at the moment another process replaces it raises PermissionError.
    """
    try:
        return json.loads(path.read_bytes()) if path.exists() else {}
    except PermissionError:
        return {}


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        pass  # still held by the worker; removed on a later round


@dataclass
class TrafficSession:
    id: str
    target: TargetInfo
    directory: Path
    state: str = "attaching"
    detail: str | None = None
    reports: list[dict] = field(default_factory=list)
    task: asyncio.Task | None = None

    def response(self, include_reports=True):
        result = {"id": self.id, "pid": self.target.pid, "creation_time": self.target.create_time,
                  "state": self.state, "detail": self.detail}
        if include_reports:
            result["reports"] = [
                {key: value for key, value in report.items() if key != "endpoints" or index == 0}
                for index, report in enumerate(reversed(self.reports))
            ]
        return result

    def request_stop(self):
        if self.state not in FINAL_STATES:
            (self.directory / "stop").touch()
            self.state = "stopping"


class TrafficMonitor:
    def __init__(self, settings: Settings, repository: Repository):
        self.settings = settings
        self.repository = repository
        self.sessions: dict[str, TrafficSession] = {}

    def start(self, target: TargetInfo, seconds: int, sampler_version: str | None):
        if target.likely_launcher:
            raise InvalidRequest("Select the server worker PID instead of its launcher.")
        version = target.python_version
        if not version or tuple(map(int, version.split(".")[:2])) < (3, 14):
            raise InvalidRequest("Live traffic attachment requires CPython 3.14 or newer with remote debugging enabled.")
        local = ".".join(map(str, sys.version_info[:3]))
        if version == local and hasattr(sys, "remote_exec"):
            python = sys.executable
        elif version == sampler_version:
            python = self.settings.tachyon_python
        else:
            raise InvalidRequest("Configure a local CPython interpreter matching the worker version.")
        active = [session for session in self.sessions.values() if session.state not in FINAL_STATES]
        if any(session.target.identity == target.identity for session in active):
            raise Conflict("TRAFFIC_ACTIVE", "A traffic recording is already active for this worker.")
        if len(active) >= min(2, self.settings.max_concurrent_captures):
            raise Conflict("TRAFFIC_LIMIT", "Stop an active traffic recording before starting another.")
        for key in list(self.sessions)[:-49]:
            if self.sessions[key].state in FINAL_STATES:
                del self.sessions[key]

        directory = Path(tempfile.mkdtemp(prefix="observer-", dir=self.settings.data_dir.resolve()))
        session = TrafficSession(new_id("traffic"), target, directory)
        self.sessions[session.id] = session
        session.task = asyncio.create_task(self._collect(session, python, seconds), name=session.id)
        return session.response()

    def get(self, identifier):
        session = self.sessions.get(identifier)
        if session is None:
            raise NotFound("Traffic recording")
        return session

    async def shutdown(self):
        active = [session for session in self.sessions.values() if session.state not in FINAL_STATES]
        for session in active:
            session.request_stop()
        if active:
            await asyncio.gather(*(session.task for session in active), return_exceptions=True)

    def _write_bootstrap(self, session, startup_deadline, deadline):
        root = Path(__file__).resolve().parent
        recorder = (root.parent / "recorder.py").read_text(encoding="utf-8")
        observer = (root / "traffic_observer.py").read_text(encoding="utf-8")
        args = (str(session.directory), session.target.pid, startup_deadline, deadline)
        code = recorder + "\n" + observer + "\ninstall(*" + repr(args) + ")\n"
        # A debugger script may run in __main__. Give the observer its own globals.
        script = session.directory / "bootstrap.py"
        script.write_text(f"exec(compile({code!r}, 'tachyonpulse-observer', 'exec'), "
                          "{'__name__': 'tachyonpulse_observer'})\n", encoding="utf-8")
        return script

    async def _attach(self, session, python, script):
        if not still_same_process(session.target):
            raise InvalidRequest("The selected PID no longer belongs to the original process.")
        child = await asyncio.create_subprocess_exec(
            python, "-I", "-c", "import sys; sys.remote_exec(int(sys.argv[1]), sys.argv[2])",
            str(session.target.pid), str(script), stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, env=interpreter_env(),
        )
        try:
            _, stderr = await asyncio.wait_for(child.communicate(), timeout=6)
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
        if child.returncode:
            log.info("CPython traffic attach failed for PID %d: %s",
                     session.target.pid, stderr.decode(errors="replace")[-400:])
            raise InvalidRequest("CPython refused attachment. Check worker permissions, build compatibility, and remote debugging settings.")

    def _save_window(self, path):
        if path.stat().st_size > self.repository.store.max_bytes:
            raise InvalidRequest("A traffic snapshot exceeded the local storage limit.")
        data = Recording.model_validate_json(path.read_bytes())
        report = save_recording(self.repository, data, "pid_traffic")
        return {key: report[key] for key in ("id", "created_at", "requests")} | {
            "endpoint_count": len(report["endpoints"]),
            "endpoints": [
                {key: row[key] for key in ("endpoint", "count", "p95", "errors", "level", "leaf", "samples", "functions")}
                for row in report["endpoints"][:200]
            ],
        }

    async def _collect(self, session, python, seconds):
        startup_deadline = time.time() + STARTUP_SECONDS
        deadline = startup_deadline + seconds
        stop_path = session.directory / "stop"
        status_path = session.directory / "status.json"
        script = None
        acknowledged = False
        stopping_at = None
        try:
            if session.state == "stopping":
                session.state = "completed"
                return
            script = self._write_bootstrap(session, startup_deadline, deadline)
            await self._attach(session, python, script)
            saved: set[str] = set()
            while True:
                status = _read_status(status_path)
                if status:
                    acknowledged = True
                for path in sorted(session.directory.glob("window-*.json")):
                    if path.name in saved:
                        _remove(path)
                        continue
                    try:
                        report = await asyncio.to_thread(self._save_window, path)
                    except PermissionError:
                        continue  # Windows: the worker is still replacing this file; read it next round
                    session.reports.append(report)
                    # Transfer committed. Never read a window again, even if removing it fails.
                    saved.add(path.name)
                    _remove(path)
                state = status.get("state")
                if state in FINAL_STATES:
                    session.state, session.detail = state, status.get("detail")
                    return
                if state == "running" and session.state == "attaching":
                    session.state = "running"
                    deadline = time.time() + seconds
                if not still_same_process(session.target):
                    raise InvalidRequest("The worker exited during recording. Previously saved reports are available.")
                now = time.time()
                if session.state == "attaching" and now >= startup_deadline:
                    raise InvalidRequest("The worker did not reach a debugger safe point before the attach deadline.")
                if now >= deadline and session.state == "running":
                    session.request_stop()
                if session.state == "stopping":
                    stopping_at = stopping_at or now
                    if now - stopping_at > 6:
                        if acknowledged:
                            raise InvalidRequest("The worker did not confirm detachment before the deadline.")
                        session.state = "completed"
                        return
                await asyncio.sleep(.5)
        except Exception as exc:
            log.warning("Traffic collection ended for PID %s: %s", session.target.pid, type(exc).__name__)
            session.state = "failed"
            session.detail = exc.message if isinstance(exc, InvalidRequest) else "Could not save or read the worker recording."
        finally:
            try:
                stop_path.touch()
                # A delayed debugger callback still needs its file. Its own startup deadline
                # and stop sentinel prevent it from installing after cancellation.
                if acknowledged and script:
                    script.unlink(missing_ok=True)
            except OSError:
                log.warning("Could not clean up the traffic observer files")
