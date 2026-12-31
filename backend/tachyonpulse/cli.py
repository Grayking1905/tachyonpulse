"""tachyonpulse processes | attach PID | dump PID | compare A.json B.json | serve"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Optional

import typer

from .analysis.differential import diff_profiles
from .analysis.pipeline import analyze
from .config import Settings
from .core.process_manager import list_python_processes, resolve_target
from .core.runtime_validator import require_sampler
from .errors import AppError
from .models.profile import ProfileSnapshot
from .models.session import parse_rate
from .monitoring.dump_manager import read_dump, render_dump
from .samplers.base import CaptureConfig
from .samplers.tachyon import TachyonSampler
from .analysis.normalizer import total_samples
from .storage.profile_store import new_id

app = typer.Typer(help="TachyonPulse: external sampling profiler for live Python services.",
                  no_args_is_help=True)


def _fail(exc: AppError) -> None:
    typer.secho(f"{exc.code}: {exc.message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


@app.command()
def processes() -> None:
    """List authorized Python processes."""
    settings = Settings.from_env()

    async def go():
        rt = await require_sampler(settings.tachyon_python)
        return rt, await list_python_processes(settings, rt.version)

    try:
        rt, rows = asyncio.run(go())
    except AppError as exc:
        _fail(exc)
    typer.echo(f"sampler: {rt.executable} (Python {rt.version})")
    for r in rows:
        flag = {True: "ok", False: "incompatible", None: "unverified"}[r["compatible"]]
        typer.echo(f"{r['pid']:>7}  {r['python_version'] or '?':<10} {flag:<12} {r['cmdline'][:70]}")


@app.command()
def attach(pid: int, mode: str = typer.Option("async", help="async | async_all | threads | cpu | combined"),
           rate: str = "1khz", duration: int = typer.Option(10, min=1, max=60),
           out: Path = typer.Option(None, help="Write the analyzed profile JSON here"),
           threshold_ms: float = 20.0) -> None:
    """Capture one window from PID and print the top hotspots."""
    settings = Settings.from_env()
    rate_hz = parse_rate(rate)

    async def go():
        rt = await require_sampler(settings.tachyon_python)
        target = await resolve_target(pid, None, settings, rt.version)
        res = await TachyonSampler(settings, target, rt.version).capture(
            CaptureConfig(pid=pid, mode=mode, duration_seconds=duration, rate_hz=rate_hz))  # type: ignore[arg-type]
        return res

    try:
        res = asyncio.run(go())
    except AppError as exc:
        _fail(exc)
    snap = ProfileSnapshot(profile_id=new_id("prof"), session_id=new_id("sess"), sequence=1, provider="tachyon",
                           pid=pid, mode=mode, measurement=res.measurement, duration_seconds=duration,  # type: ignore[arg-type]
                           elapsed_seconds=res.elapsed_seconds, requested_sampling_rate_hz=rate_hz,
                           effective_sampling_rate_hz=res.effective_rate_hz,
                           total_samples=total_samples(res.stacks), captured_at=res.ended_at,
                           runtime=res.runtime, status=res.status, stacks=res.stacks,
                           thread_stacks=res.thread_stacks)
    payload, _ = analyze(snap, threshold_ms)
    typer.echo(f"{snap.total_samples} samples ({snap.status}) in {res.elapsed_seconds}s")
    if res.thread_stacks is not None:
        typer.echo(f"  + {total_samples(res.thread_stacks)} thread samples from the same ticks "
                   f"({payload['threads']['thread_count']} threads)")
    for h in payload["hotspots"][:10]:
        typer.echo(f"  {h['self_pct']:>6}%  {h['name']}  {h['location'] or ''}")
    for a in payload["alerts"]:
        typer.secho(f"  potential blocker [{a['confidence']}]: {a['stack'][-1]} ~{a['estimated_observed_ms']}ms "
                    f"cumulative", fg=typer.colors.YELLOW)
    if out:
        out.write_text(json.dumps({"profile": snap.model_dump(), "analysis": payload}, indent=2))
        typer.echo(f"wrote {out}")


@app.command()
def dump(pid: int, as_json: bool = typer.Option(False, "--json", help="Print the raw stack traces as JSON")) -> None:
    """One-shot raw stack traces: every thread's full stack and every asyncio task's await chain."""
    settings = Settings.from_env()

    async def go():
        rt = await require_sampler(settings.tachyon_python)
        await resolve_target(pid, None, settings, rt.version)
        return await read_dump(settings.tachyon_python, pid)

    try:
        data = asyncio.run(go())
    except AppError as exc:
        _fail(exc)
    typer.echo(json.dumps(data, indent=2) if as_json else render_dump(data))


@app.command()
def compare(baseline: Path, current: Path, top: int = 10) -> None:
    """Compare two analyzed profile JSON files written by `attach --out`."""
    load = lambda p: ProfileSnapshot.model_validate(json.loads(p.read_text())["profile"])  # noqa: E731
    try:
        result = diff_profiles(load(baseline), load(current))
    except AppError as exc:
        _fail(exc)
    for f in result["functions"][:top]:
        typer.echo(f"{f['delta_pp']:+7.2f} pp  {f['baseline_pct']:5.1f}% -> {f['current_pct']:5.1f}%  {f['name']}")


@app.command()
def serve(host: Optional[str] = None, port: Optional[int] = None, reload: bool = False) -> None:
    """Start the API server, and the built dashboard if present. Defaults: TACHYONPULSE_HOST/PORT, else 127.0.0.1:8000."""
    import uvicorn

    host = host or os.environ.get("TACHYONPULSE_HOST", "").strip() or "127.0.0.1"
    try:
        port = port or Settings.from_env().port
    except ValueError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from None
    # The app reads these to report its real address in /api/health.
    os.environ["TACHYONPULSE_HOST"], os.environ["TACHYONPULSE_PORT"] = host, str(port)
    if host not in ("127.0.0.1", "localhost", "::1"):
        typer.secho("warning: binding beyond loopback; set TACHYONPULSE_TOKEN", fg=typer.colors.YELLOW, err=True)
    uvicorn.run("tachyonpulse.api:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    app()
