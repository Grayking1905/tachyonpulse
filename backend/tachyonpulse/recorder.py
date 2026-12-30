"""Opt-in ASGI recorder. One instance per worker. No request bodies, URLs or locals."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path

INTERVAL_MS = 5


class RouteRecorder:
    def __init__(self, app, name="Python service", output=None):
        self.app, self.name, self.output = app, name, output
        self._rows = deque(maxlen=5000)
        self._active = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._seen = 0
        self._templates = {}
        self._inventory = set()
        self._apps = {}
        self._index_routes(app)

    def _index_routes(self, app):
        if app is None or id(app) in self._apps or len(self._apps) >= 32:
            return
        self._apps[id(app)] = app
        for route in getattr(app, "routes", []):
            template = getattr(route, "path", None)
            endpoint = getattr(route, "endpoint", None)
            if isinstance(template, str) and template.startswith("/") and endpoint:
                self._templates.setdefault(id(endpoint), set()).add(template)
                if getattr(route, "include_in_schema", True) is False:
                    continue  # FastAPI docs and other hidden routes are recorded but not expected
                for method in sorted(getattr(route, "methods", None) or []):
                    if method not in ("HEAD", "OPTIONS"):
                        self._inventory.add(f"{method} {template}")

    def _sample(self):
        # A suspended coroutine has no frame in the thread's current caller chain.
        # Only count samples under the exact wrapper frame for this request.
        previous = time.perf_counter()
        while not self._stop.wait(INTERVAL_MS / 1000):
            last, previous = previous, time.perf_counter()
            with self._lock:
                if not self._active:
                    continue
                threads = {v[0] for v in self._active.values()}
                frames = sys._current_frames()
                for thread in threads:
                    frame = frames.get(thread)
                    path = []
                    while frame is not None:
                        if id(frame) in self._active:
                            if path:
                                _, counts, started, weights = self._active[id(frame)]
                                label = tuple(reversed(path))
                                if label in counts or len(counts) < 256:
                                    counts[label] += 1
                                weights[0] += min(50, max(0, previous - max(started, last)) * 1000)
                            break
                        code = frame.f_code
                        if len(path) < 8:
                            path.append(f"{code.co_name} ({os.path.basename(code.co_filename)}:{frame.f_lineno})"[:300])
                        frame = frame.f_back
                    del frame  # Release the sampled request while the thread is idle.
                del frames

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            try:
                return await self.app(scope, receive, send)
            finally:
                if scope["type"] == "lifespan":
                    self.close()
        return await self.record(self.app, scope, receive, send)

    async def record(self, app, scope, receive, send):
        key = id(sys._getframe())
        counts = Counter()
        weights = [0.0]
        with self._lock:
            if not self._thread:
                self._thread = threading.Thread(target=self._sample, daemon=True, name="route-sampler")
                self._thread.start()
            start = time.perf_counter()
            self._active[key] = (threading.get_ident(), counts, start, weights)
        status = None

        async def observe(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            return await app(scope, receive, observe)
        except asyncio.CancelledError:
            if status is None:
                status = 499
            raise
        finally:
            elapsed = (time.perf_counter() - start) * 1000
            with self._lock:
                self._active.pop(key, None)
                try:
                    self._index_routes(scope.get("app"))
                except (AttributeError, TypeError, RuntimeError):
                    pass  # A custom router can still be recorded without its inventory.
                route = getattr(scope.get("route"), "path", None)
                templates = self._templates.get(id(scope.get("endpoint")), set())
                if not route and len(templates) == 1:
                    route = next(iter(templates))
                path = counts.most_common(1)
                self._seen += 1
                if not isinstance(route, str) or not route.startswith("/") or len(route) > 300 or any(
                        char in route for char in "?#\r\n"):
                    route = "/<unresolved>"
                method = scope["method"].upper()
                if not method.isascii() or not method.isalpha() or len(method) > 16:
                    method = "OTHER"
                self._rows.append(dict(method=method, route=route,
                                       status=status if status is not None else 500, ms=round(elapsed, 3),
                                       captured_at=datetime.now(timezone.utc).isoformat(),
                                       samples=sum(counts.values()), sampled_ms=round(min(elapsed, weights[0]), 3),
                                       representative_samples=path[0][1] if path else 0,
                                       stack=list(path[0][0]) if path else []))

    def snapshot(self):
        with self._lock:
            return dict(application=self.name, inventory=sorted(self._inventory)[:2000], requests=list(self._rows),
                        discarded=self._seen - len(self._rows))

    def snapshot_since(self, cursor):
        """Return completed requests since the last successfully saved window."""
        with self._lock:
            pending = self._seen - cursor
            rows = list(self._rows)
            return self._seen, dict(application=self.name, inventory=sorted(self._inventory)[:2000],
                                    requests=rows[max(0, len(rows) - pending):],
                                    discarded=max(0, pending - len(rows)))

    def has_active_requests(self):
        with self._lock:
            return bool(self._active)

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        if self.output:
            Path(self.output).write_text(json.dumps(self.snapshot()), encoding="utf-8")
