"""Independent health watchdog.

Runs in the control plane (never inside the target's event loop), probes an
authorized loopback HTTP endpoint, and requests a diagnostic dump after N
consecutive failures, subject to a cooldown (no dump storms).
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from urllib.parse import urlparse

import httpx

from ..core.process_manager import TargetInfo, resolve_target
from ..errors import AppError, InvalidRequest
from ..storage.repositories import Repository
from ..streaming.websocket_manager import EVENTS_CHANNEL, Hub
from .dump_manager import DumpManager

log = logging.getLogger("tachyonpulse.watchdog")
_LOOPBACK_NAMES = {"localhost"}


def validate_health_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise InvalidRequest("Health URL must be http(s)")
    host = parsed.hostname
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host.lower() in _LOOPBACK_NAMES
    if not loopback:
        raise InvalidRequest("Health URL must point at this machine (loopback only)")
    if parsed.username or parsed.password:
        raise InvalidRequest("Credentials in the URL are not allowed")
    try:
        parsed.port  # raises ValueError for a non-numeric or out-of-range port
    except ValueError:
        raise InvalidRequest("Health URL has an invalid port") from None
    return url


class HealthWatchdog:
    def __init__(self, repo: Repository, dumps: DumpManager, hub: Hub, settings, sampler_version):
        self.repo, self.dumps, self.hub, self.settings = repo, dumps, hub, settings
        self._sampler_version = sampler_version  # callable -> str | None
        self._tasks: dict[str, asyncio.Task] = {}
        self.state: dict[str, dict] = {}

    def start(self, hid: str, cfg: dict) -> None:
        self.state[hid] = {"consecutive_failures": 0, "last_ok": None, "last_error": None, "last_dump_id": None,
                           "cooldown_until": 0.0, "healthy": None}
        try:
            # Targets saved before validation got stricter are checked again on resume.
            validate_health_url(cfg["url"])
        except InvalidRequest as exc:
            log.warning("watchdog %s not started: %s", hid, exc.message)
            self.state[hid]["last_error"] = exc.message
            return
        self._tasks[hid] = asyncio.create_task(self._loop(hid, cfg), name=f"watchdog-{hid}")

    def stop(self, hid: str) -> None:
        task = self._tasks.pop(hid, None)
        if task:
            task.cancel()
        self.state.pop(hid, None)

    async def shutdown(self) -> None:
        for hid in list(self._tasks):
            self.stop(hid)

    async def _loop(self, hid: str, cfg: dict) -> None:
        st = self.state[hid]
        timeout = cfg["timeout_ms"] / 1000
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            while True:
                # A watchdog must outlive any single bad probe: an escaped exception would end
                # this task silently and the target would no longer be watched.
                try:
                    timed_out = False
                    try:
                        resp = await client.get(cfg["url"])
                        ok = resp.status_code < 500
                        err = None if ok else f"HTTP {resp.status_code}"
                    except httpx.TimeoutException as exc:
                        ok, err, timed_out = False, f"timed out after {cfg['timeout_ms']} ms ({type(exc).__name__})", True
                    except Exception as exc:  # any failed probe counts as unhealthy
                        ok, err = False, type(exc).__name__
                    if ok:
                        st.update(consecutive_failures=0, last_ok=time.time(), healthy=True, last_error=None)
                    else:
                        st.update(consecutive_failures=st["consecutive_failures"] + 1, healthy=False,
                                  last_error=err)
                        # A timeout means the service may be hung right now: dump at once, while the
                        # stacks still show why. Other failures (5xx, refused) need N in a row.
                        due = (timed_out and cfg.get("dump_on_timeout", True)) or \
                            st["consecutive_failures"] >= cfg["failure_threshold"]
                        if due and time.monotonic() >= st["cooldown_until"]:
                            st["cooldown_until"] = time.monotonic() + cfg["cooldown_seconds"]
                            await self._trigger(hid, cfg, err or "unhealthy")
                except Exception:
                    log.exception("watchdog %s iteration failed", hid)
                await asyncio.sleep(cfg["interval_seconds"])

    async def _trigger(self, hid: str, cfg: dict, error: str) -> None:
        reason = f"watchdog: health check failed {self.state[hid]['consecutive_failures']}x ({error})"
        try:
            target: TargetInfo = await resolve_target(cfg["pid"], cfg["creation_time"], self.settings,
                                                      self._sampler_version())
            dump = await self.dumps.capture(target, reason=reason, runtime_version=self._sampler_version())
            self.state[hid]["last_dump_id"] = dump.get("id")
            await asyncio.to_thread(self.repo.audit, "watchdog", "dump", str(cfg["pid"]), reason)
            self.hub.publish(EVENTS_CHANNEL, "dump", {"dump": dump, "health_target_id": hid})
        except AppError as exc:
            log.warning("watchdog dump failed: %s %s", exc.code, exc.detail or exc.message)
            self.hub.publish(EVENTS_CHANNEL, "error", {"code": exc.code, "message": exc.message,
                                                       "health_target_id": hid})
        except Exception:
            log.exception("watchdog dump crashed")
            self.hub.publish(EVENTS_CHANNEL, "error", {"code": "INTERNAL_ERROR",
                                                       "message": "Watchdog could not capture a dump",
                                                       "health_target_id": hid})
