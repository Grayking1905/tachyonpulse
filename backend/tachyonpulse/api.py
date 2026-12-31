"""FastAPI control plane: REST + WebSocket."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from . import __version__
from .analysis.differential import diff_profiles
from .analysis.merge import merge_windows
from .analysis.pipeline import analyze
from .config import Settings
from .core.process_manager import _current_user, list_python_processes, resolve_target
from .core.runtime_validator import inspect_sampler, require_sampler
from .core.session_manager import SessionManager
from .errors import AppError, Conflict, InvalidRequest, NotFound
from .analysis.normalizer import ParseError, parse_folded_stacks, to_folded, total_samples
from .models.profile import CaptureMode, ProfileSnapshot
from .models.session import SessionCreate, SessionInfo
from .samplers.base import measurement_for
from .monitoring.dump_manager import DumpManager
from .monitoring.health_watchdog import HealthWatchdog, validate_health_url
from .monitoring.system_metrics import ProcessMetrics
from .monitoring import pid_http
from .monitoring.traffic import TrafficMonitor
from .reports.html_exporter import render_html
from .reports.json_exporter import render_json
from .reports.application import Recording, demo, save_recording, render_application
from .security.authentication import check_authorization_header, token_valid
from .storage.database import Database
from .storage.profile_store import ProfileStore, new_id, valid_id
from .storage.repositories import Repository, now_iso
from .streaming.websocket_manager import EVENTS_CHANNEL, Hub

log = logging.getLogger("tachyonpulse.api")
HEARTBEAT_SECONDS = 15


@dataclass
class AppState:
    settings: Settings
    db: Database
    repo: Repository
    hub: Hub
    sessions: SessionManager
    dumps: DumpManager
    watchdog: HealthWatchdog
    traffic: TrafficMonitor


class DiffRequest(BaseModel):
    baseline_profile_id: str
    current_profile_id: str


class DumpRequest(BaseModel):
    pid: int = Field(gt=0)
    target_create_time: float | None = None
    session_id: str | None = None
    reason: str = Field(default="manual", max_length=120)


class HealthTargetCreate(BaseModel):
    pid: int = Field(gt=0)
    target_create_time: float | None = None
    url: str
    interval_seconds: float = Field(default=2, ge=0.5, le=300)
    timeout_ms: int = Field(default=500, ge=50, le=10000)
    failure_threshold: int = Field(default=2, ge=1, le=20)
    cooldown_seconds: int = Field(default=60, ge=5, le=3600)


class ReportCreate(BaseModel):
    profile_id: str
    format: Literal["html", "json"] = "html"


class ApplicationReport(BaseModel):
    source: Literal["example", "import"]
    recording: Recording | None = None


class PIDProbe(BaseModel):
    creation_time: float = Field(gt=0, allow_inf_nan=False)
    schema_path: str = Field(default="/openapi.json", max_length=300)
    port: int | None = Field(default=None, ge=1, le=65535)
    paths: list[str] = Field(default_factory=list, max_length=8)


class TrafficStart(BaseModel):
    creation_time: float = Field(gt=0, allow_inf_nan=False)
    duration_seconds: int = Field(default=60, ge=10, le=180)


class ProfileImport(BaseModel):
    """A folded-stack profile from elsewhere, for example `attach --collapsed` output for Commit A."""
    name: str = Field(min_length=1, max_length=80)
    folded: str = Field(min_length=1)
    mode: CaptureMode = "cpu"
    rate_hz: int = Field(default=1000, ge=1, le=20000)
    duration_seconds: float = Field(default=10, gt=0, le=86400)


class SaveProfile(BaseModel):
    name: str | None = Field(default=None, max_length=80)


class CleanupRequest(BaseModel):
    # None uses TACHYONPULSE_RETENTION_DAYS.
    older_than_days: int | None = Field(default=None, ge=1, le=3650)


CLEANUP_INTERVAL_SECONDS = 3600
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_UI_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
               "Content-Security-Policy": "frame-ancestors 'none'"}


def origin_allowed(settings: Settings, origin: str | None, host_header: str | None, scheme: str = "http") -> bool:
    """A browser origin may call the API if it is listed, or if it is this server itself on a loopback name.

    The loopback-name rule keeps the built dashboard (served from this API) working without listing its port,
    while a DNS-rebinding page (Host: evil.example) is still refused.
    """
    if not origin or origin in settings.cors_origins:
        return True
    if not host_header:
        return False
    try:
        hostname = urlsplit(f"//{host_header}").hostname
    except ValueError:
        return False
    return hostname in _LOOPBACK_HOSTS and origin == f"{scheme}://{host_header}"


def run_cleanup(repo: Repository, days: int, actor: str) -> dict[str, int]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    counts = repo.cleanup(cutoff)
    if any(counts.values()):
        log.info("cleanup older than %d days: %s", days, counts)
        repo.audit(actor, "cleanup", f"{days}d", json.dumps(counts))
    return counts


async def _retention_loop(repo: Repository, days: int) -> None:
    while True:
        try:
            await asyncio.to_thread(run_cleanup, repo, days, "retention")
        except Exception:  # keep trying next hour; never take the control plane down
            log.exception("scheduled cleanup failed")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


class LoadResult(BaseModel):
    requests: int = Field(gt=0, le=1_000_000_000)
    elapsed_seconds: float = Field(gt=0.001, le=86400)
    latency_p99_ms: float = Field(ge=0, le=86_400_000)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.data_dir / "tachyonpulse.sqlite3")
        store = ProfileStore(settings.data_dir, settings.max_artifact_bytes)
        repo = Repository(db, store, max_dumps=settings.max_dumps)
        stale = repo.fail_stale_sessions()
        if stale:
            log.warning("marked %d stale sessions as failed", stale)
        hub = Hub(settings.client_queue_size)
        sessions = SessionManager(settings, repo, hub)
        dumps = DumpManager(settings, repo)
        watchdog = HealthWatchdog(repo, dumps, hub, settings,
                                  lambda: sessions.runtime.version if sessions.runtime else None)
        traffic = TrafficMonitor(settings, repo)
        state = AppState(settings, db, repo, hub, sessions, dumps, watchdog, traffic)
        app.state.tp = state
        sessions.runtime = await inspect_sampler(settings.tachyon_python)
        for row in repo.list_health_targets():  # resume persisted watchdogs
            watchdog.start(row["id"], {"pid": row["pid"], "creation_time": row["creation_time"],
                                       "url": row["url"], "interval_seconds": row["interval_seconds"],
                                       "timeout_ms": row["timeout_ms"],
                                       "failure_threshold": row["failure_threshold"],
                                       "cooldown_seconds": row["cooldown_seconds"]})
        retention = None
        if settings.retention_days > 0:
            retention = asyncio.create_task(_retention_loop(repo, settings.retention_days), name="retention")
        yield
        if retention:
            retention.cancel()
            with suppress(asyncio.CancelledError):
                await retention
        await sessions.shutdown()
        await watchdog.shutdown()
        await traffic.shutdown()
        db.close()

    app = FastAPI(title="TachyonPulse", version=__version__, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_credentials=False,
                       allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"])

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        if exc.detail:
            log.warning("%s: %s", exc.code, exc.detail)
        return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)

    def st(request: Request) -> AppState:
        return request.app.state.tp

    def auth(request: Request, authorization: str | None = Header(default=None)) -> AppState:
        state = st(request)
        check_authorization_header(state.settings, authorization)
        return state

    # ------------------------------------------------------------- health / info
    @app.get("/api/health")
    async def health(request: Request):
        state = st(request)
        runtime = state.sessions.runtime
        return {"status": "ok", "version": __version__, "auth_required": bool(state.settings.token),
                "sampler": runtime.to_dict() if runtime else None,
                "bind": f"{state.settings.host}:{state.settings.port}"}

    @app.get("/api/settings")
    async def get_settings(state: AppState = Depends(auth)):
        s = state.settings
        return {"max_concurrent_captures": s.max_concurrent_captures, "max_session_seconds": s.max_session_seconds,
                "max_artifact_bytes": s.max_artifact_bytes, "max_dumps": s.max_dumps,
                "rate_limits_hz": [100, 5000], "capture_window_seconds": [1, 60],
                "tachyon_python": s.tachyon_python, "allow_other_users": s.allow_other_users,
                "retention_days": s.retention_days,
                "auth_required": bool(s.token), "defaults": {"mode": "async", "rate_hz": 1000,
                "window_seconds": 2, "blocker_threshold_ms": 20}}

    @app.get("/api/processes")
    async def processes(state: AppState = Depends(auth)):
        runtime = state.sessions.runtime
        return {"sampler": runtime.to_dict() if runtime else None,
                "processes": await list_python_processes(state.settings, runtime.version if runtime else None)}

    # ------------------------------------------------------------------ sessions
    @app.post("/api/sessions", status_code=201)
    async def create_session(req: SessionCreate, state: AppState = Depends(auth)) -> SessionInfo:
        return await state.sessions.create(req)

    @app.get("/api/sessions")
    async def list_sessions(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                            state: AppState = Depends(auth)):
        return {"sessions": [s.model_dump() for s in await asyncio.to_thread(state.repo.list_sessions, limit, offset)]}

    @app.get("/api/sessions/{session_id}")
    async def get_session(session_id: str, state: AppState = Depends(auth)) -> SessionInfo:
        info = await asyncio.to_thread(state.repo.get_session, session_id)
        if info is None:
            raise NotFound("Session")
        return info

    @app.delete("/api/sessions/{session_id}", status_code=204)
    async def delete_session(session_id: str, state: AppState = Depends(auth)):
        if state.sessions.is_active(session_id):
            raise Conflict("SESSION_ACTIVE", "Stop the session before deleting it")
        if not valid_id(session_id) or not await asyncio.to_thread(state.repo.delete_session, session_id):
            raise NotFound("Session")
        state.hub.close_channel(session_id)
        await asyncio.to_thread(state.repo.audit, "local", "session_delete", session_id)

    @app.post("/api/sessions/{session_id}/stop")
    async def stop_session(session_id: str, state: AppState = Depends(auth)) -> SessionInfo:
        return await state.sessions.stop(session_id)

    @app.get("/api/sessions/{session_id}/profiles")
    async def session_profiles(session_id: str, limit: int = Query(100, ge=1, le=500),
                               state: AppState = Depends(auth)):
        if await asyncio.to_thread(state.repo.get_session, session_id) is None:
            raise NotFound("Session")
        return {"profiles": await asyncio.to_thread(state.repo.list_profiles, session_id, limit)}

    @app.get("/api/sessions/{session_id}/alerts")
    async def session_alerts(session_id: str, state: AppState = Depends(auth)):
        if await asyncio.to_thread(state.repo.get_session, session_id) is None:
            raise NotFound("Session")
        return {"alerts": await asyncio.to_thread(state.repo.list_alerts, session_id)}

    @app.get("/api/alerts")
    async def all_alerts(limit: int = Query(200, ge=1, le=1000), state: AppState = Depends(auth)):
        rows = await asyncio.to_thread(
            state.db.query, "SELECT * FROM alerts ORDER BY created_at DESC LIMIT ?", (limit,))
        for r in rows:
            r["stack"] = json.loads(r.pop("stack_json"))
        return {"alerts": rows}

    @app.post("/api/sessions/{session_id}/load", status_code=201)
    def record_load(session_id: str, result: LoadResult, state: AppState = Depends(auth)):
        info = state.repo.get_session(session_id)
        if not info:
            raise NotFound("Session")
        if info.synthetic or info.status != "completed":
            raise Conflict("INVALID_SESSION", "Select a completed real capture")
        state.db.execute(
            "INSERT INTO load_results VALUES (?,?,?,?,?) ON CONFLICT(session_id) DO NOTHING",
            (session_id, result.requests, result.elapsed_seconds, result.latency_p99_ms, now_iso()))
        row = state.db.one("SELECT * FROM load_results WHERE session_id=?", (session_id,))
        if not row or any(row[k] != v for k, v in result.model_dump().items()):
            raise Conflict("LOAD_EXISTS", "This session already has a load result")
        return row

    @app.get("/api/history")
    def history(limit: int = Query(25, ge=1, le=100), state: AppState = Depends(auth)):
        rows = state.db.query("""
            SELECT s.id, s.label, s.pid, s.status, s.mode, s.synthetic, p.id AS profile_id,
                   p.captured_at, p.total_samples, p.sequence, l.requests, l.latency_p99_ms,
                   round(l.requests / l.elapsed_seconds, 1) AS throughput_rps,
                   (SELECT count(*) FROM alerts a WHERE a.session_id=s.id) AS alert_count
            FROM sessions s JOIN profiles p ON p.session_id=s.id
            LEFT JOIN load_results l ON l.session_id=s.id
            WHERE p.sequence=(SELECT max(sequence) FROM profiles WHERE session_id=s.id)
            ORDER BY p.captured_at DESC LIMIT ?""", (limit,))
        return {"sessions": rows}

    @app.get("/api/sessions/{session_id}/metrics")
    async def session_metrics(session_id: str, state: AppState = Depends(auth)):
        info = await asyncio.to_thread(state.repo.get_session, session_id)
        if info is None:
            raise NotFound("Session")
        return ProcessMetrics(info.pid, None).sample() if state.sessions.is_active(session_id) else \
            ProcessMetrics(None, None).sample()

    # ------------------------------------------------------------------ profiles
    @app.get("/api/profiles/saved")
    async def saved_profiles(state: AppState = Depends(auth)):
        return {"profiles": await asyncio.to_thread(state.repo.list_saved_profiles)}

    async def _load(state: AppState, profile_id: str):
        if not valid_id(profile_id):
            raise NotFound("Profile")
        snap = await asyncio.to_thread(state.repo.get_profile, profile_id)
        if snap is None:
            raise NotFound("Profile")
        return snap

    async def _threshold(state: AppState, session_id: str) -> float:
        info = await asyncio.to_thread(state.repo.get_session, session_id)
        return info.blocker_threshold_ms if info else 20.0

    @app.get("/api/profiles/{profile_id}")
    async def get_profile(profile_id: str, state: AppState = Depends(auth)):
        return await _load(state, profile_id)

    @app.get("/api/profiles/{profile_id}/folded", response_class=PlainTextResponse)
    async def profile_folded(profile_id: str, state: AppState = Depends(auth)):
        snap = await _load(state, profile_id)
        return PlainTextResponse(await asyncio.to_thread(to_folded, snap.stacks),
                                 headers={"Content-Disposition": f'inline; filename="{profile_id}.collapsed"'})

    @app.post("/api/profiles/import", status_code=201)
    async def import_profile(req: ProfileImport, state: AppState = Depends(auth)):
        if len(req.folded.encode()) > state.settings.max_artifact_bytes:
            raise InvalidRequest("Profile exceeds the size limit")
        try:
            stacks = await asyncio.to_thread(parse_folded_stacks, req.folded)
        except ParseError as exc:
            raise InvalidRequest(f"Not a folded-stack profile: {exc}") from None
        if not stacks:
            raise InvalidRequest("The profile has no samples")
        created = now_iso()
        info = SessionInfo(id=new_id("sess"), provider="import", synthetic=False, pid=None, mode=req.mode,
                           duration_seconds=max(1, round(req.duration_seconds)), sampling_rate_hz=req.rate_hz,
                           blocker_threshold_ms=20, max_session_seconds=max(2, round(req.duration_seconds)),
                           status="completed", created_at=created, started_at=created, ended_at=created,
                           label=req.name)
        snap = ProfileSnapshot(profile_id=new_id("prof"), session_id=info.id, sequence=1, provider="import",
                               mode=req.mode, measurement=measurement_for(req.mode),
                               duration_seconds=req.duration_seconds, elapsed_seconds=req.duration_seconds,
                               requested_sampling_rate_hz=req.rate_hz, total_samples=total_samples(stacks),
                               captured_at=created, runtime=None, stacks=stacks,
                               diagnostics=[f"Imported profile '{req.name}'."])

        def store():
            state.repo.create_session(info, None)
            state.repo.add_profile(snap)
            state.repo.pin_profile(snap.profile_id, req.name)
            state.repo.audit("local", "profile_import", snap.profile_id, req.name)

        await asyncio.to_thread(store)
        return {"profile_id": snap.profile_id, "session_id": info.id, "name": req.name,
                "total_samples": snap.total_samples}

    @app.post("/api/sessions/{session_id}/merge", status_code=201)
    async def merge_session(session_id: str, state: AppState = Depends(auth)):
        """Whole-session flame graph: add up every stored window into one saved profile in a new session.

        Stored as its own profile so the Live, Async and Thread views, Differential, reports and folded export
        all work on it unchanged. A running session merges the windows captured so far.
        """
        src = await asyncio.to_thread(state.repo.get_session, session_id) if valid_id(session_id) else None
        if src is None:
            raise NotFound("Session")

        def build():
            rows = state.repo.list_profiles(session_id, 500)
            snaps = [s for s in (state.repo.get_profile(r["id"]) for r in rows) if s is not None]
            merged = merge_windows(snaps)  # raises on an empty list, so snaps[0] exists below
            return merged, snaps[0]

        merged, first = await asyncio.to_thread(build)
        created = now_iso()
        source = src.label or (f"PID {src.pid}" if src.pid else src.scenario or src.provider)
        name = f"Whole session · {source}"[:80]
        window = merged.elapsed_seconds or merged.duration_seconds
        info = SessionInfo(id=new_id("sess"), provider="merge", synthetic=src.synthetic, pid=src.pid, mode=src.mode,
                           duration_seconds=max(1, round(window)), sampling_rate_hz=src.sampling_rate_hz,
                           blocker_threshold_ms=src.blocker_threshold_ms, max_session_seconds=max(2, round(window)),
                           status="completed", created_at=created, started_at=src.started_at or src.created_at,
                           ended_at=src.ended_at or created, label=name, scenario=src.scenario)
        notes = [f"Whole session {src.id}: {merged.windows} window(s), #{merged.first_sequence} to "
                 f"#{merged.last_sequence}, added together.",
                 "Counts are summed over all windows. A blocker estimate here is a session total, "
                 "not one continuous block."]
        if src.sequence > merged.windows:
            notes.append(f"{src.sequence - merged.windows} window(s) were already pruned or deleted and are not included.")
        if state.sessions.is_active(session_id):
            notes.append("The session was still running: later windows are not included.")
        snap = ProfileSnapshot(profile_id=new_id("prof"), session_id=info.id, sequence=1, provider=first.provider,
                               synthetic=src.synthetic, pid=src.pid, mode=first.mode, measurement=first.measurement,
                               duration_seconds=merged.duration_seconds, elapsed_seconds=merged.elapsed_seconds,
                               requested_sampling_rate_hz=first.requested_sampling_rate_hz,
                               effective_sampling_rate_hz=merged.effective_sampling_rate_hz,
                               total_samples=total_samples(merged.stacks), captured_at=created, runtime=first.runtime,
                               status=merged.status, stacks=merged.stacks, thread_stacks=merged.thread_stacks,
                               diagnostics=notes)

        def store():
            state.repo.create_session(info, None)
            state.repo.add_profile(snap)
            state.repo.pin_profile(snap.profile_id, name)
            state.repo.audit("local", "session_merge", snap.profile_id, src.id)

        await asyncio.to_thread(store)
        return {"profile_id": snap.profile_id, "session_id": info.id, "name": name, "windows": merged.windows,
                "total_samples": snap.total_samples}

    @app.delete("/api/profiles/{profile_id}", status_code=204)
    async def delete_profile(profile_id: str, state: AppState = Depends(auth)):
        if not valid_id(profile_id) or not await asyncio.to_thread(state.repo.delete_profile, profile_id):
            raise NotFound("Profile")
        await asyncio.to_thread(state.repo.audit, "local", "profile_delete", profile_id)

    @app.get("/api/profiles/{profile_id}/analysis")
    async def profile_analysis(profile_id: str, state: AppState = Depends(auth)):
        snap = await _load(state, profile_id)
        payload, _ = await asyncio.to_thread(analyze, snap, await _threshold(state, snap.session_id))
        return payload

    @app.post("/api/profiles/{profile_id}/save")
    async def save_profile(profile_id: str, body: SaveProfile, state: AppState = Depends(auth)):
        if not valid_id(profile_id) or not await asyncio.to_thread(state.repo.pin_profile, profile_id, body.name):
            raise NotFound("Profile")
        await asyncio.to_thread(state.repo.audit, "local", "profile_save", profile_id, body.name)
        return {"profile_id": profile_id, "pinned": True, "name": body.name}

    @app.post("/api/diff")
    async def diff(req: DiffRequest, state: AppState = Depends(auth)):
        base = await _load(state, req.baseline_profile_id)
        cur = await _load(state, req.current_profile_id)
        return await asyncio.to_thread(diff_profiles, base, cur)

    # --------------------------------------------------------------------- dumps
    async def _do_dump(state: AppState, req: DumpRequest, actor: str = "local"):
        runtime = await require_sampler(state.settings.tachyon_python)
        target = await resolve_target(req.pid, req.target_create_time, state.settings, runtime.version)
        dump = await state.dumps.capture(target, reason=req.reason, session_id=req.session_id,
                                         runtime_version=runtime.version)
        await asyncio.to_thread(state.repo.audit, actor, "dump", str(req.pid), req.reason)
        state.hub.publish(EVENTS_CHANNEL, "dump", {"dump": dump})
        return dump

    @app.post("/api/dumps", status_code=201)
    async def create_dump(req: DumpRequest, state: AppState = Depends(auth)):
        return await _do_dump(state, req)

    @app.post("/api/sessions/{session_id}/dump", status_code=201)
    async def session_dump(session_id: str, state: AppState = Depends(auth)):
        info = await asyncio.to_thread(state.repo.get_session, session_id)
        if info is None:
            raise NotFound("Session")
        if info.pid is None:
            raise Conflict("SYNTHETIC_SESSION", "Demo sessions have no process to dump")
        return await _do_dump(state, DumpRequest(pid=info.pid, session_id=session_id, reason="manual (session)"))

    @app.get("/api/dumps")
    async def list_dumps(state: AppState = Depends(auth)):
        return {"dumps": await asyncio.to_thread(state.repo.list_dumps)}

    @app.get("/api/dumps/{dump_id}")
    async def get_dump(dump_id: str, state: AppState = Depends(auth)):
        row = await asyncio.to_thread(state.repo.get_dump, dump_id) if valid_id(dump_id) else None
        if row is None:
            raise NotFound("Dump")
        return row

    @app.delete("/api/dumps/{dump_id}", status_code=204)
    async def delete_dump(dump_id: str, state: AppState = Depends(auth)):
        if not valid_id(dump_id) or not await asyncio.to_thread(state.repo.delete_dump, dump_id):
            raise NotFound("Dump")
        await asyncio.to_thread(state.repo.audit, "local", "dump_delete", dump_id)

    # ------------------------------------------------------------ health targets
    @app.post("/api/health-targets", status_code=201)
    async def add_health_target(req: HealthTargetCreate, state: AppState = Depends(auth)):
        validate_health_url(req.url)
        runtime = await require_sampler(state.settings.tachyon_python)
        target = await resolve_target(req.pid, req.target_create_time, state.settings, runtime.version)
        cfg = {"pid": target.pid, "creation_time": target.create_time, "url": req.url,
               "interval_seconds": req.interval_seconds, "timeout_ms": req.timeout_ms,
               "failure_threshold": req.failure_threshold, "cooldown_seconds": req.cooldown_seconds}
        hid = await asyncio.to_thread(state.repo.add_health_target, **cfg)
        state.watchdog.start(hid, cfg)
        await asyncio.to_thread(state.repo.audit, "local", "health_target_add", hid, req.url)
        return {"id": hid, **cfg}

    @app.get("/api/health-targets")
    async def list_health_targets(state: AppState = Depends(auth)):
        rows = await asyncio.to_thread(state.repo.list_health_targets)
        return {"health_targets": [{**r, "state": state.watchdog.state.get(r["id"])} for r in rows]}

    @app.delete("/api/health-targets/{hid}", status_code=204)
    async def delete_health_target(hid: str, state: AppState = Depends(auth)):
        state.watchdog.stop(hid)
        if not valid_id(hid) or not await asyncio.to_thread(state.repo.delete_health_target, hid):
            raise NotFound("Health target")

    # ------------------------------------------------------------------- reports
    example_lock = asyncio.Lock()
    probing: set[str] = set()

    def traffic_auth(request: Request, state: AppState = Depends(auth)):
        origin = request.headers.get("origin")
        if (not request.client or request.client.host not in {"127.0.0.1", "::1"}
                or request.url.hostname not in _LOOPBACK_HOSTS
                or not origin_allowed(state.settings, origin, request.headers.get("host"), request.url.scheme)):
            raise AppError("TRAFFIC_LOCAL_ONLY", "Traffic attachment is available from the local dashboard.", 403)
        return state

    @app.post("/api/processes/{pid}/traffic", status_code=202)
    async def start_traffic(pid: int, req: TrafficStart, state: AppState = Depends(traffic_auth)):
        target = await resolve_target(pid, req.creation_time, state.settings, None)
        if not target.username or target.username != await asyncio.to_thread(_current_user):
            raise AppError("ATTACH_DENIED", "Traffic attachment requires a worker owned by the current user.", 403)
        if not await asyncio.to_thread(pid_http.sockets, target):
            raise InvalidRequest("Select the Python worker that owns the local HTTP listener.")
        runtime = state.sessions.runtime
        return state.traffic.start(target, req.duration_seconds, runtime.version if runtime else None)

    @app.get("/api/traffic")
    async def list_traffic(state: AppState = Depends(traffic_auth)):
        return {"recordings": [item.response(include_reports=False) for item in reversed(state.traffic.sessions.values())]}

    @app.get("/api/traffic/{identifier}")
    async def get_traffic(identifier: str, state: AppState = Depends(traffic_auth)):
        return state.traffic.get(identifier).response()

    @app.post("/api/traffic/{identifier}/stop")
    async def stop_traffic(identifier: str, state: AppState = Depends(traffic_auth)):
        session = state.traffic.get(identifier)
        session.request_stop()
        return session.response()

    @app.post("/api/processes/{pid}/routes")
    async def discover_pid_routes(pid: int, req: PIDProbe, state: AppState = Depends(auth)):
        runtime = state.sessions.runtime
        target = await resolve_target(pid, req.creation_time, state.settings, runtime.version if runtime else None)
        ports = await asyncio.to_thread(pid_http.sockets, target)
        if not ports:
            raise InvalidRequest("This PID has no visible loopback listener. Select the server worker PID.")
        candidates = [req.port] if req.port else ports[:4]
        async with pid_http.client() as http:
            for port in candidates:
                try:
                    catalog = await pid_http.read_catalog(http, target, port, req.schema_path)
                    return {**catalog, "ports": ports}
                except InvalidRequest:
                    if req.port:
                        raise
        raise InvalidRequest(f"No OpenAPI document found on ports {ports[:4]}. Enter the server port and schema path if customized.")

    @app.post("/api/processes/{pid}/probe", status_code=201)
    async def probe_pid_routes(pid: int, req: PIDProbe, state: AppState = Depends(auth)):
        if not req.port or not req.paths or any(not pid_http.local_path(path) for path in req.paths):
            raise InvalidRequest("Select a port and up to eight probe routes.")
        target = await resolve_target(pid, req.creation_time, state.settings, None)
        if target.identity in probing:
            raise Conflict("PROBE_ACTIVE", "A probe is already running for this process.")
        probing.add(target.identity)
        try:
            recording = await pid_http.capture(target, req.port, req.schema_path, req.paths)
            return await asyncio.to_thread(save_recording, state.repo, recording, "pid_probe")
        finally:
            probing.discard(target.identity)

    @app.post("/api/reports", status_code=201)
    async def create_report(req: ReportCreate | ApplicationReport, state: AppState = Depends(auth)):
        if isinstance(req, ApplicationReport):
            if req.source == "example":
                if example_lock.locked():
                    raise Conflict("EXAMPLE_ACTIVE", "An example is already running")
                async with example_lock:
                    recording = await demo(state.settings.tachyon_python)
            else:
                recording = req.recording
                if recording is None:
                    raise InvalidRequest("Choose a recording")
            return await asyncio.to_thread(save_recording, state.repo, recording, req.source)
        snap = await _load(state, req.profile_id)
        payload, _ = await asyncio.to_thread(analyze, snap, await _threshold(state, snap.session_id))
        rid = new_id("rept")
        if req.format == "html":
            data, suffix = render_html(payload).encode(), ".html"
        else:
            data, suffix = render_json(snap, payload).encode(), ".json"
        path = await asyncio.to_thread(state.repo.store.save_report, rid, data, suffix)
        await asyncio.to_thread(state.repo.add_report, rid, snap.session_id, snap.profile_id, req.format, path)
        await asyncio.to_thread(state.repo.audit, "local", "report_export", rid, req.format)
        return {"id": rid, "format": req.format, "download_url": f"/api/reports/{rid}"}

    @app.get("/api/reports")
    def list_reports(kind: Literal["profiles","applications"] = "profiles", state: AppState = Depends(auth)):
        if kind == "applications":
            return {"reports": state.db.query("""
                SELECT r.id, r.created_at, e.application, count(*) AS endpoints,
                       sum(e.requests) AS requests, sum(e.server_errors) AS errors
                FROM reports r JOIN endpoint_snapshots e ON r.id=e.report_id
                GROUP BY r.id, r.created_at, e.application ORDER BY r.created_at DESC LIMIT 200""")}
        return {"reports": state.db.query("SELECT * FROM reports WHERE id NOT LIKE 'app_%' ORDER BY created_at DESC LIMIT 200")}

    @app.get("/api/reports/{rid}")
    async def get_report(rid: str, export: Literal["html","json"] | None = None, state: AppState = Depends(auth)):
        row = await asyncio.to_thread(state.db.one, "SELECT * FROM reports WHERE id=?", (rid,)) \
            if valid_id(rid) else None
        if row is None:
            raise NotFound("Report")
        suffix = ".html" if row["format"] == "html" else ".json"
        path = state.repo.store.report_path(rid, suffix)
        if not path.exists():
            raise NotFound("Report")
        headers = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                   "X-Content-Type-Options": "nosniff"}
        if rid.startswith("app_") and export == "html":
            html = await asyncio.to_thread(lambda: render_application(json.loads(path.read_bytes())))
            return HTMLResponse(html, headers={**headers, "Content-Disposition": f'attachment; filename="{rid}.html"'})
        return FileResponse(path, media_type="text/html" if suffix == ".html" else "application/json",
                            filename=f"tachyonpulse-{rid}{suffix}", headers=headers)

    @app.delete("/api/reports/{rid}", status_code=204)
    async def delete_report(rid: str, state: AppState = Depends(auth)):
        if not valid_id(rid) or not await asyncio.to_thread(state.repo.delete_report, rid):
            raise NotFound("Report")
        await asyncio.to_thread(state.repo.audit, "local", "report_delete", rid)

    @app.get("/api/audit")
    async def audit(state: AppState = Depends(auth)):
        return {"events": await asyncio.to_thread(state.repo.list_audit)}

    @app.post("/api/cleanup")
    async def cleanup(req: CleanupRequest, state: AppState = Depends(auth)):
        days = req.older_than_days or state.settings.retention_days
        if days <= 0:
            raise InvalidRequest("Give older_than_days, or set TACHYONPULSE_RETENTION_DAYS")
        counts = await asyncio.to_thread(run_cleanup, state.repo, days, "local")
        return {"older_than_days": days, "deleted": counts}

    # ----------------------------------------------------------------- websocket
    async def _ws_serve(ws: WebSocket, channel: str):
        state: AppState = ws.app.state.tp
        scheme = "https" if ws.url.scheme == "wss" else "http"
        if not origin_allowed(state.settings, ws.headers.get("origin"), ws.headers.get("host"), scheme):
            await ws.close(code=4403)
            return
        await ws.accept()
        if state.settings.token:
            try:
                first = json.loads(await asyncio.wait_for(ws.receive_text(), 5))
            except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
                await ws.close(code=4401)
                return
            if first.get("type") != "auth" or not token_valid(state.settings, first.get("token")):
                await ws.close(code=4401)
                return
        if channel != EVENTS_CHANNEL and await asyncio.to_thread(state.repo.get_session, channel) is None:
            await ws.close(code=4404)
            return
        sub = state.hub.subscribe(channel)

        async def sender():
            while True:
                msg = await sub.get(HEARTBEAT_SECONDS)
                if msg is None:
                    msg = {"v": 1, "type": "heartbeat", "session_id": channel, "data": None}
                await ws.send_json(msg)

        async def receiver():
            while True:
                await ws.receive_text()  # ignore client chatter; detects disconnect

        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            state.hub.unsubscribe(channel, sub)

    @app.websocket("/ws/sessions/{session_id}")
    async def ws_session(ws: WebSocket, session_id: str):
        await _ws_serve(ws, session_id)

    @app.websocket("/ws/events")
    async def ws_events(ws: WebSocket):
        await _ws_serve(ws, EVENTS_CHANNEL)

    # ------------------------------------------------------- built dashboard
    if settings.ui_dir is not None:
        _serve_ui(app, settings.ui_dir)

    return app


def _serve_ui(app: FastAPI, ui_dir: Path) -> None:
    """Serve `npm run build` output at "/". Registered last, so every API route wins.

    Unknown paths without a file extension get index.html, so dashboard links like /folded reload correctly.
    """
    root = ui_dir.resolve()
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    async def ui(path: str):
        if path == "api" or path.startswith(("api/", "ws/")):
            raise NotFound("Route")
        candidate = (root / path).resolve()
        if path and candidate.is_relative_to(root) and candidate.is_file():
            # Vite puts a content hash in every asset name, so assets can be cached for good.
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(candidate, headers={**_UI_HEADERS, "Cache-Control": cache})
        if "." in path.rsplit("/", 1)[-1]:
            raise NotFound("File")
        return FileResponse(index, media_type="text/html", headers={**_UI_HEADERS, "Cache-Control": "no-cache"})


app = create_app()
