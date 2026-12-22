"""Fixed observer executed inside an authorized Uvicorn worker.

The controller loads this source in an isolated namespace with RouteRecorder.
This module has no network client and accepts no executable input.
"""
import inspect
import json
import os
import sys
import threading
import time
from pathlib import Path


def _write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value), encoding="utf-8")
    for attempt in range(4):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(.02)


def install(directory, pid, startup_deadline, capture_deadline):
    directory = Path(directory)
    stop = directory / "stop"
    status = directory / "status.json"
    if os.getpid() != pid or time.time() >= startup_deadline or stop.exists():
        return
    name = "_tachyonpulse_traffic_session"
    if getattr(sys, name, None):
        _write_json(status, {"state": "failed", "detail": "This worker already has a traffic recording."})
        return

    protocols = ("uvicorn.protocols.http.h11_impl", "uvicorn.protocols.http.httptools_impl",
                 "uvicorn.protocols.http.zttp_impl")
    original_methods = []
    for protocol in protocols:
        cycle = getattr(sys.modules.get(protocol), "RequestResponseCycle", None)
        method = getattr(cycle, "run_asgi", None)
        if inspect.iscoroutinefunction(method) and tuple(inspect.signature(method).parameters) == ("self", "app"):
            original_methods.append((cycle, method))
    if not original_methods or "starlette.routing" not in sys.modules:
        _write_json(status, {"state": "failed", "detail": "This capture supports running Uvicorn workers serving FastAPI or Starlette."})
        return

    recorder = RouteRecorder(None, f"Live traffic · PID {pid}")
    closing = threading.Event()
    patched = []

    def wrap(original):
        async def run_asgi(cycle, app):
            if closing.is_set():
                return await original(cycle, app)

            async def observe(scope, receive, send):
                if closing.is_set():
                    return await app(scope, receive, send)
                return await recorder.record(app, scope, receive, send)

            return await original(cycle, observe)
        return run_asgi

    def detach():
        closing.set()
        for cycle, original, wrapper in patched:
            if cycle.run_asgi is wrapper:
                cycle.run_asgi = original
        if getattr(sys, name, None) == str(directory):
            delattr(sys, name)

    def collect():
        cursor = 0
        sequence = 0

        def flush():
            nonlocal sequence, cursor
            end, data = recorder.snapshot_since(cursor)
            if data["requests"]:
                sequence += 1
                _write_json(directory / f"window-{sequence:04d}.json", data)
                cursor = end

        outcome = {"state": "completed"}
        try:
            _write_json(status, {"state": "running"})
            next_flush = time.monotonic() + 3
            while time.time() < capture_deadline and not stop.exists():
                if time.monotonic() >= next_flush:
                    flush()
                    next_flush = time.monotonic() + 3
                time.sleep(.15)
            closing.set()
            deadline = time.monotonic() + 3
            while recorder.has_active_requests() and time.monotonic() < deadline:
                time.sleep(.05)
            if recorder.has_active_requests():
                outcome["detail"] = "Requests still in flight at the drain deadline are excluded."
            flush()
        except (OSError, ValueError):
            outcome = {"state": "failed", "detail": "The worker could not write its recording snapshots."}
        finally:
            detach()
            recorder.close()
            try:
                _write_json(status, outcome)
            except OSError:
                pass

    setattr(sys, name, str(directory))
    try:
        for cycle, original in original_methods:
            wrapper = wrap(original)
            patched.append((cycle, original, wrapper))
            cycle.run_asgi = wrapper
        threading.Thread(target=collect, daemon=True, name="tachyonpulse-traffic").start()
    except Exception:
        detach()
        _write_json(status, {"state": "failed", "detail": "The worker could not activate the traffic observer."})
