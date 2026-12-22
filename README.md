# TachyonPulse

External, low-overhead profiler for live Python services. It attaches to a running PID with CPython 3.15's
`profiling.sampling` (Tachyon), so the target is never restarted or modified. A FastAPI control plane analyzes
captures and streams them to a React dashboard with light and dark themes.

Design docs: `docs/project_context.md`, `docs/TachyonPulse_FULL_PROJECT_GUIDE.md`.

## Two Python environments (why)

| Env | Python | Runs |
|---|---|---|
| `.venv` | 3.15.0a6 | demo target, Tachyon sampler subprocess |
| `.venv-backend` | 3.14 | FastAPI control plane, tests, CLI |

`pydantic-core` does not load on the 3.15.0a6 alpha, and `anyio` 4.13+ needs a `sentinel` builtin that alpha lacks.
The guide anticipates this split. The demo target therefore uses Starlette (what FastAPI is built on) instead of FastAPI.
On a fresh checkout run `scripts\setup.ps1` with uv and Node 24.15+ installed. The target and sampler must use matching Python builds.

## Run

```powershell
# From the repository root in separate PowerShell terminals
# 1. FastAPI
.\.venv-backend\Scripts\python.exe -m uvicorn tachyonpulse.api:app --host 127.0.0.1 --port 8000
# 2. React and the REST + WebSocket proxy
npm.cmd --prefix frontend run dev
# 3. Optional real example. Run once both servers are ready.
.\.venv-backend\Scripts\python.exe scripts/example.py
```

Open [API performance](http://127.0.0.1:5173/) and choose **Generate report → Run example** for a real local HTTP workload.
The **Recording** menu reopens previous reports. Choose a route to inspect recorded calls and sampled code paths.
For your own service, follow [Recording FastAPI and Starlette endpoints](docs/API_PERFORMANCE.md).
The dashboard also runs from a production bundle with `npm.cmd --prefix frontend run build` followed by
`npm.cmd --prefix frontend run preview -- --host 127.0.0.1 --port 5173 --strictPort`.

Open [Overview](http://127.0.0.1:5173/overview) after the optional PID example. Select **Blocking service** and **Flame graph**.
Search for `block`, inspect **Blocker Alerts**, then return to **Overview → Compare example → Compare**.
Open **Hung Snapshots** for diagnostic evidence and **Reports** for offline exports.
To link to a specific window use `/?profile=prof_…` with its profile ID.

For a new capture select **New session → Python process**, choose an authorized target and press **Profile PID**.
For a persistent test target run `.\.venv\Scripts\python.exe -m uvicorn demo_target.app:app --host 127.0.0.1 --port 8001 --loop asyncio`
and drive it with `.\.venv-backend\Scripts\python.exe benchmarks/load_test.py --seconds 60 --paths /block /json /fast`.
**New session → Synthetic demo** works without a real target. CLI commands include `tachyonpulse processes` and `tachyonpulse attach PID`.

Keep both servers on loopback. The dashboard exposes local process information. Set `TACHYONPULSE_TOKEN` in the API
and example shells before startup for authenticated access and enter the same value in Settings.
Stop each server with Ctrl+C when running in the foreground.

## Storage

The runnable prototype persists under `data/` with SQLite and compressed profile artifacts.
The requested database delivery is schema-only pending the connection API. See [MySQL](database/mysql.sql),
[PostgreSQL](database/postgresql.sql) and the [handoff notes](database/README.md).
No remote credentials or database URLs are needed. [Example results and benchmark notes](docs/VERIFICATION.md) describe the local checks.

## Tests

```powershell
.\.venv-backend\Scripts\python.exe -m pytest tests -c backend/pyproject.toml --rootdir . -rs
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

## What is implemented

Backend (`backend/tachyonpulse`): process discovery and identity (PID + creation time), runtime validation,
Tachyon adapter (async running/all, threads, CPU), synthetic demo sampler, folded-stack normalizer, flame-graph
compiler, normalized differential engine, conservative blocker detector, async/thread analyzers, session manager
(per-target lock, concurrency cap, stop reaps only the sampler), WebSocket hub with bounded queues and visible
drop counts, SQLite + gz artifacts, dumps, health watchdog (loopback URLs only, cooldown), HTML/JSON reports,
optional bearer token, audit log, REST + WS API.

Frontend (`frontend/src`): ten pages (Overview, Live Profiler, Async Inspector, Thread Inspector, Blocker Alerts,
Differential, Snapshots, Hung Snapshots, Reports, Settings), D3 flame graph with search/zoom/tooltips/diff colours,
reconnecting WebSocket, session resume after reload, light/dark/system themes.

## Known limits and deviations from the guide

- **No `dump` subcommand** in 3.15.0a6 (`run`, `attach`, `replay` only). Dumps are two short sequential captures and are labelled as such.
- `--async-aware` cannot be combined with `--mode` or `--all-threads`, so async and thread views are separate modes.
- Blocker alerts are statistical hints (cumulative samples, never "proven contiguous").
- Overview shows p99 and throughput only when a load generator supplies a result. The example posts measured data after each session.
- **Outside this prototype**: Rust/PyO3 acceleration, optional `sys.monitoring` agent, py-spy fallback, production deployment and the complete benchmark matrix.
- The flame graph is a custom D3 renderer rather than `d3-flame-graph`, to support diff widths, zoom persistence across live refresh and theming.
- On Windows a venv `python.exe` is a launcher that spawns the real interpreter; attach to the child PID (the UI marks launchers).
