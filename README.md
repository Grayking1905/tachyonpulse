<div align="center">

# TachyonPulse

**Production-grade visibility into live Python services, without restarting them or touching their code.**

Attach to a running PID, find the code that blocks your asyncio event loop, compare before and after,
and keep evidence when a process hangs.

![Status](https://img.shields.io/badge/status-prototype-orange)
![Sampler](https://img.shields.io/badge/sampler-CPython%203.15%20Tachyon-3776AB?logo=python&logoColor=white)
![Backend](https://img.shields.io/badge/backend-FastAPI-009688?logo=fastapi&logoColor=white)
![Frontend](https://img.shields.io/badge/frontend-React%20%2B%20TypeScript-61DAFB?logo=react&logoColor=black)
![Verified on](https://img.shields.io/badge/verified%20on-Windows-0078D4?logo=windows&logoColor=white)

[Quick start](#quick-start) ·
[Screenshots](#screenshots) ·
[How it works](#how-it-works) ·
[Dashboard](#using-the-dashboard) ·
[API](#api-reference) ·
[Troubleshooting](#troubleshooting) ·
[Docs](#further-reading)

<br>

<img src="docs/images/live-profiler-light.png" alt="TachyonPulse Live Profiler showing a flame graph and a detected blocker" width="920">

</div>

<br>

> **Read this first.** TachyonPulse is a working prototype, not a production release.
> "Zero overhead" is the project's goal, not a measured result: the repository's own benchmark could not confirm the 2% target
> (see [Benchmarks](#benchmarks-and-verification)). Sampling shows how often a call path was *observed*, never how long one call ran,
> and blocker alerts are statistical hints, not proof.

---

## Why TachyonPulse

Finding why a live FastAPI or asyncio service got slow usually means adding instrumentation and redeploying, which is exactly what you
cannot do mid-incident. TachyonPulse reads the process from the outside instead.

| The problem | What TachyonPulse does |
|---|---|
| A `time.sleep()` or `json.loads()` hidden in an `async def` stalls every request | Flags synchronous work on the event loop, with call path, confidence and stated limits |
| You cannot restart the service to add a profiler | Attaches by PID using CPython 3.15's built-in sampler. No code change, no restart |
| "Did my fix help?" | Compares two captures by share of samples, in percentage points |
| The process hangs and the evidence disappears | Manual dumps and a health watchdog that captures thread and async stacks |
| Which route is slow, and why? | Per-route request timing with the sampled code path behind each request |

## Highlights

| | |
|---|---|
| **External attach** | Any authorized CPython 3.15 process by PID. Identity is checked by PID *and* creation time, so a reused PID is rejected. |
| **Async and thread views** | Running or all asyncio tasks, all-thread wall clock, and CPU-only sampling. Task and thread markers come from the profiler and are never invented. |
| **Live streaming** | A snapshot every capture window (about 2 s) over WebSocket, with sequence numbers, bounded queues and visible drop counts. Reloading the page resumes the running session. |
| **Flame graphs** | D3 renderer with search, click-to-zoom, full-path tooltips, and zoom that survives live refreshes. |
| **Differential analysis** | Signed percentage-point change per call path. Red grew, green shrank. |
| **Offline reports** | Standalone HTML (no scripts, no external requests, every name escaped) and JSON with schema version. |
| **Safe by default** | Loopback binding, same-user processes only, optional bearer token, bounded inputs, audit log. Stopping a session never touches the target. |
| **Office-style interface** | Command bar, navigation pane, status bar, and a light and dark theme. |

---

## Screenshots

Live Profiler, Blocker Alerts and Differential use the built-in **synthetic demo** (clearly badged in the app).
API performance shows a **real recording** of the bundled example target.

<table>
  <tr>
    <td width="50%"><b>Blocker Alerts</b><br>Call path, confidence, cumulative sample evidence and limits.<br><img src="docs/images/blocker-alerts-light.png" alt="Blocker Alerts page"></td>
    <td width="50%"><b>Differential</b><br>Share-of-samples change, normalized for capture length.<br><img src="docs/images/differential-light.png" alt="Differential flame graph"></td>
  </tr>
  <tr>
    <td width="50%"><b>API performance</b><br>Per-route latency, status and the code sampled inside requests.<br><img src="docs/images/api-performance-light.png" alt="API performance report"></td>
    <td width="50%"><b>Async Inspector</b><br>Per-task samples and the logical await chain.<br><img src="docs/images/async-inspector-light.png" alt="Async Inspector page"></td>
  </tr>
</table>

---

## Quick start

**You need:** [uv](https://docs.astral.sh/uv/), Node.js 24.15+, and Git. Developed and verified on Windows 10/11.
On Linux and macOS, CI runs the backend tests without attaching to processes. See [manual setup](#manual-setup).

### 1. Set up (once)

```powershell
.\scripts\setup.ps1
```

This installs CPython 3.15.3 and 3.14 through uv, creates both environments, installs the backend package, and runs `npm ci`.
It needs a uv release that knows CPython 3.15.3 (December 2026 or later). Run `uv self update` first if `uv python install 3.15.3` fails.

### 2. Start the two servers (separate terminals)

```powershell
# Terminal 1: API on http://127.0.0.1:8000
.\.venv-backend\Scripts\python.exe -m uvicorn tachyonpulse.api:app --host 127.0.0.1 --port 8000

# Terminal 2: dashboard on http://127.0.0.1:5173 (proxies /api and /ws to the API)
npm.cmd --prefix frontend run dev
```

Open **<http://127.0.0.1:5173>**.

**One server instead of two:** build the dashboard once, and the API serves it at `/`.

```powershell
npm.cmd --prefix frontend run build
.\.venv-backend\Scripts\tachyonpulse.exe serve        # open http://127.0.0.1:8000
```

The API serves `frontend/dist` when it holds an `index.html` (set `TACHYONPULSE_UI_DIR` for another folder, or `off`).
Rebuild after changing the frontend. `scripts/example.py` still expects the Vite server unless you set `TACHYONPULSE_UI=http://127.0.0.1:8000`.

### 3. See it work

| I want to… | Do this |
|---|---|
| **Look around with no target** | **Overview → New session → Synthetic demo → Start.** All data is labelled `Synthetic`. |
| **Run the full real example** | With both servers up: `.\.venv-backend\Scripts\python.exe scripts/example.py`. It starts its own target on port 8766, sends real traffic, profiles it through the same proxy the browser uses, and writes `data/example/`. |
| **Profile a real process** | Start the target below, send traffic, then **Overview → New session → Python process → Profile PID**. |

```powershell
# A persistent FastAPI target (CPython 3.15) with deliberate problems. Add $env:DEMO_CHAOS="1" for background chaos.
.\.venv\Scripts\python.exe -m uvicorn demo_target.app:app --host 127.0.0.1 --port 8001 --loop asyncio

# Traffic for it (another terminal)
.\.venv-backend\Scripts\python.exe benchmarks/load_test.py --seconds 60 --paths /block /json /fast
```

Profile it in **async** mode and open **Event Loop Blockers**. You should see a potential blocker at `block (app.py:148)`, a hidden
`time.sleep(0.05)` inside an `async def`, and another at `raw_decode` for synchronous JSON parsing. `/fix` and `/threaded`
are the negative controls and are not flagged.

<details>
<summary><b>Demo target routes</b></summary>

| Route | Behavior |
|---|---|
| `/health` | `{"status": "healthy", "pid": ...}` |
| `/fast` | `await asyncio.sleep(0.005)` |
| `/block` | `time.sleep(0.05)` inside `async def` (event-loop blocker) |
| `/cpu` | CPU-heavy generator loop |
| `/json` | Synchronous `json.loads` of a large payload inside a coroutine |
| `/threaded` | `asyncio.to_thread(time.sleep, ...)` (negative control) |
| `/fix` | Non-blocking equivalent of `/block` (negative control) |
| `/leak` | Bounded retained allocations (RSS trend, not a heap profile) |
| `/hang` | Five-second simulated unresponsiveness |

The target misbehaves on purpose. Run it only on loopback in development.
</details>

### Manual setup

<details>
<summary><b>Step-by-step, including Linux and macOS</b></summary>

```powershell
# Windows
uv python install 3.15.3 3.14

uv venv .venv --python 3.15.3                     # CPython 3.15: sampler, demo target, and (optionally) API and CLI
uv pip install --python .venv\Scripts\python.exe -e ".\backend[dev]"

uv venv .venv-backend --python 3.14               # optional second environment: the API, CLI and tests on 3.14
uv pip install --python .venv-backend\Scripts\python.exe -e ".\backend[dev]"

cd frontend; npm ci
```

```bash
# Linux / macOS (same layout; not verified in this repository)
uv python install 3.15.3 3.14
uv venv .venv --python 3.15.3 && uv pip install --python .venv/bin/python -e "./backend[dev]"
uv venv .venv-backend --python 3.14 && uv pip install --python .venv-backend/bin/python -e "./backend[dev]"
(cd frontend && npm ci)
```

Sampling another process needs ptrace access on Linux and the `task_for_pid` entitlement on macOS
(see [Security](#security-and-permissions)).

Confirm the sampler works:

```powershell
.\.venv\Scripts\python.exe -m profiling.sampling --help          # lists run, attach, dump, replay
.\.venv\Scripts\python.exe backend\tachyonpulse\samplers\tachyon_agent.py check
```

The **Settings** page and `GET /api/health` also report whether the sampler is ready.
</details>

---

## How it works

```mermaid
flowchart LR
    UI["React dashboard<br/>Vite, TypeScript, D3"]
    API["FastAPI control plane<br/>REST + WebSocket"]
    SM["Session manager<br/>per-target lock, concurrency cap"]
    SAMP["PID attachment engine<br/>tachyon_agent.py on CPython 3.15<br/>(Tachyon RemoteUnwinder)"]
    DEMO["Synthetic demo sampler"]
    AN["Analysis<br/>normalizer, flame graph, diff,<br/>blocker detector, async and thread views"]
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

1. **Validate.** You pick an authorized PID. The API checks ownership, creation time and runtime compatibility.
2. **Capture.** The PID attachment engine (`backend/tachyonpulse/samplers/tachyon_agent.py`) runs on the 3.15 interpreter as a
   subprocess (no shell). It attaches once per session with Tachyon's `RemoteUnwinder` and `CollapsedStackCollector`, and
   streams one window of collapsed stacks every `duration_seconds` (2 s by default), so the dashboard refreshes every 2 s.
3. **Normalize.** Output becomes canonical root-to-leaf stacks. A malformed row raises an error; nothing is silently skipped.
4. **Analyze.** Flame graph, hotspots, task and thread views, blocker alerts.
5. **Deliver.** The snapshot is stored and broadcast. Stopping cancels and reaps **only the sampler**, never the target.

### Capture modes

Each mode makes the same reads as the matching `profiling.sampling attach` flags on CPython 3.15.3. `attach` cannot combine
`--async-aware` with `--all-threads`, so the engine adds a `combined` mode that does both reads in each tick.

| Mode | Same reads as | Use it for |
|---|---|---|
| `async` | `--async-aware --async-mode running` | Executing coroutine paths. The mode blocker detection needs. |
| `async_all` | `--async-aware --async-mode all` | Running and suspended tasks. A waiting task is not evidence of a blocker. |
| `threads` | `--all-threads --mode wall` | Every thread, including sleeping and waiting ones. |
| `cpu` | `--all-threads --mode cpu` | CPU hotspots only. Use it for CPU-time comparisons in Differential. |
| `combined` | `--async-aware` **and** `--all-threads`, same tick | Await chains of running tasks next to every OS thread, from the same moments. Blocker detection works. |

Sampling rate 100 to 5000 Hz (`500hz`, `1khz`, `2k`, or a number). Capture window 1 to 60 s.

### Why two Python environments

| Environment | Python | Runs |
|---|---|---|
| `.venv` | **3.15.3** | Sampler engine, demo target, and the whole backend: `.\.venv\Scripts\tachyonpulse.exe` is a Python 3.15 CLI |
| `.venv-backend` | **3.14** | Optional. The same API, CLI and tests on a second interpreter (CI uses it) |

The sampler must match the target's Python version, so it always runs on `.venv`. The control plane works on either interpreter.
Earlier versions of this project used the 3.15.0a6 alpha, where `pydantic-core` (and so FastAPI) did not load. On 3.15.3 it does.

---

## Using the dashboard

A command bar at the top holds context actions (start or stop a session, save a profile, compare, history, API report).
Press **Ctrl+K** to jump to any view. Light, dark and system themes are in the title bar and in Settings.

| Group | Page | Route | Purpose |
|---|---|---|---|
| Application | **API performance** | `/` | Per-route timing and sampled code paths. Generate the bundled example, import a recording, reopen reports. |
| | **Monitor by PID** | `/monitor` | Pick a running server, record live traffic, probe GET routes, or start **Profile PID**. |
| Profiler | **Overview** | `/overview` | CPU, memory, threads, sample counts, resource trend, **New session** (real process or synthetic). |
| | **Live Profiler** | `/live` | Flame graph of the latest window, hotspots, top blocker alerts. |
| | **Async Inspector** | `/async` | Per-task samples and the logical await-chain tree. |
| | **Thread Inspector** | `/threads` | Threads as reported by the profiler, with top stacks. |
| | **Event Loop Blockers** | `/alerts` | Search, filter by confidence and kind. Call path, evidence, limitations. |
| | **Differential** | `/diff` | Baseline vs current (for example Commit A vs Commit B): functions that regressed in CPU time, added and removed paths. Each side can come from saved profiles, the live session, or any window of any past session. |
| | **Folded Profile** | `/folded` | Static folded-stack profiles drawn with `d3-flame-graph`. Open stored profiles or `.collapsed` files; save them for comparison. |
| History | **Snapshots** | `/snapshots` | Session history and saved profiles. Opening one never interrupts a live session. **Whole session flame graph** adds up every stored window of a session into one saved profile. |
| | **Hung Snapshots** | `/hung` | Manual dump, health watchdog, stored dumps. |
| | **Profile reports** | `/reports` | Export HTML or JSON and download earlier exports. |
| System | **Settings** | `/settings` | Theme, API token, sampler status, enforced limits, audit log. |

### A typical investigation

1. **Overview → New session → Python process**, choose the worker, press **Profile PID** (async, 1 kHz, 2 s windows).
2. **Live Profiler:** search for a suspect function. A wide frame low in the graph with no children is code running without awaiting.
3. **Event Loop Blockers:** read the call path and the cumulative sample evidence, for example "≈ 51 ms cumulative at 1 kHz".
4. **Save profile**, ship your fix through your normal release, capture again under comparable traffic, save that too.
5. **Differential:** compare the two. A shrinking `block` frame is a green fix. A growing sibling may just be the work that now gets a larger share.
6. **Hung Snapshots:** if the service stops responding, add a watchdog or capture a dump and read the thread and async stacks.
7. **Profile reports:** export HTML for people, JSON for tooling.

---

## Profiling your own service

### Attach to a running worker (no changes)

Run your service on CPython 3.15, then use the dashboard or the CLI:

```powershell
.\.venv-backend\Scripts\tachyonpulse.exe processes
.\.venv-backend\Scripts\tachyonpulse.exe attach 4821 --mode async --duration 10
```

Needs the same user, the same Python minor version as the sampler, and a real interpreter process. On Windows a venv's `python.exe` is a
launcher that spawns the real interpreter, so attach to the **child** PID. The UI marks launchers as not selectable.

### Per-route request timing

Full guide: [Recording FastAPI and Starlette endpoints](docs/API_PERFORMANCE.md).

| Way | Changes your app? | What you get |
|---|---|---|
| **Monitor by PID → Record live traffic** | No. Uses CPython's debugger attachment to install a temporary in-memory observer. | Timing, status and sampled paths for requests that begin after attachment. Needs a local listener (IPv4 or IPv6 loopback, or a wildcard address), a same-user Uvicorn worker and CPython 3.14+ with remote debugging enabled. |
| **Recorder launcher** | No source edits. | The same data, published to the dashboard every 10 s. |
| **Wrap the app** | One line. | The same data, saved to JSON you import later. |

```powershell
# Launcher: run from your app's directory and environment (install the tachyonpulse package there first)
python -m tachyonpulse.record_asgi main:app --port 8001 --publish-port 8000
```

```python
# Or wrap the ASGI app after registering routes (recorder.py uses only the standard library)
from recorder import RouteRecorder
app = RouteRecorder(app, name="Orders", output="orders.json")
```

**Privacy:** route templates only. Headers, bodies, query values, raw path parameters and local variables are never recorded.
Review function names and template literals before sharing a report.

---

## Command-line interface

Installed as `tachyonpulse` in `.venv-backend`.

| Command | What it does |
|---|---|
| `tachyonpulse processes` | List authorized Python processes with version and compatibility |
| `tachyonpulse attach PID [--mode async\|async_all\|threads\|cpu\|combined] [--rate 1khz] [--duration 10] [--threshold-ms 20] [--out profile.json]` | One capture window. Prints hotspots and potential blockers |
| `tachyonpulse dump PID [--json]` | One-shot raw stack traces: every thread's full Python stack and every asyncio task's await chain |
| `tachyonpulse compare BASELINE.json CURRENT.json [--top 10]` | Differential of two files written by `attach --out` |
| `tachyonpulse serve [--host 127.0.0.1] [--port 8000] [--reload]` | Start the API, and the built dashboard if present. Defaults come from `TACHYONPULSE_HOST`/`PORT`. Warns if you bind beyond loopback |

---

## Configuration

All settings are optional environment variables. You can also copy `.env.example` to `.env` in the repo root:
the API and CLI read its `TACHYONPULSE_*` lines at startup (other keys are ignored). A variable already set in the
shell wins over `.env`. Point `TACHYONPULSE_ENV_FILE` at another file if you keep it elsewhere.

| Variable | Default | Meaning |
|---|---|---|
| `TACHYONPULSE_TACHYON_PYTHON` | `.venv` interpreter if present | Python 3.15+ used for `-m profiling.sampling`. Must match the target's version. |
| `TACHYONPULSE_TOKEN` | unset | Shared secret. REST then needs `Authorization: Bearer <token>`, and WebSockets need an auth first message. Enter the same value in **Settings**. |
| `TACHYONPULSE_DATA_DIR` | `data/` | Location of SQLite and artifacts |
| `TACHYONPULSE_MAX_CONCURRENT_CAPTURES` | `2` (1-16) | Global cap on simultaneous real captures |
| `TACHYONPULSE_MAX_SESSION_SECONDS` | `3600` (2-3600) | Longest session anyone may request. A request asking for more is cut to this |
| `TACHYONPULSE_MAX_ARTIFACT_MB` | `20` (1-1024) | Largest stored profile, report or import, in MB |
| `TACHYONPULSE_MAX_DUMPS` | `100` (1-10000) | Hung-process dumps kept. The oldest are deleted past this |
| `TACHYONPULSE_CLIENT_QUEUE_SIZE` | `8` (1-1024) | Messages buffered per WebSocket viewer before old snapshots are dropped |
| `TACHYONPULSE_RETENTION_DAYS` | `0` (keep everything, 0-3650) | Delete sessions, unsaved windows, dumps, reports and audit events older than this many days, at startup and then hourly. Saved profiles, their sessions, running sessions and watchdog targets are kept. |
| `TACHYONPULSE_HOST`, `TACHYONPULSE_PORT` | `127.0.0.1`, `8000` | Where `tachyonpulse serve` listens, and what `/api/health` reports. With plain `uvicorn`, its own `--host`/`--port` flags decide, so keep them in agreement. |
| `TACHYONPULSE_UI_DIR` | `frontend/dist` if built | Built dashboard the API serves at `/`. `off` turns it off |

A value that is not a whole number, or is out of range, stops startup with a message naming the variable.
| `TACHYONPULSE_CORS_ORIGINS` | `http://127.0.0.1:5173,http://localhost:5173` | Dashboard origins the API accepts (REST CORS, WebSocket and traffic checks). Comma-separated. Set it when the dashboard runs on another port. |
| `TACHYONPULSE_BACKEND` | `http://127.0.0.1:8000` | Where the Vite dev server finds the API |

<details>
<summary><b>Enforced limits</b></summary>

| Limit | Value |
|---|---|
| Sampling rate | 100 to 5000 Hz |
| Capture window | 1 to 60 s |
| Session length | up to 3600 s (default 300) |
| Blocker threshold | 1 to 5000 ms (default 20) |
| Profile artifact | 20 MB (`TACHYONPULSE_MAX_ARTIFACT_MB`). 200 unsaved windows kept per session (saved ones are kept) |
| Retained dumps | 100 (`TACHYONPULSE_MAX_DUMPS`) |
| Concurrency | one session per process, 2 concurrent captures |

Also visible under **Settings → Enforced limits**.
</details>

---

## API reference

Interactive OpenAPI docs: <http://127.0.0.1:8000/docs> while the API runs. Errors use
`{"error": {"code": "...", "message": "..."}}` with a stable code. Raw sampler stderr is logged server-side and never returned.

Start a session:

```json
POST /api/sessions
{ "pid": 4821, "mode": "async", "duration_seconds": 2, "sampling_rate": "1khz",
  "blocker_threshold_ms": 20, "max_session_seconds": 300 }
```

Use `"provider": "demo"` with no `pid` for synthetic data. If the target's Python version cannot be verified, resend with `"confirm_unverified": true`.

<details>
<summary><b>REST endpoints</b></summary>

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Status, version, sampler readiness, whether auth is required (no token needed) |
| GET | `/api/settings` | Effective limits and defaults |
| GET | `/api/processes` | Authorized Python processes |
| POST | `/api/sessions` | Validate the target and start a session (201) |
| GET | `/api/sessions`, `/api/sessions/{id}` | List or read sessions |
| POST | `/api/sessions/{id}/stop` | Idempotent stop |
| DELETE | `/api/sessions/{id}` | Delete a stopped session with its windows and alerts (409 while running). Dumps and reports are kept |
| GET | `/api/sessions/{id}/profiles`, `/alerts`, `/metrics` | Windows, alerts, process metrics |
| POST | `/api/sessions/{id}/load` | Attach request count, duration and p99 from an external load generator |
| GET | `/api/history` | Sessions joined with their last window and load results |
| GET | `/api/profiles/{id}`, `/api/profiles/{id}/analysis` | Stored profile, or the full analyzed view |
| GET | `/api/profiles/{id}/folded` | The profile as Tachyon collapsed text (for `d3-flame-graph` and other tools) |
| POST | `/api/profiles/import` | Store a folded profile `{name, folded, mode, rate_hz, duration_seconds}`, for example Commit A |
| POST | `/api/sessions/{id}/merge` | Whole-session profile: sum every stored window per call path into one saved profile, in a new session with provider `merge`. Returns `{profile_id, session_id, name, windows, total_samples}`. A running session merges the windows so far |
| GET, POST | `/api/profiles/saved`, `/api/profiles/{id}/save` | Saved profiles, save a window |
| DELETE | `/api/profiles/{id}` | Delete one window |
| POST | `/api/diff` | Compare two profiles: share change, and `regressions` with self time in ms per second (CPU time in `cpu` mode). 409 if mode or measurement differ |
| POST | `/api/dumps`, `/api/sessions/{id}/dump` | Manual one-shot dump: full thread tracebacks and asyncio await chains |
| GET | `/api/dumps`, `/api/dumps/{id}` | List and read dumps |
| DELETE | `/api/dumps/{id}` | Delete one dump |
| POST, GET, DELETE | `/api/health-targets` | Manage watchdog targets |
| POST, GET | `/api/processes/{pid}/traffic`, `/api/traffic`, `/api/traffic/{id}`, `/api/traffic/{id}/stop` | Live request recording |
| POST | `/api/processes/{pid}/routes`, `/api/processes/{pid}/probe` | Route discovery and probes |
| POST, GET | `/api/reports`, `/api/reports/{id}` | Create and download HTML or JSON reports, including application reports |
| DELETE | `/api/reports/{id}` | Delete one report |
| GET | `/api/alerts`, `/api/audit` | All alerts, audit log |
| POST | `/api/cleanup` | Delete data older than `older_than_days` now (default: `TACHYONPULSE_RETENTION_DAYS`) |
</details>

<details>
<summary><b>WebSocket protocol</b></summary>

| Endpoint | Content |
|---|---|
| `/ws/sessions/{id}` | Live updates for one session. The latest snapshot is replayed on connect. |
| `/ws/events` | Global events such as watchdog dumps |

Envelope: `{"v": 1, "type": ..., "session_id": ..., "sequence": n, "ts": ..., "data": ...}`.
Types: `session_started`, `snapshot`, `alert`, `dump`, `status`, `error`, `heartbeat`, `session_stopped`.
A `snapshot` arrives every window (2 s by default) and carries the window's sampled stacks (`data.stacks`, merged by call path,
top 1000) together with the analysis built from them.

Slow clients get their oldest snapshots coalesced and a `dropped_updates` count on the next snapshot. Alerts and status messages are kept.
Foreign `Origin` headers are rejected. With a token set, send `{"type": "auth", "token": "..."}` within 5 seconds. Tokens are never accepted in URLs.
</details>

<details>
<summary><b>Error codes and session states</b></summary>

| Code | HTTP | Meaning |
|---|---:|---|
| `ATTACH_DENIED` | 403 | Permission denied, or the process belongs to another user |
| `TARGET_NOT_FOUND` | 404 | No such PID |
| `TARGET_EXITED` | 502 | Process ended during capture |
| `TARGET_IDENTITY_CHANGED` | 409 | The PID now belongs to a different process |
| `INCOMPATIBLE_RUNTIME` | 422 | Not CPython, a launcher process, or a different Python version than the sampler |
| `UNVERIFIED_RUNTIME` | 409 | Version could not be established. Needs `confirm_unverified` |
| `SAMPLER_UNAVAILABLE` | 503 | Sampler interpreter lacks `profiling.sampling` (needs 3.15+) |
| `SESSION_ACTIVE` | 409 | A session already profiles this process |
| `CAPACITY` | 429 | Concurrent capture limit reached |
| `CAPTURE_TIMEOUT`, `CAPTURE_FAILED`, `PARSE_ERROR` | 502 | Sampler failures. Transient ones are retried up to 3 times with backoff |
| `INCOMPATIBLE_PROFILES` | 409 | Diff of different modes or measurements, or real against synthetic |
| `UNAUTHORIZED` | 401 | Missing or wrong token |
| `INVALID_REQUEST`, `NOT_FOUND`, `SYNTHETIC_SESSION`, `CAPTURE_BUSY` | 4xx | Validation and state errors |

Session states: `created → validating → running → stopping → completed | failed`.
After a restart, sessions that were running are marked `failed` with `SERVER_RESTART` instead of staying "running".
</details>

---

## Project structure

<details>
<summary><b>Repository layout</b></summary>

```text
tachyonpulse/
├── backend/                     FastAPI control plane (package: tachyonpulse)
│   └── tachyonpulse/
│       ├── api.py               REST + WebSocket routes, app factory
│       ├── cli.py               processes | attach | dump | compare | serve
│       ├── config.py            environment-driven settings
│       ├── errors.py            stable application error codes
│       ├── core/                process_manager, runtime_validator, session_manager
│       ├── samplers/            tachyon (real), demo (synthetic), base contract
│       ├── analysis/            normalizer, flamegraph, differential, blocker_detector,
│       │                        async_analyzer, thread_analyzer, pipeline
│       ├── monitoring/          dump_manager, health_watchdog, system_metrics, traffic observers
│       ├── streaming/           WebSocket hub with bounded queues
│       ├── storage/             SQLite database, repositories, gz artifact store
│       ├── reports/             html_exporter, json_exporter, application reports
│       ├── security/            optional token authentication
│       ├── models/              pydantic schemas
│       ├── recorder.py          ASGI route recorder (standard library only)
│       └── record_asgi.py       launcher that wraps an app with the recorder
├── frontend/                    React 18 + TypeScript + Vite + D3
│   └── src/
│       ├── components/          FlameGraph, flameLayout, Layout, charts, tables
│       ├── pages/               one file per dashboard page
│       ├── hooks/               useWebSocket (reconnect, stale detection), useProfiling
│       ├── theme/               ThemeProvider (light, dark, system)
│       ├── styles/              office.css (design tokens), dashboard.css, workspace.css
│       ├── api/client.ts        fetch wrapper with token and typed errors
│       └── types/profile.ts     mirrors the backend contract (schema_version 1)
├── demo_target/                 Chaotic FastAPI target with deliberate problems (CPython 3.15)
├── benchmarks/                  load_test.py, paired.py, results/
├── scripts/                     setup.ps1, example.py
├── database/                    mysql.sql, postgresql.sql, handoff notes
├── tests/                       unit/, integration/, fixtures/ (real Tachyon captures)
├── docs/                        research, project guide, API performance, verification, images/
└── data/                        runtime state (git-ignored): SQLite, profiles, dumps, reports
```
</details>

### Storage

The prototype persists locally under `data/`: `tachyonpulse.sqlite3` (WAL, foreign keys on, parameterized SQL, migrations),
`profiles/<id>.json.gz`, `dumps/<id>.txt`, `reports/<id>.html|json` and `example/`. Artifact names are generated IDs, never caller-supplied,
and files are written to a temp file then renamed atomically.

`database/mysql.sql` (application state and an outbox) and `database/postgresql.sql` (history, reports, comparisons, load results,
endpoint snapshots, audit events) are **schema only**, for a future connection API. The running app does not connect to either.
See [database/README.md](database/README.md).

---

## Testing

```powershell
# Backend: 51 tests (parser against real captures, analysis, hub, API, real attach)
.\.venv-backend\Scripts\python.exe -m pytest tests -c backend/pyproject.toml --rootdir . -rs

# Frontend: Vitest + Testing Library, then a type-checked production build
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build

# Browser end-to-end: the built dashboard, served by the real API, in a real browser (synthetic demo)
npx.cmd --prefix frontend playwright install chromium   # once; or set $env:PW_CHANNEL="chrome" or "msedge"
npm.cmd --prefix frontend run e2e
```

CI runs the backend on Windows (with the 3.15 sampler, so real-attach tests run), Ubuntu and macOS (Python 3.14 only:
real-attach and live-traffic tests skip there), plus the frontend tests, the build and the browser tests.

- `tests/fixtures/` holds real `--collapsed` captures from the demo target, so the parser is tested against actual output.
- `tests/integration/test_real_tachyon.py` starts the target on CPython 3.15, attaches, finds the hidden blocker, rejects a duplicate session,
  takes a dump, and confirms the target's PID never changed. It skips itself if `.venv` is missing.
- Detector tests include negative controls: async sleep, idle selector, and below-threshold work.
- The backend run prints one `StarletteDeprecationWarning` about `httpx` in `TestClient`. It is harmless.

## Benchmarks and verification

```powershell
# Concurrent traffic with p50/p95/p99 and throughput
.\.venv-backend\Scripts\python.exe benchmarks/load_test.py --base http://127.0.0.1:8001 --seconds 30 --concurrency 8

# Paired overhead experiment: alternating profiled and unprofiled runs
.\.venv-backend\Scripts\python.exe benchmarks/paired.py --seconds 5
```

The checked-in paired run (10 alternating pairs, 1 kHz async, 2 s windows) measured a median throughput change of **−3.21%** with a
bootstrap 95% interval of **−10.64% to +6.94%**. That interval is wider than the 2% target, so the result supports neither "under 2%" nor a
speedup. It excludes browser rendering and ran on a shared machine. Longer runs across modes and rates are needed before any production claim.
Full results and the real incident exercise: [docs/VERIFICATION.md](docs/VERIFICATION.md).

---

## Security and permissions

- **Local by default.** The API and Vite server bind to `127.0.0.1`. The dashboard exposes local process information, so keep both on loopback. If you must bind wider, set `TACHYONPULSE_TOKEN` and add TLS.
- **Authorization.** Only Python processes owned by your user are listed or accepted. The control plane refuses to profile itself. Being able to see a process is not authorization to profile it.
- **No shell.** The sampler starts from an argument list. Inputs are validated at the boundary: rate, window, PID, mode.
- **Sampler-only cancellation.** Stop, timeout and shutdown kill the sampler subprocess. The target is never signalled.
- **Non-blocking.** `--blocking`, which pauses the target, is never used.
- **Watchdog URLs** must be loopback `http(s)` with no embedded credentials, which prevents server-side request forgery.
- **Reports** escape every function name and path. HTML exports have no scripts or external requests and are served with a restrictive `Content-Security-Policy`.
- **Audit log** records session start and stop, dumps, saves, exports and watchdog events (see **Settings**).
- **Linux:** attaching to a same-user process may need Yama relaxed, for example `echo 0 | sudo tee /proc/sys/kernel/yama/ptrace_scope`, or `CAP_SYS_PTRACE`. Prefer the narrowest option. Do not run the whole web service as root.
- **macOS:** needs the debugging entitlement for `task_for_pid`.

---

## Troubleshooting

<details>
<summary><b>Common problems and fixes</b></summary>

| Symptom | Likely cause and fix |
|---|---|
| "Backend unreachable" banner | The API is not running on port 8000. Start it (Quick start, step 2). |
| "Real attach is unavailable" or `SAMPLER_UNAVAILABLE` | The sampler interpreter is not 3.15. Run `.\scripts\setup.ps1`, or set `TACHYONPULSE_TACHYON_PYTHON` to a CPython 3.15 `python.exe`. |
| `INCOMPATIBLE_RUNTIME` on a process that looks right | You picked the Windows venv **launcher**. Select its child. Or the target's Python minor version differs from the sampler's. |
| `UNVERIFIED_RUNTIME` | The version could not be read. If the target is trusted, resend with `confirm_unverified`. The UI does this when you select an unverified process. |
| `ATTACH_DENIED` | The process belongs to another user, or the OS blocked inspection. See [permissions](#security-and-permissions). |
| First snapshot takes a few seconds | One full capture window (default 2 s) plus analysis. The status bar shows the refresh gap. |
| "Empty window" banner | The target was idle, or the mode saw nothing running (for example `async` against a purely threaded app). |
| Blocker alerts say "unavailable" | Detection needs mode `async` (running tasks, wall clock). Other modes cannot attribute samples to the event loop. |
| `ImportError: DLL load failed ... _pydantic_core` | `.venv` is still on the 3.15.0a6 alpha. Recreate it on 3.15.3 (`uv self update`, then `.\scripts\setup.ps1`). |
| The sampler fails with an error inside another Python's `Lib` folder | A parent process set `PYTHONHOME`. TachyonPulse removes it when it starts the sampler; do the same in your own scripts. |
| `npm` blocked by PowerShell execution policy | Use `npm.cmd`, as in the commands above. |
| Port 5173 or 8000 already in use | The Vite config uses `strictPort`. Stop the other process, or change the port flags and `TACHYONPULSE_BACKEND` together. |
| `example.py` cannot connect | Both servers must be running, and the API must be reachable through `http://127.0.0.1:5173`. |
| Authenticated setup cannot load data | Set the same `TACHYONPULSE_TOKEN` for the API (and for `example.py`) and enter it in **Settings**. |
</details>

---

## Known limits

- **Dumps read threads, then tasks.** The two reads happen in one process a few milliseconds apart, without pausing the target, so they are not one atomic instant.
- **Samples are not durations.** Flame-graph width means observed frequency. Folded stacks drop ordering and timestamps, so a contiguous block can never be proven.
- **Detection is best-effort.** It cannot see spikes shorter than the sampling interval, and it does not assume work in thread pools blocks the loop.
- **Latency and throughput cannot come from stack samples.** They appear only when a load generator posts a result (`/api/sessions/{id}/load`), and show `n/a` otherwise.
- **Same minor version.** The sampler must run the target's Python minor version (3.15). Older targets are not supported.
- **Scope of validation.** Standard asyncio on one Uvicorn worker, on Windows. Other event loops, frameworks and platforms are untested.
- **Overhead is unproven.** See [Benchmarks](#benchmarks-and-verification).

## Roadmap

**Done in this prototype**
- [x] PID attach through Tachyon (async running and all, threads, CPU) with identity and runtime checks
- [x] Folded-stack normalizer, flame-graph compiler, normalized differential engine
- [x] Conservative blocker detector with negative controls
- [x] Live WebSocket streaming with bounded queues, reconnect and session resume
- [x] Dumps and health watchdog, HTML and JSON reports, optional token, audit log
- [x] Per-route request recording for FastAPI and Starlette
- [x] React dashboard with light and dark themes

**Not built yet**
- [ ] Rust and PyO3 aggregation engine (a Python reference is used)
- [ ] Opt-in `sys.monitoring` timing agent
- [ ] py-spy provider for older runtimes
- [ ] CI workflows and Linux or container deployment assets
- [ ] Live MySQL and PostgreSQL adapters, multi-user authorization
- [ ] Full benchmark matrix with confidence intervals across modes and rates

Static folded profiles use the `d3-flame-graph` package (**Folded Profile**). The live, async, thread and differential views use a
custom D3 renderer, because they need diff colours and widths, zoom that stays on the same frame across 2-second live refreshes,
and the dashboard's light and dark theme tokens.

---

## Further reading

| Document | Contents |
|---|---|
| [docs/project_context.md](docs/project_context.md) | Research notes: Tachyon, PEP 799 and 831, sampling trade-offs, risks, four-week plan |
| [docs/TachyonPulse_FULL_PROJECT_GUIDE.md](docs/TachyonPulse_FULL_PROJECT_GUIDE.md) | Full architecture, module guide, schemas, API and WebSocket contracts, roadmap |
| [docs/API_PERFORMANCE.md](docs/API_PERFORMANCE.md) | Recording route timing, privacy, reading the report |
| [docs/FEATURES.md](docs/FEATURES.md) | Each feature of the brief, where it lives, the test that proves it, and the remaining differences |
| [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md) | Test results, measured overhead and component timings |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | What was run, with measured results and caveats |
| [database/README.md](database/README.md) | MySQL and PostgreSQL schema handoff |

## License

No license has been chosen yet. Add a `LICENSE` file before sharing the code or accepting contributions.
