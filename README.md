# TachyonPulse

**External, low-overhead profiler for live Python services.**
Attach to a running PID, see where an asyncio + threaded service spends its time, catch code that blocks the
event loop, compare before/after captures, and keep evidence when a process hangs. The target is not restarted
and its source is not changed.

TachyonPulse is a working **prototype**. It wraps CPython 3.15's built-in sampling profiler
([`profiling.sampling`, "Tachyon", PEP 799](https://docs.python.org/3.15/library/profiling.sampling.html)),
analyzes what it captures in a FastAPI control plane, and shows the results in a React dashboard with an
Office-style interface in light and dark themes.

> **Accuracy notes.** "Zero overhead" is the project's vision, not a measured guarantee. The repository's own
> paired benchmark could not confirm or refute the 2% target (see [Benchmarks](#benchmarks-and-verification)).
> Sampling shows how often a call path was *observed*, never how long one call ran. Blocker alerts are statistical
> hints, not proof of a contiguous block.

---

## Table of contents

1. [Features](#features)
2. [How it works](#how-it-works)
3. [Requirements](#requirements)
4. [Quick start](#quick-start)
5. [Manual setup](#manual-setup)
6. [Using the dashboard](#using-the-dashboard)
7. [Profiling your own service](#profiling-your-own-service)
8. [Command-line interface](#command-line-interface)
9. [Configuration](#configuration)
10. [API reference](#api-reference)
11. [Project structure](#project-structure)
12. [Storage](#storage)
13. [Testing](#testing)
14. [Benchmarks and verification](#benchmarks-and-verification)
15. [Security and permissions](#security-and-permissions)
16. [Troubleshooting](#troubleshooting)
17. [Known limits](#known-limits)
18. [Not implemented yet](#not-implemented-yet)
19. [Further reading](#further-reading)

---

## Features

| Area | What you get |
|---|---|
| **External attach** | Profile any authorized CPython 3.15 process by PID. Identity is checked by PID **and** creation time, so a reused PID is rejected. |
| **Async + thread views** | Async-aware stacks (running tasks or all tasks), all-thread wall-clock, and CPU-only sampling. Task and thread markers from the profiler are preserved, never invented. |
| **Blocker detection** | Flags synchronous sleep, JSON parsing, I/O, locks and CPU-heavy calls on the event loop, with confidence, evidence and stated limitations. Normal awaits and worker-thread work are not flagged. |
| **Live streaming** | Snapshots every capture window (about 2 s) over WebSocket with sequence numbers, bounded per-client queues and visible drop counts. Reconnects with backoff. A page reload resumes the running session. |
| **Flame graphs** | D3 renderer with search, click-to-zoom, tooltips with the full call path, and zoom that survives live refreshes. |
| **Differential analysis** | Compares each call path's *share* of total samples in percentage points, so captures of different lengths are comparable. Red grew, green shrank. |
| **Hung-process evidence** | Manual dumps and a health watchdog that requests a dump after consecutive failed health checks, with a cooldown. |
| **API performance** | Per-route request timing and sampled code paths for FastAPI/Starlette apps, through an optional ASGI recorder or a live attach to a Uvicorn worker. |
| **Reports** | Standalone offline HTML (no scripts, no external requests, all names escaped) and JSON with schema version and measurement metadata. |
| **Office-style UI** | Title bar, ribbon, navigation pane and status bar. Light, dark and follow-system themes, saved per browser. |
| **Safe by default** | Binds to localhost, optional bearer token, same-user processes only, bounded inputs and artifacts, audit log. |

---

## How it works

```mermaid
flowchart LR
    UI["React dashboard<br/>(Vite, TypeScript, D3)"]
    API["FastAPI control plane<br/>REST + WebSocket"]
    SM["Session manager<br/>per-target lock, concurrency cap"]
    SAMP["Tachyon adapter<br/>python -m profiling.sampling attach"]
    DEMO["Synthetic demo sampler"]
    AN["Analysis<br/>normalizer, flame graph, diff,<br/>blocker detector, async/thread views"]
    HUB["WebSocket hub<br/>bounded queues"]
    DB[("SQLite + gz artifacts<br/>data/")]
    T["Target process<br/>CPython 3.15"]

    UI <-->|"REST, WebSocket"| API
    API --> SM
    SM --> SAMP
    SM --> DEMO
    SAMP -->|"reads memory<br/>via OS APIs"| T
    SAMP --> AN
    DEMO --> AN
    AN --> HUB --> UI
    AN --> DB
    API --> DB
```

1. You pick an authorized PID. The API checks ownership, creation time and runtime compatibility.
2. The session manager runs one bounded capture per window as a subprocess (no shell), writing collapsed stacks to a private temp file.
3. The output is parsed into canonical root-to-leaf stacks. Malformed rows raise an error instead of being skipped.
4. The analyzers build the flame graph, hotspots, task and thread views, and blocker alerts.
5. The snapshot is stored and broadcast. Stopping a session cancels and reaps **only the sampler**, never the target.

### Why two Python environments

| Environment | Python | Runs |
|---|---|---|
| `.venv` | **3.15.0a6** | demo target and the Tachyon sampler subprocess |
| `.venv-backend` | **3.14** | FastAPI control plane, CLI and tests |

The sampler must use the same Python version as the target. On the 3.15.0a6 alpha, `pydantic-core` does not load and
`anyio` 4.13+ expects a `sentinel` builtin that the alpha lacks, so the FastAPI control plane runs on a stable interpreter and
only the sampler and the demo target use 3.15. For the same reason the bundled target is a Starlette app (FastAPI's
foundation) instead of FastAPI. The [project guide](docs/TachyonPulse_FULL_PROJECT_GUIDE.md) anticipates this split.

### Capture modes

Flag combinations are verified against `attach --help` on CPython 3.15.0a6. `--async-aware` cannot be combined with `--mode` or `--all-threads`, so async and thread views are separate modes.

| Mode | Sampler flags | Use it for |
|---|---|---|
| `async` | `--async-aware --async-mode running` | Executing coroutine paths. Default for blocker detection. |
| `async_all` | `--async-aware --async-mode all` | Running and suspended tasks. A waiting task is not evidence of a blocker. |
| `threads` | `--all-threads --mode wall` | Every thread, including sleeping and waiting ones. |
| `cpu` | `--all-threads --mode cpu` | CPU hotspots only. |

Rate: 100 to 5000 Hz (`500hz`, `1khz`, `2k` or a plain number). Capture window: 1 to 60 s.

---

## Requirements

| Tool | Version | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | recent | Installs Python 3.14/3.15 and creates both environments. |
| Node.js | **24.15+** | The dependency tree declares this engine range. Older Node can run builds but may warn. |
| Git | any | |
| Python | 3.14 and 3.15.0a6 | Installed for you by `scripts/setup.ps1` through uv. |
| OS | Windows 10/11 (developed and verified here) | Linux and macOS are supported by Tachyon but **untested** in this repo. See [manual setup](#manual-setup). |

Rust is **not** required. A Rust aggregation engine is only a [documented option](#not-implemented-yet).

---

## Quick start

From the repository root in PowerShell:

```powershell
# 1. One-time setup: Python 3.15 + 3.14 environments, backend package, frontend dependencies
.\scripts\setup.ps1
```

Then start the two servers in **separate terminals**:

```powershell
# Terminal 1: API on http://127.0.0.1:8000
.\.venv-backend\Scripts\python.exe -m uvicorn tachyonpulse.api:app --host 127.0.0.1 --port 8000
# (equivalent: .\.venv-backend\Scripts\tachyonpulse.exe serve)

# Terminal 2: dashboard on http://127.0.0.1:5173 (proxies /api and /ws to the API)
npm.cmd --prefix frontend run dev
```

Open <http://127.0.0.1:5173>.

### Try it in under a minute

| Goal | Steps |
|---|---|
| **See the UI with no target** | Go to **Overview**, choose **New session → Synthetic demo**, press **Start**. Data is labelled `SYNTHETIC DATA` everywhere. |
| **Run the full real example** | With both servers up, run `.\.venv-backend\Scripts\python.exe scripts/example.py`. It starts its own target on port 8766, drives real traffic, profiles it through the same proxy the browser uses, and writes results to `data/example/`. |
| **Profile a real process** | Start the bundled target (below), send it traffic, then pick it under **Overview → New session → Python process** and press **Profile PID**. |

```powershell
# A persistent test target (CPython 3.15) with deliberate problems
.\.venv\Scripts\python.exe -m uvicorn demo_target.app:app --host 127.0.0.1 --port 8001 --loop asyncio

# Steady traffic for it (another terminal)
.\.venv-backend\Scripts\python.exe benchmarks/load_test.py --seconds 60 --paths /block /json /fast
```

In the dashboard, profile the target in **async** mode and open **Blocker Alerts**. You should see a potential blocker at
`block (app.py:32)`, which is a hidden `time.sleep(0.05)` inside an `async def`, and another at `raw_decode` for
synchronous JSON parsing. `/fix` (async sleep) and `/threaded` (work offloaded to a thread) are the negative controls and are not flagged.

| Target route | Behavior |
|---|---|
| `/health` | Returns `{"status": "healthy", "pid": ...}` |
| `/fast` | `await asyncio.sleep(0.005)` |
| `/block` | `time.sleep(0.05)` inside `async def` (event-loop blocker) |
| `/cpu` | CPU-heavy generator loop |
| `/json` | Synchronous `json.loads` of a large payload inside a coroutine |
| `/threaded` | `asyncio.to_thread(time.sleep, ...)` (negative control) |
| `/fix` | Non-blocking equivalent of `/block` (negative control) |
| `/leak` | Bounded retained allocations (RSS trend, not a heap profile) |
| `/hang` | Five-second simulated unresponsiveness |

The target intentionally misbehaves. Run it only on loopback in a development environment.

---

## Manual setup

Use this if you are not on Windows or want to see each step. `scripts/setup.ps1` does exactly this on Windows.

```powershell
# Python interpreters
uv python install 3.15

# CPython 3.15 environment: demo target and sampler
uv venv .venv --python 3.15
uv pip install --python .venv\Scripts\python.exe starlette uvicorn "anyio<4.13"

# Stable environment: control plane, CLI, tests
uv venv .venv-backend --python 3.14
uv pip install --python .venv-backend\Scripts\python.exe -e ".\backend[dev]"

# Frontend
cd frontend
npm ci
```

**Linux / macOS** (same layout, not verified in this repo):

```bash
uv python install 3.15
uv venv .venv --python 3.15 && uv pip install --python .venv/bin/python starlette uvicorn "anyio<4.13"
uv venv .venv-backend --python 3.14 && uv pip install --python .venv-backend/bin/python -e "./backend[dev]"
(cd frontend && npm ci)
```

Replace `\Scripts\python.exe` with `/bin/python` in every command. Sampling another process needs ptrace access on Linux
(see [Security and permissions](#security-and-permissions)) and `task_for_pid` entitlements on macOS.

**Check the sampler is ready:**

```powershell
.\.venv\Scripts\python.exe -m profiling.sampling --help      # lists run, attach, replay
.\.venv\Scripts\python.exe -m profiling.sampling attach --help
```

The dashboard's **Settings** page and `GET /api/health` also report whether the sampler interpreter is ready.

---

## Using the dashboard

Navigation pane groups, top to bottom:

| Page | Route | Purpose |
|---|---|---|
| **API performance** | `/` | Per-route request timing and sampled code paths. Generate the bundled example, import a recording, reopen saved reports. |
| **Monitor by PID** | `/monitor` | Pick a running server process, record live traffic, probe selected GET routes, or start **Profile PID**. |
| **Overview** | `/overview` | CPU, memory, threads, sample counts, resource trend, session control, **New session** (real process or synthetic demo) and the example comparison. |
| **Live Profiler** | `/live` | Flame graph of the latest window with search and zoom, hotspot table, top blocker alerts. |
| **Async Inspector** | `/async` | Per-task sample table and the logical await-chain tree. |
| **Thread Inspector** | `/threads` | Threads as reported by the profiler, with their top stacks. |
| **Blocker Alerts** | `/alerts` | Filter by confidence and kind. Each alert shows the call path, evidence and limitations. |
| **Differential** | `/diff` | Baseline vs current profile, signed percentage-point change, added and removed paths. |
| **Snapshots** | `/snapshots` | Session history and saved profiles. Opening one does not interrupt a live session. |
| **Hung Snapshots** | `/hung` | Manual dump, health watchdog setup, stored dumps. |
| **Profile reports** | `/reports` | Export HTML/JSON of the profile on screen and download earlier exports. |
| **Settings** | `/settings` | Theme, API token, sampler status, enforced limits, audit log. |

Ribbon (top): **Home** (Start, Stop, Save, Export HTML/JSON, theme), **Capture** (source, mode, rate, window, blocker threshold) and **View**.

### A typical investigation

1. **Overview → New session → Python process**, choose the worker, press **Profile PID** (mode `async`, 1 kHz, 2 s windows).
2. **Live Profiler**: search for a suspect function. A wide frame low in the graph with no children is code running without awaiting.
3. **Blocker Alerts**: read the call path and the cumulative sample evidence (for example "≈ 51 ms cumulative at 1 kHz").
4. **Save snapshot**. Fix the code in your normal release process. Capture again under comparable traffic and save.
5. **Differential**: pick the two profiles and compare. A shrinking `block` frame is a green fix. A growing sibling can simply be the work that now gets a larger share.
6. **Hung Snapshots**: if the service stops responding, add a watchdog or capture a dump, then read the thread and async stacks.
7. **Profile reports**: export HTML for people, JSON for tooling.

Synthetic data is always marked: a purple `SYNTHETIC DATA` badge in the title bar and a banner on each page that shows it.

### Themes

Light is Office white with the Office blue accent. Dark is Office black with a lighter blue accent. **System** follows the OS.
Switch from the title-bar button, the ribbon, or **Settings**. The choice is stored in `localStorage` and applied before first paint, so there is no flash.
All colours, including flame-graph and diff palettes, come from CSS variables in `frontend/src/styles/office.css`.

---

## Profiling your own service

### Option 1: attach to a running worker (no changes)

Start your service normally on CPython 3.15, then profile it from the dashboard or the CLI:

```powershell
.\.venv-backend\Scripts\tachyonpulse.exe processes
.\.venv-backend\Scripts\tachyonpulse.exe attach 4821 --mode async --duration 10
```

Requirements: same user, same Python minor version as the sampler, and a standard (non-launcher) interpreter process.
On Windows a venv's `python.exe` is a launcher that spawns the real interpreter. Attach to the **child** PID. The UI marks launchers as not selectable.

### Option 2: per-route request timing

Details are in [Recording FastAPI and Starlette endpoints](docs/API_PERFORMANCE.md). Three ways, from least to most invasive:

| Way | Changes your app? | What you get |
|---|---|---|
| **Monitor by PID → Record live traffic** | No. Uses CPython's debugger attachment to install a temporary observer in memory. | Request timing, status and sampled paths for requests that begin after attachment. Needs a local IPv4 listener, a same-user Uvicorn worker, CPython 3.14+ with remote debugging enabled. |
| **Recorder launcher** | No source edits. Start the worker with the launcher. | Same data, plus reports published to the dashboard every 10 s. |
| **Wrap the app** | One line. | Same data, saved to a JSON file you import later. |

```powershell
# Launcher (from your app's directory and environment, after installing the tachyonpulse package there)
python -m tachyonpulse.record_asgi main:app --port 8001 --publish-port 8000
```

```python
# Or wrap the ASGI app after registering routes
from recorder import RouteRecorder          # standard library only; copy backend/tachyonpulse/recorder.py
app = RouteRecorder(app, name="Orders", output="orders.json")
```

Privacy: route templates only. Headers, bodies, query values, raw path parameters and local variables are never recorded.
Review function names and template literals before sharing a report.

---

## Command-line interface

Installed as `tachyonpulse` in `.venv-backend`.

| Command | What it does |
|---|---|
| `tachyonpulse processes` | Lists authorized Python processes with version and compatibility. |
| `tachyonpulse attach PID [--mode async\|async_all\|threads\|cpu] [--rate 1khz] [--duration 10] [--threshold-ms 20] [--out profile.json]` | One capture window. Prints top hotspots and potential blockers. |
| `tachyonpulse dump PID` | Short thread and async capture (see [Known limits](#known-limits)). |
| `tachyonpulse compare BASELINE.json CURRENT.json [--top 10]` | Differential between two files written by `attach --out`. |
| `tachyonpulse serve [--host 127.0.0.1] [--port 8000] [--reload]` | Starts the API. Warns if you bind beyond loopback. |

---

## Configuration

All settings are optional environment variables. `.env.example` lists them. The API does not auto-load `.env`,
so set variables in the shell that starts it.

| Variable | Default | Meaning |
|---|---|---|
| `TACHYONPULSE_TACHYON_PYTHON` | `.venv` interpreter if present, else the backend interpreter | Python (3.15+) used for `-m profiling.sampling`. Must match the target's Python version. |
| `TACHYONPULSE_TOKEN` | unset | Shared secret. When set, REST needs `Authorization: Bearer <token>` and WebSockets need an auth first message. Enter the same value in **Settings**. |
| `TACHYONPULSE_DATA_DIR` | `data/` | Where SQLite and artifacts live. |
| `TACHYONPULSE_MAX_CONCURRENT_CAPTURES` | `2` | Global cap on simultaneous real captures. |
| `TACHYONPULSE_HOST`, `TACHYONPULSE_PORT` | `127.0.0.1`, `8000` | Only the bind address **reported** by `/api/health`. The real listening address comes from the `uvicorn` / `tachyonpulse serve` flags, so keep them in agreement. |
| `TACHYONPULSE_BACKEND` | `http://127.0.0.1:8000` | Used by the Vite dev server to find the API. |

Built-in limits (visible under **Settings → Enforced limits**):

| Limit | Value |
|---|---|
| Sampling rate | 100 to 5000 Hz |
| Capture window | 1 to 60 s |
| Session length | up to 3600 s (default 300) |
| Blocker threshold | 1 to 5000 ms (default 20) |
| Profile artifact | 20 MB, 200 unsaved windows kept per session (saved ones are kept) |
| Retained dumps | 100 |
| Targets | one session per process, 2 concurrent captures |

---

## API reference

Interactive OpenAPI docs are served at <http://127.0.0.1:8000/docs> while the API runs.
Errors use `{"error": {"code": "...", "message": "..."}}` with a stable code. Raw sampler stderr is logged server-side and never returned.

### REST

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Status, version, sampler readiness, whether auth is required (no token needed) |
| GET | `/api/settings` | Effective limits and defaults |
| GET | `/api/processes` | Authorized Python processes |
| POST | `/api/sessions` | Validate the target and start a session (201) |
| GET | `/api/sessions`, `/api/sessions/{id}` | List or read sessions |
| POST | `/api/sessions/{id}/stop` | Idempotent stop |
| GET | `/api/sessions/{id}/profiles`, `/alerts`, `/metrics` | Windows, alerts, process metrics |
| POST | `/api/sessions/{id}/load` | Attach measured request count, duration and p99 from an external load generator |
| GET | `/api/history` | Sessions joined with their last window and load results |
| GET | `/api/profiles/{id}`, `/api/profiles/{id}/analysis` | Stored profile, or the full analyzed view |
| GET / POST | `/api/profiles/saved`, `/api/profiles/{id}/save` | Saved profiles, save a window |
| POST | `/api/diff` | Compare two profiles (409 if mode or measurement differ) |
| POST | `/api/dumps`, `/api/sessions/{id}/dump` | Manual diagnostic dump |
| GET | `/api/dumps`, `/api/dumps/{id}` | List and read dumps |
| POST / GET / DELETE | `/api/health-targets` | Manage watchdog targets |
| POST / GET | `/api/processes/{pid}/traffic`, `/api/traffic`, `/api/traffic/{id}`, `/api/traffic/{id}/stop` | Live request recording |
| POST | `/api/processes/{pid}/routes`, `/api/processes/{pid}/probe` | Route discovery and probes |
| POST / GET | `/api/reports`, `/api/reports/{id}` | Create and download HTML/JSON reports, including application reports |
| GET | `/api/alerts`, `/api/audit` | All alerts, audit log |

Create a session:

```json
POST /api/sessions
{ "pid": 4821, "mode": "async", "duration_seconds": 2, "sampling_rate": "1khz",
  "blocker_threshold_ms": 20, "max_session_seconds": 300 }
```

Use `"provider": "demo"` (with no `pid`) for synthetic data. If the target's Python version cannot be verified, resend with `"confirm_unverified": true`.

### WebSocket

| Endpoint | Content |
|---|---|
| `/ws/sessions/{id}` | Live updates for one session. The latest snapshot is replayed on connect. |
| `/ws/events` | Global events such as watchdog dumps. |

Envelope: `{"v": 1, "type": ..., "session_id": ..., "sequence": n, "ts": ..., "data": ...}`.
Types: `session_started`, `snapshot`, `alert`, `dump`, `status`, `error`, `heartbeat`, `session_stopped`.
Slow clients get their oldest snapshots coalesced and a `dropped_updates` count on the next snapshot. Alerts and status messages are kept.
Foreign `Origin` headers are rejected. With a token set, send `{"type": "auth", "token": "..."}` within 5 seconds. Tokens are never accepted in URLs.

### Error codes

| Code | HTTP | Meaning |
|---|---:|---|
| `ATTACH_DENIED` | 403 | Permission denied, or the process is owned by another user |
| `TARGET_NOT_FOUND` | 404 | No such PID |
| `TARGET_EXITED` | 502 | Process ended during capture |
| `TARGET_IDENTITY_CHANGED` | 409 | PID now belongs to a different process |
| `INCOMPATIBLE_RUNTIME` | 422 | Not CPython, a launcher process, or a Python version that differs from the sampler |
| `UNVERIFIED_RUNTIME` | 409 | Version could not be established. Needs `confirm_unverified` |
| `SAMPLER_UNAVAILABLE` | 503 | Sampler interpreter lacks `profiling.sampling` (needs 3.15+) |
| `SESSION_ACTIVE` | 409 | A session already profiles this process |
| `CAPACITY` | 429 | Concurrent capture limit reached |
| `CAPTURE_TIMEOUT`, `CAPTURE_FAILED`, `PARSE_ERROR` | 502 | Sampler failures. Transient ones are retried up to 3 times with backoff |
| `INCOMPATIBLE_PROFILES` | 409 | Diff of profiles with different mode, measurement or real vs synthetic |
| `UNAUTHORIZED` | 401 | Missing or wrong token |
| `INVALID_REQUEST`, `NOT_FOUND`, `SYNTHETIC_SESSION`, `CAPTURE_BUSY` | 4xx | Validation and state errors |

Session states: `created → validating → running → stopping → completed | failed`.
After a server restart, sessions that were running are marked `failed` with `SERVER_RESTART` instead of staying "running".

---

## Project structure

```text
tachyonpulse/
├── backend/                     FastAPI control plane (installable package: tachyonpulse)
│   └── tachyonpulse/
│       ├── api.py               REST + WebSocket routes, app factory
│       ├── cli.py               processes | attach | dump | compare | serve
│       ├── config.py            environment-driven settings
│       ├── errors.py            stable application error codes
│       ├── core/                process_manager, runtime_validator, session_manager
│       ├── samplers/            tachyon (real), demo (synthetic), base contract
│       ├── analysis/            normalizer, flamegraph, differential, blocker_detector,
│       │                        async_analyzer, thread_analyzer, pipeline
│       ├── monitoring/          dump_manager, health_watchdog, system_metrics,
│       │                        traffic and PID-HTTP observers
│       ├── streaming/           WebSocket hub with bounded queues
│       ├── storage/             SQLite database, repositories, gz artifact store
│       ├── reports/             html_exporter, json_exporter, application reports
│       ├── security/            optional token authentication
│       ├── models/              pydantic schemas
│       ├── recorder.py          ASGI route recorder (standard library only)
│       └── record_asgi.py       launcher that wraps an app with the recorder
├── frontend/                    React 18 + TypeScript + Vite + D3
│   └── src/
│       ├── components/          FlameGraph, flameLayout, Ribbon, Layout, charts, tables
│       ├── pages/               one file per dashboard page
│       ├── hooks/               useWebSocket (reconnect, stale detection), useProfiling (session state)
│       ├── theme/               ThemeProvider (light, dark, system)
│       ├── styles/              office.css (design tokens), dashboard.css, workspace.css
│       ├── api/client.ts        fetch wrapper with token and typed errors
│       └── types/profile.ts     mirrors the backend contract (schema_version 1)
├── demo_target/                 Starlette target with deliberate problems (CPython 3.15)
├── benchmarks/                  load_test.py, paired.py, results/
├── scripts/                     setup.ps1, example.py
├── database/                    mysql.sql, postgresql.sql, handoff notes
├── tests/                       unit/, integration/, fixtures/ (real Tachyon captures)
├── docs/                        project_context.md, project guide, API_PERFORMANCE.md, VERIFICATION.md
└── data/                        runtime state (git-ignored): SQLite, profiles, dumps, reports
```

---

## Storage

The prototype persists locally under `data/` (git-ignored except `.gitkeep`):

```text
data/
  tachyonpulse.sqlite3          metadata (WAL mode, foreign keys on, parameterized SQL, schema migrations)
  profiles/<profile_id>.json.gz one analyzed window
  dumps/<dump_id>.txt           diagnostic dumps
  reports/<report_id>.html|json exports
  example/                      output of scripts/example.py
```

Artifact paths are generated IDs, never caller-supplied. Files are written to a temp file and renamed atomically.

`database/mysql.sql` (application state and an outbox) and `database/postgresql.sql` (history, reports, comparisons, load results,
endpoint snapshots, audit events) are **schema-only** for a future connection API. Nothing in the running app connects to MySQL or
PostgreSQL. See [database/README.md](database/README.md) for the integration contract.

---

## Testing

```powershell
# Backend (51 tests: parser against real captures, analysis, hub, API, real attach)
.\.venv-backend\Scripts\python.exe -m pytest tests -c backend/pyproject.toml --rootdir . -rs

# Frontend (Vitest + Testing Library) and type-checked production build
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

- `tests/fixtures/` holds real `--collapsed` captures from the demo target, so the parser is tested against actual output.
- `tests/integration/test_real_tachyon.py` starts the target on CPython 3.15, attaches, finds the hidden blocker, rejects a duplicate session, takes a dump and confirms the target's PID never changed. It skips itself if `.venv` is missing.
- Detector tests include negative controls (async sleep, idle selector, below-threshold work).
- The backend run prints one `StarletteDeprecationWarning` about `httpx` in `TestClient`. It is harmless.

---

## Benchmarks and verification

```powershell
# Concurrent traffic with p50/p95/p99 and throughput
.\.venv-backend\Scripts\python.exe benchmarks/load_test.py --base http://127.0.0.1:8001 --seconds 30 --concurrency 8

# Paired overhead experiment: alternating profiled / unprofiled runs
.\.venv-backend\Scripts\python.exe benchmarks/paired.py --seconds 5
```

The checked-in paired run (10 alternating pairs, 1 kHz async, 2 s windows) measured a median throughput change of **−3.21%** with a bootstrap 95% interval of **−10.64% to +6.94%**.
That interval is wider than the 2% target, so the result supports neither "under 2%" nor a speedup. It also excludes browser rendering and was run on a
shared machine. Longer runs across modes and rates are needed before any production claim. Full numbers and the real incident exercise are in
[docs/VERIFICATION.md](docs/VERIFICATION.md).

---

## Security and permissions

- **Local by default.** The API and Vite server bind to `127.0.0.1`. The dashboard exposes local process information, so keep both on loopback. If you must bind wider, set `TACHYONPULSE_TOKEN` and put it behind TLS.
- **Authorization.** Only Python processes owned by your user are listed or accepted. The control plane refuses to profile itself. Visibility is not authorization to profile.
- **No shell.** The sampler is started with an argument list. Inputs are validated at the boundary (rate, window, PID, mode).
- **Sampler-only cancellation.** Stop, timeout and shutdown kill the sampler subprocess. The target is never signalled.
- **Non-blocking.** `--blocking` (which pauses the target) is never used.
- **Watchdog URLs** must be loopback `http(s)` with no embedded credentials, which prevents server-side request forgery.
- **Reports** escape every function name and path. HTML exports ship without scripts or external requests and are served with a restrictive `Content-Security-Policy`.
- **Audit log** records session start/stop, dumps, saves, exports and watchdog events (see **Settings**).
- **Linux:** attaching to a same-user process may require relaxing Yama, for example `echo 0 | sudo tee /proc/sys/kernel/yama/ptrace_scope`, or granting `CAP_SYS_PTRACE`. Prefer the narrowest option. Do not run the whole web service as root.
- **macOS:** requires the debugging entitlement for `task_for_pid`.

---

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Banner: "Backend unreachable" | The API is not running on port 8000. Start it (Quick start, terminal 1). |
| "Real attach is unavailable" / `SAMPLER_UNAVAILABLE` | The sampler interpreter is not 3.15. Run `.\scripts\setup.ps1`, or set `TACHYONPULSE_TACHYON_PYTHON` to a CPython 3.15 `python.exe`. |
| `INCOMPATIBLE_RUNTIME` on a process that looks right | You picked the Windows venv **launcher**. Select its child process. Or the target's Python minor version differs from the sampler's. |
| `UNVERIFIED_RUNTIME` | The version could not be read. Confirm the target is trusted and resend with `confirm_unverified`. The UI does this when you select an unverified process. |
| `ATTACH_DENIED` | The process belongs to another user, or the OS blocked inspection. See [permissions](#security-and-permissions). |
| First snapshot takes a few seconds | One full capture window (default 2 s) plus analysis. Reported refresh gaps appear in the status bar. |
| Empty window banner | The target was idle, or the mode saw nothing running (for example `async` against a purely threaded app). |
| Blocker alerts say "unavailable" | Detection needs mode `async` (running tasks, wall clock). It cannot attribute samples to the event loop in other modes. |
| `ImportError: DLL load failed ... _pydantic_core` | You installed the backend into the 3.15 alpha environment. Use `.venv-backend` (3.14) for the API. |
| `NameError: name 'sentinel' is not defined` | `anyio` 4.13+ on the 3.15 alpha. In `.venv`, install `"anyio<4.13"`. |
| `npm` is blocked by PowerShell execution policy | Use `npm.cmd` as shown here. |
| Port 5173 or 8000 already in use | The Vite config uses `strictPort`. Stop the other process, or set `TACHYONPULSE_BACKEND` and change the port flags consistently. |
| `example.py` fails to connect | Both servers must be running first, and the API must be reachable through `http://127.0.0.1:5173`. |
| Authenticated setup cannot load data | Set the same `TACHYONPULSE_TOKEN` for the API (and for `example.py`) and enter it in **Settings**. |

---

## Known limits

- **No `dump` subcommand.** CPython 3.15.0a6's `profiling.sampling` offers only `run`, `attach` and `replay`. A "dump" here is two short sequential captures (threads, then async tasks). They are separate observations, not one atomic snapshot, and are labelled that way.
- **Samples are not durations.** Flame-graph width means observed frequency. Folded stacks drop ordering and timestamps, so a contiguous block can never be proven. Alerts report cumulative sample evidence at the requested rate.
- **Detection is best-effort.** It cannot see spikes shorter than the sampling interval and does not assume work in thread pools blocks the loop.
- **Latency and throughput are not derivable from stack samples.** They appear only when a load generator posts a result (`/api/sessions/{id}/load`), and are `n/a` otherwise.
- **Alpha interpreter.** 3.15.0a6 is a pre-release. Flags and behavior may change before the final release.
- **Single event loop focus.** Standard asyncio on one Uvicorn worker is the validated case. Other loops and frameworks are untested.
- **Overhead is unproven.** See [Benchmarks](#benchmarks-and-verification).
- **Platform coverage.** Verified on Windows only.

## Not implemented yet

From the [project guide](docs/TachyonPulse_FULL_PROJECT_GUIDE.md), not in this prototype: the Rust/PyO3 aggregation engine (a Python reference implementation is used),
the opt-in `sys.monitoring` timing agent, the py-spy provider for older runtimes, CI workflows, container/Linux deployment assets, live MySQL/PostgreSQL adapters,
multi-user authorization, and a complete benchmark matrix with confidence intervals across modes.

The flame graph is a custom D3 renderer rather than the `d3-flame-graph` package, to support diff widths, zoom that persists across live refreshes, and theming.

---

## Further reading

| Document | Contents |
|---|---|
| [docs/project_context.md](docs/project_context.md) | Research notes: Tachyon, PEP 799/831, sampling trade-offs, risks, four-week plan |
| [docs/TachyonPulse_FULL_PROJECT_GUIDE.md](docs/TachyonPulse_FULL_PROJECT_GUIDE.md) | Complete architecture, module guide, data schemas, API/WebSocket contracts, roadmap |
| [docs/API_PERFORMANCE.md](docs/API_PERFORMANCE.md) | Recording FastAPI/Starlette route timing, privacy, reading the report |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | What was run, with measured results and caveats |
| [database/README.md](database/README.md) | MySQL/PostgreSQL schema handoff |

**License:** none has been chosen yet. Add a `LICENSE` file before sharing or accepting contributions.
