# TachyonPulse

External, low-overhead profiler for live Python services. It attaches to a running PID with CPython 3.15's
`profiling.sampling` (Tachyon), so the target is never restarted or modified. A FastAPI control plane analyzes
captures and streams them to a React dashboard with an Office-style UI (light and dark themes).

Design docs: `docs/project_context.md`, `docs/TachyonPulse_FULL_PROJECT_GUIDE.md`.

## Two Python environments (why)

| Env | Python | Runs |
|---|---|---|
| `.venv` | 3.15.0a6 | demo target, Tachyon sampler subprocess |
| `.venv-backend` | 3.14 | FastAPI control plane, tests, CLI |

`pydantic-core` does not load on the 3.15.0a6 alpha, and `anyio` 4.13+ needs a `sentinel` builtin that alpha lacks.
The guide anticipates this split. The demo target therefore uses Starlette (what FastAPI is built on) instead of FastAPI.
Rebuild everything with `scripts\setup.ps1`. `.venv-target` is a leftover empty duplicate and can be deleted.

## Run

```powershell
# 1. demo target (CPython 3.15)
.\.venv\Scripts\python.exe -m uvicorn demo_target.app:app --host 127.0.0.1 --port 8001 --loop asyncio
# 2. control plane
.\.venv-backend\Scripts\tachyonpulse.exe serve
# 3. dashboard
cd frontend; npm run dev        # http://127.0.0.1:5173
# optional traffic so there is something to sample
.\.venv\Scripts\python.exe benchmarks\load_test.py --seconds 60 --paths /block /json /fast
```

In the UI, choose a process on **Overview** and press **Start** (Home tab), or press **Start demo session** for
clearly labelled synthetic data. CLI: `tachyonpulse processes | attach PID | dump PID | compare A.json B.json`.

## Tests

```powershell
.\.venv-backend\Scripts\python.exe -m pytest tests -c backend/pyproject.toml --rootdir .   # 42 tests, incl. real attach
cd frontend; npm test; npm run build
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
- p99 latency and throughput show `n/a`: they cannot be derived from stack samples.
- **Not built yet**: Rust/PyO3 engine (Python reference only), `sys.monitoring` agent, py-spy provider, CI workflow, overhead benchmark runs (the load generator exists).
- The flame graph is a custom D3 renderer rather than `d3-flame-graph`, to support diff widths, zoom persistence across live refresh and theming.
- On Windows a venv `python.exe` is a launcher that spawns the real interpreter; attach to the child PID (the UI marks launchers).
