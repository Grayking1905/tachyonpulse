"""FastAPI control plane: REST + WebSocket."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, FastAPI, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import __version__
from .analysis.differential import diff_profiles
from .analysis.pipeline import analyze
from .config import Settings
from .core.process_manager import list_python_processes, resolve_target
from .core.runtime_validator import inspect_sampler, require_sampler
from .core.session_manager import SessionManager
from .errors import AppError, Conflict, InvalidRequest, NotFound
from .models.session import SessionCreate, SessionInfo
from .monitoring.dump_manager import DumpManager
from .monitoring.health_watchdog import HealthWatchdog, validate_health_url
from .monitoring.system_metrics import ProcessMetrics
from .reports.html_exporter import render_html
from .reports.json_exporter import render_json
from .security.authentication import check_authorization_header, token_valid
from .storage.database import Database
from .storage.profile_store import ProfileStore, new_id, valid_id
from .storage.repositories import Repository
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


class SaveProfile(BaseModel):
    name: str | None = Field(default=None, max_length=80)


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
        state = AppState(settings, db, repo, hub, sessions, dumps, watchdog)
        app.state.tp = state
        sessions.runtime = await inspect_sampler(settings.tachyon_python)
        for row in repo.list_health_targets():  # resume persisted watchdogs
            watchdog.start(row["id"], {"pid": row["pid"], "creation_time": row["creation_time"],
                                       "url": row["url"], "interval_seconds": row["interval_seconds"],
                                       "timeout_ms": row["timeout_ms"],
                                       "failure_threshold": row["failure_threshold"],
                                       "cooldown_seconds": row["cooldown_seconds"]})
        yield
        await sessions.shutdown()
        await watchdog.shutdown()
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
    @app.post("/api/reports", status_code=201)
    async def create_report(req: ReportCreate, state: AppState = Depends(auth)):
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
    async def list_reports(state: AppState = Depends(auth)):
        return {"reports": await asyncio.to_thread(state.repo.list_reports)}

    @app.get("/api/reports/{rid}")
    async def get_report(rid: str, state: AppState = Depends(auth)):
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
        return FileResponse(path, media_type="text/html" if suffix == ".html" else "application/json",
                            filename=f"tachyonpulse-{rid}{suffix}", headers=headers)

    @app.get("/api/audit")
    async def audit(state: AppState = Depends(auth)):
        return {"events": await asyncio.to_thread(state.repo.list_audit)}

    # ----------------------------------------------------------------- websocket
    async def _ws_serve(ws: WebSocket, channel: str):
        state: AppState = ws.app.state.tp
        origin = ws.headers.get("origin")
        if origin and origin not in state.settings.cors_origins:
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

    return app


app = create_app()
