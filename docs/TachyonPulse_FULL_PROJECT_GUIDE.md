# TachyonPulse — Complete Project Architecture & Implementation Guide

**Domain:** Observability, Application Performance Monitoring (APM), Python Interpreter Internals  
**Project:** Zero-Overhead Production Async & Thread Profiler  
**Delivery plan:** Four weeks (28 days)  
**Architecture:** External statistical sampling, modular Python control plane, Rust analysis, React dashboard  
**Document status:** Implementation blueprint and starter code examples; not a verified production release.

> **Engineering accuracy:** “Zero-overhead” is the project vision, not a measured guarantee. External profiling avoids target-side tracing callbacks and code changes, but OS memory reads and competing sampler resources can affect throughput and latency. The acceptance goal is measured throughput degradation below 2% on documented workloads. Exact coroutine timing with `sys.monitoring` requires a separately enabled in-process agent. Do not claim this agent is non-instrumented.

## Table of contents

1. [Project vision and requirements](#1-project-vision-and-requirements)
2. [Complete system architecture](#2-complete-system-architecture)
3. [Technology stack](#3-technology-stack)
4. [Feature checklist](#4-feature-checklist)
5. [Repository structure](#5-repository-structure)
6. [Module implementation guide](#6-module-implementation-guide)
7. [Frontend dashboard](#7-frontend-dashboard)
8. [Database and storage](#8-database-and-storage)
9. [API and WebSocket contracts](#9-api-and-websocket-contracts)
10. [Four-week development roadmap](#10-four-week-development-roadmap)
11. [Benchmark and overhead audit](#11-benchmark-and-overhead-audit)
12. [Testing strategy](#12-testing-strategy)
13. [Security and deployment](#13-security-and-deployment)
14. [Local setup and first milestone](#14-local-setup-and-first-milestone)
15. [Final demonstration](#15-final-demonstration)
16. [Risks, acceptance criteria and technical contributions](#16-risks-acceptance-criteria-and-technical-contributions)
17. [References and implementation status](#17-references-and-implementation-status)

---

## 1. Project vision and requirements

### 1.1 Problem statement

Investigating performance problems in live Python services, especially mixed asyncio and multi-threaded backends, is difficult. Deterministic profilers such as `cProfile` add execution instrumentation and can impose significant workload-dependent overhead. In many production incidents it is undesirable or impossible to restart a service just to enable instrumentation. TachyonPulse should offer a non-instrumented PID-based diagnostic workflow with lightweight external sampling, async-aware inspection, differential analysis and browser-based visualization.

### 1.2 Use case

A senior SRE observes a sudden p99 latency spike in a FastAPI service with background worker threads. The engineer selects the running PID and starts TachyonPulse without modifying or restarting the target. Async-aware wall-clock sampling reveals a suspicious synchronous `json.loads()` call nested inside a coroutine. The engineer inspects the call path, saves a profile, fixes the bottleneck through an ordinary application release, and compares the before/after captures under equivalent traffic. If the service becomes unresponsive, an independent watchdog attempts to capture its thread and coroutine tracebacks for post-mortem analysis.

### 1.3 Goals and acceptance targets

| Requirement | Target / interpretation |
|---|---|
| Attach to a live PID | Compatible, authorized CPython process; no source changes or target restart |
| Target throughput degradation | Below 2% in repeatable benchmark configurations; not universally guaranteed |
| Dashboard refresh | Approximately every 2 seconds; measure processing gaps and end-to-end lag |
| Initial sampling frequency | 1 kHz requested; test 500 Hz and 2 kHz as well |
| Blocker threshold | Configurable; default 20 ms |
| Mid-project detection demo | Hidden 50 ms `time.sleep()` inside `async def` |
| Async task visibility | Running and suspended tasks where supported by the profiler |
| Thread visibility | Python stacks from OS threads; native frames only when separately supported/configured |
| Differential analysis | Compare compatible baseline and current profiles, normalized for sample counts |
| Hung-process capture | Automatic and manual snapshots with timestamps and reason |
| Reports | Standalone HTML and JSON exports |
| Deployment | Local, self-hosted first; restricted production agent boundary |

### 1.4 Interpreter internals and important limitations

- **PEP 799 / Tachyon:** CPython's `profiling.sampling` provides external statistical profiling, PID attachment, stack dumps and profile formats. Prefer the official profiler over implementing a custom remote interpreter memory reader.
- **PEP 831 / frame pointers:** Frame pointers improve system-level stack unwinding on supported builds. The PEP's measurements of the interpreter build choice do not prove TachyonPulse's end-to-end overhead. Python stack sampling and native C-stack unwinding are distinct capabilities.
- **`sys.monitoring`:** Python 3.12+ exposes execution-event callbacks inside an interpreter. It cannot be enabled as a purely external observation simply by registering callbacks in the profiler process. Keep it opt-in and separately benchmarked.
- **Sampling semantics:** A sample is an observation, not a function call count or exact duration. Folded stacks discard the order and individual sample timestamps. They cannot prove a single uninterrupted 50 ms block.
- **Async mode compatibility:** Keep async-aware and all-thread/native/CPU/GIL-filtered capture separate according to the installed profiler's documented capabilities. Do not combine incompatible flags.
- **Near-live versus continuous:** Repeated short capture windows may have gaps. Do not claim lossless raw streaming unless an appropriate timestamped streaming interface has been verified.
- **APM metrics:** CPU and memory can be measured externally. HTTP request throughput and p99 latency require a load generator, external telemetry or existing application metrics; they cannot be derived exactly from stack samples alone.
- **Version and platform:** Check the installed CPython version, standard/free-threaded build compatibility, OS permissions and exact CLI flags before attaching. Use the target-compatible interpreter executable. Linux is the proposed first production deployment target; Windows is a convenient development environment.

## 2. Complete system architecture

### 2.1 Logical architecture

```mermaid
flowchart TB
    UI[React + TypeScript + D3 Dashboard]
    API[FastAPI REST and WebSocket Control Plane]
    PM[Process discovery and validation]
    SM[Session manager]
    WD[Health watchdog]
    WS[WebSocket hub]
    S[Authorized external sampler worker]
    T[Tachyon adapter]
    P[Optional py-spy adapter]
    D[Demo adapter: synthetic only]
    TARGET[Running CPython target: FastAPI, asyncio, threads]
    N[Stack normalizer and task/thread analyzer]
    B[Potential-blocker detector]
    R[Python / Rust aggregation and differential engine]
    DB[(SQLite metadata)]
    FS[(Binary profiles, JSON, dumps, reports)]
    AG[Optional in-process sys.monitoring agent]
    UI <-->|REST and WebSocket| API
    API --> PM
    API --> SM
    API --> WD
    API --> WS
    PM --> S
    SM --> S
    WD -->|Authorized dump request| S
    S --> T
    S --> P
    S --> D
    T <-->|OS-level process inspection| TARGET
    P <-->|OS-level process inspection| TARGET
    T --> N
    P --> N
    D --> N
    N --> B
    N --> R
    B --> WS
    R --> WS
    R --> DB
    R --> FS
    SM --> DB
    WD --> FS
    AG -. Optional instrumented telemetry .-> B
    TARGET -. Explicitly enabled only .-> AG
    WS --> UI
```

### 2.2 Layers and responsibilities

| Layer | Modules | Responsibility |
|---|---|---|
| Presentation | React, D3, TypeScript | Live graphs, filters, controls, task/thread inspectors, reports |
| Control plane | FastAPI, session/process managers | Validate requests, manage sessions, schedule capture, expose REST |
| Sampling | Tachyon, optional py-spy, demo provider | Collect stack observations from authorized targets |
| Analysis | Normalizer, blocker detector, Python/Rust compiler | Parse samples, aggregate paths, calculate changes, infer potential blockers |
| Streaming | WebSocket manager | Broadcast snapshots, alerts and status without blocking captures |
| Monitoring | Health watchdog, dump manager, system metrics | Detect unresponsiveness, save diagnostics, collect process metrics |
| Storage | SQLite, filesystem | Persist sessions, profiles, dumps and metadata |
| Security | Authentication, authorization, audit | Restrict process access and resource usage |

Build a **modular monolith** first. Do not split the control plane into unnecessary microservices. The privileged sampler can later be isolated as a restricted local IPC worker while keeping the web API unprivileged.

### 2.3 End-to-end data flow

1. The SRE discovers or enters an authorized PID.
2. Preflight verifies process identity (host, PID, creation time), supported runtime/build and inspection permissions.
3. The session manager launches the selected sampler using validated arguments without a shell.
4. The sampler captures one profile window and returns a result, diagnostics and timing metadata.
5. The normalizer converts output into canonical root-to-leaf stack records.
6. The analyzer calculates self/inclusive counts, hotspots, task/thread context and conservative blocker hints.
7. Profile metadata and bounded artifacts are persisted; the WebSocket hub broadcasts a complete snapshot.
8. The dashboard updates without refreshing the page.
9. A user can stop the session, save a snapshot, compare profiles, inspect dumps or export a report.
10. A separate watchdog can request a diagnostic dump after configured health failures, subject to permissions and cooldown.

## 3. Technology stack

| Component | Technology |
|---|---|
| Interpreter / target | CPython 3.15 compatible build |
| External profiler | `profiling.sampling` (Tachyon) |
| Optional older-runtime provider | py-spy; do not assume async feature parity |
| In-process extension | `sys.monitoring` |
| Backend | Python, FastAPI, Uvicorn |
| Validation / process access | Pydantic, psutil, asyncio subprocess |
| Analysis reference | Python dictionaries and prefix trees |
| High-performance analysis | Rust, PyO3, Maturin |
| Frontend | React, TypeScript, Vite |
| Visualization / styling | D3, d3-flame-graph, Tailwind CSS (optional) |
| Routing / HTTP client | React Router, Fetch or Axios |
| Live transport | WebSockets |
| Storage | SQLite, binary files, compressed JSON |
| Load testing | HTTPX, Locust or k6 |
| Tests | pytest, Vitest, Cargo test |
| CI | GitHub Actions |
| Version control | Git / GitHub |
| Deployment | Linux host; containers where process permissions and namespace boundaries allow |

Pin the versions actually tested using dependency lockfiles. If third-party libraries do not yet support the required CPython build, run the ordinary control plane on a supported runtime and configure a separate matching executable for the Tachyon subprocess. Consider a Rust subprocess/IPC interface if PyO3 support for the selected interpreter build is unavailable.

## 4. Feature checklist

### 4.1 External sampling engine

- [ ] Authorized Python process discovery.
- [ ] Manual PID attachment.
- [ ] Process ownership, identity, runtime/build and permission validation.
- [ ] External non-blocking sampling; no silent fallback to a blocking mode.
- [ ] Sampling rate, capture window, session duration and mode controls.
- [ ] Start/stop/cancel lifecycle and actionable errors.
- [ ] Demo fixtures visibly marked synthetic; optional py-spy provider.

### 4.2 Async and thread intelligence

- [ ] Async-aware logical stack and await-chain reconstruction.
- [ ] Running-task profiles and supported suspended-task inspection.
- [ ] Multi-thread Python stack profiling and thread identifiers when available.
- [ ] Separate CPU, wall-clock, GIL and native options where supported.
- [ ] Potential event-loop blocker detection, configurable threshold and evidence.
- [ ] Negative controls for async sleep and work offloaded to threads.
- [ ] Opt-in `sys.monitoring` timing agent, clearly distinguished from external mode.

### 4.3 Analysis and visualization

- [ ] Folded-stack parsing, aggregation and canonical schema.
- [ ] Self/inclusive counts, hotspot ranking and searchable call paths.
- [ ] Flamegraph tree compilation, zoom, tooltips and filtering.
- [ ] Normalized baseline/current comparison and differential flamegraph.
- [ ] Rust large-profile aggregation and equivalence tests against Python.
- [ ] WebSocket snapshots, sequence numbers, reconnect and backpressure.
- [ ] Dashboard overview, live profiler, task/thread inspectors, alerts, history and reports.
- [ ] CPU, memory and externally sourced request latency/throughput metrics.

### 4.4 Diagnostics, quality and production hardening

- [ ] Manual and health-timeout-triggered thread/async dumps.
- [ ] Persistent snapshots, session metadata, report generation.
- [ ] Standalone HTML and JSON export.
- [ ] Local binding, authentication, authorization, audit and retention.
- [ ] Rate, duration, concurrency, output and storage limits.
- [ ] Repeated performance benchmarks and confidence intervals.
- [ ] Unit, integration, security, recovery and frontend tests.
- [ ] Documentation, reproducible setup, CI and final incident demonstration.

## 5. Repository structure

Create directories as milestones require them; do not create dozens of empty modules up front. Adapt the existing prototype layout if its source becomes available rather than duplicating packages.

```text
TachyonPulse/
├── backend/
│   ├── pyproject.toml
│   └── tachyonpulse/
│       ├── __init__.py
│       ├── api.py
│       ├── cli.py
│       ├── config.py
│       ├── core/
│       │   ├── process_manager.py
│       │   ├── session_manager.py
│       │   └── runtime_validator.py
│       ├── samplers/
│       │   ├── base.py
│       │   ├── tachyon.py
│       │   ├── pyspy.py
│       │   └── demo.py
│       ├── analysis/
│       │   ├── normalizer.py
│       │   ├── async_analyzer.py
│       │   ├── thread_analyzer.py
│       │   ├── blocker_detector.py
│       │   ├── flamegraph.py
│       │   └── differential.py
│       ├── monitoring/
│       │   ├── health_watchdog.py
│       │   ├── dump_manager.py
│       │   └── system_metrics.py
│       ├── streaming/
│       │   ├── websocket_manager.py
│       │   └── broadcaster.py
│       ├── storage/
│       │   ├── database.py
│       │   ├── repositories.py
│       │   └── profile_store.py
│       ├── reports/
│       │   ├── html_exporter.py
│       │   └── json_exporter.py
│       ├── models/
│       │   ├── profile.py
│       │   ├── session.py
│       │   └── alert.py
│       └── security/
│           ├── permissions.py
│           ├── authentication.py
│           └── audit.py
├── agent/
│   └── monitoring_agent.py
├── rust-engine/
│   ├── Cargo.toml
│   ├── pyproject.toml
│   └── src/
│       ├── lib.rs
│       ├── aggregator.rs
│       ├── folded.rs
│       └── differential.rs
├── frontend/
│   ├── package.json
│   └── src/
│       ├── App.tsx
│       ├── components/
│       │   ├── FlameGraph.tsx
│       │   ├── DiffFlameGraph.tsx
│       │   ├── ProcessSelector.tsx
│       │   ├── ThreadTable.tsx
│       │   ├── AsyncTaskTree.tsx
│       │   ├── AlertPanel.tsx
│       │   └── MetricsChart.tsx
│       ├── pages/
│       │   ├── Overview.tsx
│       │   ├── LiveProfiler.tsx
│       │   ├── ThreadInspector.tsx
│       │   ├── AsyncInspector.tsx
│       │   ├── Differential.tsx
│       │   ├── Snapshots.tsx
│       │   ├── Reports.tsx
│       │   └── Settings.tsx
│       ├── hooks/
│       │   ├── useWebSocket.ts
│       │   └── useProfiling.ts
│       ├── api/client.ts
│       └── types/profile.ts
├── demo_target/
│   ├── __init__.py
│   ├── app.py
│   └── workloads.py
├── benchmarks/
│   ├── load_test.py
│   ├── overhead_test.py
│   └── results/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── fixtures/
│   └── performance/
├── data/
│   ├── profiles/
│   ├── dumps/
│   └── reports/
├── docs/
│   ├── ARCHITECTURE.md
│   ├── API.md
│   └── BENCHMARKS.md
├── .github/workflows/ci.yml
├── .gitignore
├── .env.example
├── docker-compose.yml
└── README.md
```

## 6. Module implementation guide

### Module 1 — Target workload simulator

Create a separate FastAPI process containing deliberately reproducible performance problems. Use one Uvicorn worker and the standard asyncio event loop initially so PID attribution and async compatibility are easy to validate. Do not expose these intentionally slow endpoints outside a controlled development environment.

| Endpoint | Behavior / expected evidence |
|---|---|
| `/health` | Return PID and health status |
| `/fast` | Normal async sleep and rapid response |
| `/block` | `time.sleep(0.05)` inside `async def`; suspected event-loop blocker |
| `/cpu` | CPU-heavy Python loop; CPU and wall-clock hotspot |
| `/json` | Synchronous JSON parsing nested inside a coroutine |
| `/threaded` | Offloaded synchronous sleep; thread evidence, not an event-loop blocker |
| `/leak` | Bounded retained allocations; RSS trend demonstration, not heap profiling |
| `/hang` | Five-second simulated temporary unresponsiveness |
| `/fix` | Non-blocking equivalent of `/block` |

**File: `demo_target/app.py`**

```python
import asyncio
import json
import os
import time

from fastapi import FastAPI

app = FastAPI(title="TachyonPulse Target")
PAYLOAD = json.dumps(list(range(250_000)))
memory_cache = []


@app.get("/health")
async def health():
    return {"status": "healthy", "pid": os.getpid()}


@app.get("/fast")
async def fast():
    await asyncio.sleep(0.005)
    return {"status": "ok"}


@app.get("/block")
async def block():
    time.sleep(0.05)
    return {"status": "blocked"}


@app.get("/cpu")
async def cpu():
    result = sum(i * i for i in range(1_000_000))
    return {"result": result}


def parse_payload():
    return json.loads(PAYLOAD)


async def process_request():
    return parse_payload()


@app.get("/json")
async def json_endpoint():
    result = await process_request()
    return {"items": len(result)}


@app.get("/threaded")
async def threaded():
    await asyncio.to_thread(time.sleep, 0.05)
    return {"status": "thread completed"}


@app.get("/leak")
async def leak():
    if len(memory_cache) < 100:
        memory_cache.append(bytearray(1_000_000))
    return {"allocated_blocks": len(memory_cache)}


@app.get("/hang")
async def hang():
    time.sleep(5)
    return {"status": "recovered"}


@app.get("/fix")
async def fix():
    await asyncio.sleep(0.05)
    return {"status": "non-blocking"}
```

**Why the bug matters:** `time.sleep()` blocks the event-loop thread even though the route is declared async; other tasks cannot progress during that sleep. `await asyncio.sleep()` suspends the current coroutine and permits other tasks to execute. Offloading a blocking operation to a thread can avoid blocking the loop, but CPU-bound Python work may still contend for the GIL on standard builds. Measure the behavior rather than assuming every offload improves latency.

```text
Illustrative scheduling timeline (ms):

Blocking sleep:
A  |========== event loop blocked 0–50 ms =========| done
B       |------------- waiting -------------------| run
C                |---------- waiting -------------|    run

Async sleep:
A  |---------- suspended; loop available ---------| run
B       |run|
C                |run|
```

**Acceptance:** Reproduce latency with concurrent traffic; `/health` returns the actual PID; memory growth is bounded; target is independently runnable. Extend the demo with persistent background worker threads, named tasks, nested awaits, cancellation and task groups for test coverage.

### Module 2 — External PID attachment engine

**Files:** `core/process_manager.py`, `core/runtime_validator.py`, `samplers/base.py`, `samplers/tachyon.py`, `samplers/demo.py`, optional `samplers/pyspy.py`.

#### 2A. Manual proof before coding

```powershell
py -3.15 --version
py -3.15 -m profiling.sampling --help
py -3.15 -m profiling.sampling attach --help
py -3.15 -m profiling.sampling dump --help
py -3.15 -m profiling.sampling replay --help
```

The following are planned CLI invocations from the architecture. Check the exact flags, duration/rate syntax and output format against the installed interpreter's help; these commands have not been executed as part of this document creation. Replace PID `4821` with your authorized target PID.

```bash
# Wall-clock sampling, folded stack file
python -m profiling.sampling attach -d 5 -r 1khz --collapsed -o stacks.txt 4821

# Running async tasks
python -m profiling.sampling attach -d 5 --async-aware --async-mode=running --collapsed -o async.txt 4821

# All-thread CPU sampling
python -m profiling.sampling attach -d 5 --all-threads --mode=cpu --collapsed -o threads.txt 4821

# Record a binary capture and replay as HTML
python -m profiling.sampling attach -d 5 --binary -o profile.bin 4821
python -m profiling.sampling replay --flamegraph -o profile.html profile.bin
```

Use explicit output paths; do not assume stdout contains the folded profile. Preserve stderr for restricted diagnostics. Confirm that capture succeeds while the target continues serving requests. Validate whether the tool's default mode is wall-clock for the selected version, or explicitly request it using documented flags.

#### 2B. Provider contract

```python
from typing import Protocol


class Sampler(Protocol):
    async def capture(self, target, config):
        """Return a CaptureResult with metadata and profile data."""
        ...
```

Define typed `Target`, `CaptureConfig`, `CaptureResult` and `CaptureError` models. Target identity must include host and creation time, not PID alone. Capture results include provider, runtime/build, capture start/end, requested and effective sampling rate when available, mode, output artifacts, sample counts and diagnostics. Use explicit capability reporting rather than pretending all providers support all modes.

#### 2C. Initial asynchronous wrapper

**File: `backend/tachyonpulse/samplers/tachyon.py`**

```python
import asyncio
import os
import sys
import tempfile
from pathlib import Path

import psutil


async def capture_process(
    pid: int,
    duration: int = 2,
    rate: int = 1000,
    mode: str = "async",
) -> str:
    if pid <= 0 or pid == os.getpid():
        raise ValueError("Invalid target PID")
    if not psutil.pid_exists(pid):
        raise ProcessLookupError("Target not found")
    if not 1 <= duration <= 60:
        raise ValueError("Invalid capture duration")
    if not 100 <= rate <= 2000:
        raise ValueError("Invalid sampling rate")
    if mode not in {"async", "threads", "cpu"}:
        raise ValueError("Unsupported mode")

    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "profile.txt"
        command = [
            sys.executable, "-m", "profiling.sampling", "attach",
            "-d", str(duration), "-r", str(rate),
            "--collapsed", "-o", str(output),
        ]
        if mode == "async":
            command += ["--async-aware", "--async-mode=running"]
        elif mode == "threads":
            command += ["--all-threads"]
        else:
            command += ["--all-threads", "--mode=cpu"]
        command.append(str(pid))

        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(
                process.communicate(), timeout=duration + 15,
            )
        except (asyncio.TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await process.communicate()
            raise

        if process.returncode != 0:
            raise RuntimeError(stderr.decode(errors="replace"))
        if not output.exists():
            raise RuntimeError("Profile output missing")
        return output.read_text(encoding="utf-8")
```

**Scope:** This is a local development example, not a production-safe endpoint. It assumes the backend executable matches the target. Before exposing it, implement a matching interpreter registry, ownership and allowlist checks, PID creation-time revalidation, bounded subprocess output, private temp directories, output-size checks, session locks, cancellation cleanup and sanitized error messages. Offload large blocking disk reads and processing from the backend event loop. Do not run the entire web service with broad debug privileges.

#### 2D. Process inventory and CLI

Use `psutil.process_iter()` with a minimal attribute list and catch `NoSuchProcess`/`AccessDenied`. Do not assume process names prove CPython version or that permission to inspect a process proves authorization to profile it. Resolve the target executable and build safely; if compatibility cannot be established, report unknown and require authorized preflight confirmation. Recheck creation time immediately before capture. Handle PID reuse and target exit.

Proposed CLI (implement with argparse or Typer):

```text
tachyonpulse processes
tachyonpulse attach PID --mode async --rate 1000 --duration 10
tachyonpulse dump PID --mode threads
tachyonpulse compare BASELINE_ID CURRENT_ID
tachyonpulse serve --host 127.0.0.1 --port 8000
```

Demo mode returns deterministic synthetic data and is never an automatic fallback for real attach failures. Py-spy can be evaluated for other supported Python versions but its capabilities and profile semantics must be explicit.

**Acceptance:** A real authorized PID yields a known call path and remains running; permission denied, incompatible runtime, missing sampler, timeout and target exit have distinct errors.

### Module 3 — Async-aware and thread analysis

A physical OS-thread stack can reveal the interpreter/event-loop execution path; logical task stacks add coroutine relationships and await chains. Preserve profiler-provided task markers and metadata, not invented task IDs or reconstructed relationships absent from the data.

```mermaid
flowchart LR
    subgraph Physical[Physical thread stack]
        A[Main thread] --> B[asyncio.run] --> C[_run_once] --> D[Task execution] --> E[parse_payload]
    end
    subgraph Logical[Logical async stack]
        F[Request task] --> G[json_endpoint] --> H[process_request] --> I[parse_payload] --> J[json.loads]
    end
```

| Mode | Purpose | Notes |
|---|---|---|
| Async running | Executing coroutine/task paths | Default for suspected blockers; wall-clock |
| Async all | Running and suspended tasks | Waiting task presence is not blocker evidence |
| Thread wall | Active, sleeping and waiting threads | Separate all-thread capture |
| Thread CPU | Computation hotspots | Excludes some wall-clock waiting work |
| Thread GIL | GIL-related analysis | Interpret only on compatible standard builds |
| Native | Native frames where supported | Separate compatibility check; Python thread stacks are not full native stacks |

Implement `async_analyzer.py` and `thread_analyzer.py` to parse and preserve documented format-specific markers. Record optional identifiers, names, state and timestamps as nullable fields. If an aggregate output does not preserve identity, show aggregate call paths rather than a fabricated live task inventory. Use separate supported dump output when detailed inspection is needed. Validate standard asyncio first; mark custom event loops or other async frameworks unsupported until tested.

**Acceptance:** Demonstrate nested coroutine calls, normal suspended tasks, thread pool activity and task cancellation with a correct indication of what the profiler actually observed.

### Module 4 — Event-loop blocker detector

#### 4A. External statistical path (default)

```mermaid
flowchart TD
    A[Wall-clock async running profile] --> B[Identify executing task context]
    B --> C[Find suspicious synchronous or CPU-heavy call paths]
    C --> D[Calculate observed sample weight]
    D --> E[Correlate with external latency and health evidence]
    E --> F[Potential-blocker alert with confidence and limitations]
```

Suspicious operations include synchronous sleep, synchronous file/network I/O, large JSON parsing, CPU-heavy loops and lock acquisition on an event-loop thread. Normal suspended awaits, idle selector polling and worker-thread sleeps must not automatically trigger alerts.

For a single observed running task at a known effective sampling rate, `count / rate * 1000` can approximate cumulative observed milliseconds over the window. Do not use this as exact time if the rate, observation scope or weighting is unknown. All-task sampling may produce multiple observations per tick, so this simple formula is not generally valid there. A folded stack with 50 observations at 1 kHz could represent one long event or multiple short events. Report cumulative sample evidence, not a measured contiguous execution span.

Starter algorithm (pseudocode):

```text
if provider supports running-task wall-clock sampling:
    for each normalized call path in verified task context:
        find synchronous-looking leaf or ancestor
        calculate estimated cumulative observation weight if valid
        if threshold and sufficient evidence are met:
            emit potential-blocker alert with stack, counts, window,
            rate, confidence and source
else:
    report blocker detection unavailable for this capture mode
```

Investigate timestamped profile exports (such as Gecko if available) before attempting chronological analysis. Require timestamps, scope, identity and gap information; do not infer uninterrupted duration across missing observations. Improve the detector with controlled negative cases and explicit confidence, not just a list of function names.

Proposed alert schema:

```json
{
  "type": "potential_blocker",
  "source": "external_sampling",
  "confidence": "low",
  "stack": ["json_endpoint", "process_request", "json.loads"],
  "observed_samples": 48,
  "threshold_ms": 20,
  "estimated_observed_ms": null,
  "contiguous_duration_proven": false,
  "evidence": "Synchronous-looking work observed in a running asyncio task"
}
```

#### 4B. Optional instrumented `sys.monitoring` agent

**File:** `agent/monitoring_agent.py`. Enable explicitly inside the application through an agent import or another authorized integration. This mode has separate deployment and overhead requirements.

| Event | Purpose |
|---|---|
| `PY_START` | Observe a Python execution start |
| `PY_RESUME` | Observe coroutine/generator resumption |
| `PY_YIELD` | Observe suspension |
| `PY_RETURN` | Observe normal completion |
| `PY_UNWIND` | Observe exceptional exit |
| `CALL` | Observe selected synchronous calls |
| `C_RETURN`, `C_RAISE` | Observe selected C-call completion/failure |

Reserve an available tool ID (0–5), register callbacks, enable only necessary events for chosen code objects or scopes, use `time.monotonic_ns()` or `perf_counter_ns()`, and track real frame/task/thread identity. The event callback signatures depend on event type; code objects alone do not uniquely identify concurrently executing coroutine instances. Handle recursion, cancellation, unwinding, nested calls and C-call pairing. Avoid double-counting nested active intervals. `CALL` configuration governs associated C-return/raise events; consult the documentation before enabling events. Keep callback work minimal; place telemetry in a bounded buffer outside the hot path. On shutdown clear event masks, unregister callbacks and free only the tool ID owned by the agent.

A more precise measured active segment may include scheduler/OS delays, and it is not the same as CPU time. Correlate with independent event-loop-lag instrumentation where enabled. Document coverage limitations and benchmark this agent separately from the zero-code-change path.

**Acceptance:** Repeated `/block` calls generate a supported potential-blocker alert, `/fix` and `/threaded` are negative controls. Optional agent records timed segments around a controlled 50 ms sleep and handles exceptions; never market aggregate external detection as exact timing.

### Module 5 — Folded-stack normalizer and flamegraph compiler

Example folded stacks:

```text
main;process_request;validate_order 120
main;process_request;parse_json 300
main;process_request;database_query 80
```

**File: `analysis/normalizer.py`**

```python
from collections import defaultdict


def parse_folded_stacks(text: str):
    stacks = defaultdict(int)
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        path, count = line.rsplit(maxsplit=1)
        samples = int(count)
        frames = tuple(path.split(";"))
        if samples < 0 or not all(frames):
            raise ValueError("Invalid stack entry")
        stacks[frames] += samples
    return dict(stacks)
```

This parser illustrates integer-weight folded input. Confirm real provider output, escaping rules, unit and count semantics. Add bounded line length, depth, maximum count, input size and malformed-row handling. Do not silently discard malformed samples. Keep root-to-leaf order, source file/line when present, and task/thread markers. Use stable frame identity for comparisons; avoid unstable addresses or task IDs when comparing deployments.

The flamegraph uses a prefix tree: each stack increments inclusive counts on every visited node and self count only on its terminal node.

**File: `analysis/flamegraph.py` (reference implementation)**

```python
def build_flamegraph(stacks):
    def node(name):
        return {"name": name, "value": 0, "self": 0, "children": {}}

    root = node("root")
    for frames, count in stacks.items():
        if count < 0 or not frames:
            raise ValueError("Invalid stack")
        current = root
        current["value"] += count
        for frame in frames:
            current = current["children"].setdefault(frame, node(frame))
            current["value"] += count
        current["self"] += count

    def serialize(n):
        return {**n, "children": [serialize(c) for c in n["children"].values()]}

    return serialize(root)
```

For production, bound recursion/depth or use iterative serialization. Adapt the node schema and self/inclusive value convention to the chosen D3 library configuration; avoid double-counting inclusive values. Example flamegraph weights:

```text
                   parse_json 60%       validate_order 24%    db 16%
                  [===================][=======][====]
                  [            process_request        ]
                  [                   main            ]
```

Width represents sampled weight, not chronological time. Provide tooltips with full call path, self and inclusive counts, share and measurement mode. Add zoom, search, clear/reset and filters.

**Acceptance:** Sum of leaf self counts equals total sample weight; duplicate paths merge correctly; normalized output renders accurately.

### Module 6 — Differential flamegraph and Rust engine

Raw counts cannot be compared directly when capture durations, sample rates or observed scopes differ. Compare compatible profile shares as the initial metric.

```text
baseline_share = baseline_path_count / baseline_total
current_share  = current_path_count / current_total
delta_pp       = 100 * (current_share - baseline_share)
```

| Function | Baseline | Current | Change |
|---|---:|---:|---:|
| parse_json | 20% | 45% | +25 percentage points |
| validate_order | 30% | 25% | -5 percentage points |
| database_query | 35% | 20% | -15 percentage points |
| Other | 15% | 10% | -5 percentage points |

Illustrative values only. A higher share is not necessarily an absolute regression; another function may have become cheaper. Compare equivalent workloads and report CPU/wall-clock rate or per-request metrics where valid denominators are available. Distinguish percentage points from relative percentage changes.

**File: `analysis/differential.py`**

```python
def compare_profiles(baseline, current):
    total_a = sum(baseline.values())
    total_b = sum(current.values())
    if total_a == 0 or total_b == 0:
        raise ValueError("Cannot compare empty profiles")

    results = []
    for stack in baseline.keys() | current.keys():
        a = baseline.get(stack, 0) / total_a
        b = current.get(stack, 0) / total_b
        results.append({
            "stack": list(stack),
            "baseline_pct": a * 100,
            "current_pct": b * 100,
            "delta_pp": (b - a) * 100,
        })
    return sorted(results, key=lambda item: (-abs(item["delta_pp"]), item["stack"]))
```

Validate non-negative finite weights, matching scope, mode, units and compatible canonicalization before calling this function. Show both counts and normalized weights. Handle added/removed frames. Use non-negative widths in differential graphs (e.g. union/max or current weight with a separate removed-path view), and encode signed delta using color. Include a neutral range, tooltip and legend; never use a negative rectangle width.

#### Rust integration

```mermaid
flowchart LR
    A[Python capture and validation] --> B[PyO3 / Maturin boundary]
    B --> C[Rust stack interning and HashMap aggregation]
    C --> D[Prefix tree and normalized diff]
    D --> E[Provider-neutral results]
    E --> F[React dashboard]
```

Implement a Python reference first, then Rust equivalents of `aggregate_stacks()`, `merge_profiles()`, `build_flamegraph()` and `compare_profiles()`. Rust should intern repeated frame strings, use checked integer arithmetic (e.g. `u64` counts), enforce size/depth bounds, and release the GIL for pure Rust computation where the binding API permits. Avoid unnecessary Python/Rust copying. Use deterministic output ordering and compare numerical results with an appropriate tolerance.

```bash
# Install Rust using rustup first; confirm target interpreter support.
python -m pip install maturin
maturin init --bindings pyo3 rust-engine
cd rust-engine
maturin develop --release
cargo test
```

Check the installed Maturin syntax and supported PyO3 versions. If extension builds are blocked by interpreter compatibility, use a stable-runtime control plane or a Rust CLI with a bounded file/JSON protocol. Benchmark Python and Rust at 10k, 100k and 1M+ raw observations, including parsing, interop and end-to-end cost; only claim measured speedups.

**Acceptance:** Python and Rust return equivalent results for duplicate stacks, missing paths, unequal sample totals and large datasets. A controlled before/after application change is visible in the differential view.

### Module 7 — Session manager and live streaming

```mermaid
sequenceDiagram
    participant UI as React
    participant API as FastAPI
    participant S as Sampler
    participant DB as Storage
    UI->>API: POST /api/sessions
    API->>API: Validate target and authorize
    API-->>UI: Session ID
    UI->>API: WebSocket connect
    loop Until stopped / deadline / error
        API->>S: Capture bounded window
        S-->>API: Output and diagnostics
        API->>API: Normalize and analyze
        API->>DB: Save snapshot metadata and artifact
        API-->>UI: Snapshot with sequence number
    end
    UI->>API: POST /api/sessions/id/stop
    API->>S: Cancel sampler only
    API-->>UI: session_stopped
```

Architectural pseudocode:

```python
while session.is_running:
    profile = await sampler.capture(config)
    normalized = normalize(profile)
    alerts = detect_blockers(normalized)
    await storage.save(normalized)
    await broadcaster.publish(normalized, alerts)
```

Use approximately 2-second capture windows with no unnecessary extra sleep. Account for startup, parsing and storage gaps; measure actual refresh interval. A more advanced continuous collector should be based on a verified supported interface, not an assumed raw-stream API.

Implementation requirements:

- One controlled capture per target identity by default; use a per-target lock and global concurrency limit.
- Separate window duration from maximum session duration and session deadline.
- Keep analysis and disk I/O off the backend's event loop when expensive.
- Use bounded per-client queues; coalesce outdated snapshots for slow clients while retaining important status/alert records. Never block sampling on a browser socket.
- Include sequence numbers, timestamps, schema version and capture metadata. On reconnect, fetch the latest full snapshot and reconcile missed alerts through REST.
- Heartbeats, reconnect with bounded exponential backoff, cleanup on disconnect, graceful server shutdown.
- On session stop, cancel and reap the sampler subprocess; never kill the target application.
- Persist a failure reason, allow explicit retries and avoid retry storms. Handle empty/partial captures explicitly.

**Acceptance:** A connected browser updates automatically, a disconnect does not halt capture, stopping a session leaves the target alive, and dropped updates are visible rather than hidden.

### Module 8 — Hung-process diagnostics and metrics

The watchdog must run independently of the target application's event loop. It monitors an explicitly configured, authorized endpoint that is associated with the target PID/worker identity.

```mermaid
flowchart TD
    A[Independent HTTP health check] --> B{Timeout or failure?}
    B -->|No| C[Reset failure counter]
    C --> A
    B -->|Yes| D{Consecutive threshold and cooldown satisfied?}
    D -->|No| A
    D -->|Yes| E[Validate process identity and permissions]
    E --> F[Request bounded thread dump]
    F --> G[Request compatible async dump separately]
    G --> H[Save captures, errors, timestamps and reason]
    H --> I[Broadcast alert and start cooldown]
    I --> A
```

Example commands (validate flags using local help):

```bash
python -m profiling.sampling dump --all-threads 4821
python -m profiling.sampling dump --async-aware --async-mode=all 4821
```

The captures are distinct observations, not a simultaneous atomic view. A hung process may exit or resist inspection; report dump failure honestly. Avoid options that pause a production target unless a separately authorized diagnostic mode explicitly permits them. Coordinate dumps with active sessions and enforce timeouts and cooldown.

| Watchdog setting | Suggested development default |
|---|---:|
| Health interval | 2 seconds |
| HTTP timeout | 500 ms |
| Consecutive failures | 2 |
| Cooldown | 60 seconds |
| Maximum retained dumps | 100, plus disk quota |

Persist target identity, timestamp, reason, health error, capture mode, thread/coroutine text or structured data, result status and artifact reference. Start with a manual dump action before enabling automated triggers. Configure a long enough simulated hang to reliably exercise the policy; five seconds may be borderline with the check schedule and capture startup costs.

Use psutil for CPU/RSS/thread counts, with the CPU measurement interval and normalization documented. Use a load generator or existing metrics for HTTP throughput/latency. Mark unavailable metrics as unavailable; stack samples are not HTTP traces or heap allocation profiles.

**Acceptance:** A controlled temporary hang produces an independent timeout, an attempted dump, a stored diagnostic artifact (or explicit failure), a dashboard alert and no repeated dump storm.

## 7. Frontend dashboard

### 7.1 Dashboard layout

The UI should be an investigation console, not simply a graph page. Keep the provider, PID, measurement mode, sampling rate and capture timestamps visible. Label synthetic data prominently. Empty profiles, missing fields, stale snapshots and errors deserve explicit UI states.

```text
┌──────────────────────────────────────────────────────────────────────┐
│ TachyonPulse    Target: payment-service / PID 4821    Connected       │
├─────────────────┬────────────────────────────────────────────────────┤
│ Overview        │ CPU       RSS       p99 latency      Sample count  │
│ Live Profiler   │ 32.4%     130 MB    284 ms           12,408        │
│ Thread Inspector├────────────────────────────────────────────────────┤
│ Async Inspector │ Mode: Async running    Rate: 1 kHz    [Stop]       │
│ Blocker Alerts  │ [Search functions] [Filter] [Reset zoom] [Save]    │
│ Differential    │                                                    │
│ Session History │                [raw_decode]                        │
│ Hung Snapshots  │                [json.loads]                        │
│ Reports         │         [parse_payload] [validate] [await I/O]    │
│ Settings        │         [process_request        ] [other work]    │
│                 │         [asyncio event loop                  ]    │
│                 │         [uvicorn.run                         ]    │
│                 ├────────────────────────────────────────────────────┤
│                 │ Potential blocker: process_request → json.loads   │
│                 │ Evidence: repeated samples; confidence: low       │
└─────────────────┴────────────────────────────────────────────────────┘
```

All displayed numbers above are mock design values, not measured data. Latency should only appear when an external source provides it.

### 7.2 Pages and components

| Page | Main components / interactions |
|---|---|
| Overview | Authorized process selector, active sessions, CPU/RSS and available latency metrics |
| Live Profiler | Capture controls, mode selector, live flamegraph, sample counters, search, zoom, tooltip, save profile |
| Async Inspector | Logical call paths, running/suspended task information when available, await-chain expansion |
| Thread Inspector | Thread list and observed IDs, stack traces, mode and timestamp |
| Blocker Alerts | Filterable alerts, confidence, threshold, full call path, sample evidence, source and limitations |
| Differential | Baseline/current selectors, compatibility validation, signed-delta colors, normalized values and comparison table |
| Session History | Saved sessions, timeline, profiles and capture metadata |
| Hung Snapshots | Manual dump request, watchdog incidents, thread/async dump views, partial/failure states |
| Reports | Download JSON and standalone HTML; include metadata, evidence and any benchmark results |
| Settings | Sampling defaults, max limits, watchdog policy, retention and user access |

Use React state for session/selection/filter state, and a reusable WebSocket hook for live data. Retain the latest snapshot rather than appending every message indefinitely. A stale flag should appear when the connection breaks. Keep saved views independent of live refreshes.

### 7.3 D3 flamegraph integration plan

1. Install `d3` and `d3-flame-graph` and verify the installed library's import and data conventions.
2. Build `FlameGraph.tsx` around a React ref and a D3-managed container. Initialize the chart once per mount; update its data on snapshot changes and clean up listeners on unmount.
3. Match the node value/self-value convention to the compiler so weights are not double-counted.
4. Provide stable frame IDs for selection, accessible search and text fallback, zoom/reset, resizing and tooltips with the entire call path.
5. For differential visualization, use a non-negative width metric and separate signed color mapping. Include a legend and show added/removed paths in the table.
6. Test empty trees, large profiles, repeated snapshots and connection recovery. Limit visible node count without changing the underlying reported totals; explain any pruning.

Example TypeScript contract for frontend integration:

```ts
export type CaptureMode = "async" | "async_all" | "threads" | "cpu";
export type Provider = "tachyon" | "demo" | "pyspy";

export interface StackRecord {
  frames: string[];
  samples: number;
}

export interface ProfileSnapshot {
  schema_version: 1;
  session_id: string;
  provider: Provider;
  pid: number | null;
  mode: CaptureMode;
  measurement: "wall" | "cpu";
  duration_seconds: number;
  requested_sampling_rate_hz: number;
  effective_sampling_rate_hz: number | null;
  total_samples: number;
  stacks: StackRecord[];
}
```

This contract is an initial subset. Keep generated frontend types aligned with the backend API, and preserve optional task/thread and measurement metadata rather than guessing missing fields.

## 8. Database and storage

SQLite is sufficient for the first local version. Store large profile payloads in bounded artifact files instead of placing every individual sample in the database. Enable foreign keys on every connection, use transactions, parameterized SQL and schema migrations. Consider WAL mode for the local read/write workload. Use a single writer or bounded coordinated write path.

### 8.1 Entity relationships

```mermaid
erDiagram
    PROCESSES ||--o{ SESSIONS : targets
    SESSIONS ||--o{ PROFILES : captures
    PROFILES ||--o{ ALERTS : yields
    PROFILES ||--o{ DIFFS : baseline
    PROFILES ||--o{ DIFFS : current
    SESSIONS ||--o{ DUMPS : produces
    PROCESSES ||--o{ HEALTH_TARGETS : monitored_by
    SESSIONS ||--o{ REPORTS : exports
    PROCESSES {
        string id PK
        string host_id
        int pid
        float creation_time
        string runtime
        string python_version
        string build_type
    }
    SESSIONS {
        string id PK
        string process_id FK
        string provider
        string mode
        int sampling_rate_hz
        string status
        string started_at
        string ended_at
    }
    PROFILES {
        string id PK
        string session_id FK
        int total_samples
        float duration_seconds
        string captured_at
        string artifact_path
    }
    ALERTS {
        string id PK
        string profile_id FK
        string severity
        string confidence
        string evidence
        string stack_json
    }
    DIFFS {
        string id PK
        string baseline_profile_id FK
        string current_profile_id FK
        string result_path
    }
    DUMPS {
        string id PK
        string session_id FK
        string reason
        string captured_at
        string status
        string artifact_path
    }
```

### 8.2 Table design

| Table | Key fields / constraints |
|---|---|
| processes | ID, host ID, PID, creation time, executable/version/build metadata; unique identity by host/PID/creation time |
| sessions | ID, process ID, provider, mode, requested rate, status, creation/start/end timestamps, config and failure reason |
| profiles | ID, session ID, sequence, total weight, capture duration, measurement, actual rate if known, artifact location, schema version |
| alerts | ID, profile/session reference, type, severity, confidence, stack, evidence, source, timestamp |
| diffs | ID, baseline/current profile references, normalization method, result artifact and timestamp |
| dumps | ID, target identity, optional session ID, mode, reason, status, capture/error timestamps, artifact |
| health_targets | Authorized target identity, validated endpoint, interval, timeout, threshold and cooldown |
| reports | ID, session/profile references, format, artifact and creation timestamp |
| users / audit_events | Authenticated identity, access scopes and auditable start/stop/dump/export events |

Add indexes on session ID, capture time and alert/dump time. A dump can exist without an active session, so make that foreign key nullable and retain target identity. In demo mode, associate sessions with a clearly synthetic target record or use a nullable real target field.

### 8.3 Files and retention

```text
data/
  tachyonpulse.sqlite3
  profiles/<profile_id>.json.gz
  profiles/<profile_id>.bin       # when captured
  dumps/<dump_id>.txt
  reports/<report_id>.html
```

Use generated identifiers and private directories; do not accept arbitrary paths from callers. Save through temporary files and atomic rename where possible; reconcile incomplete records after crashes. Record sizes/checksums if needed. Enforce quotas, retention windows and per-artifact size caps, and avoid deleting baseline profiles still referenced by saved comparisons without an explicit policy. Exported HTML must escape untrusted function names, paths and diagnostic text and should work offline without external CDN requests. JSON export should include schema version and measurement metadata.

## 9. API and WebSocket contracts

### 9.1 REST endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Control plane health |
| GET | `/api/processes` | Discover authorized Python processes |
| POST | `/api/sessions` | Validate target and start a bounded session |
| GET | `/api/sessions` | List sessions, with pagination/filtering |
| GET | `/api/sessions/{id}` | Session state and metadata |
| POST | `/api/sessions/{id}/stop` | Idempotently stop profiling |
| GET | `/api/sessions/{id}/profiles` | List captured windows |
| GET | `/api/profiles/{id}` | Retrieve normalized profile |
| POST | `/api/diff` | Compare two authorized saved profiles |
| GET | `/api/sessions/{id}/alerts` | Query blocker alerts |
| POST | `/api/sessions/{id}/dump` | Request manual diagnostic snapshot |
| GET | `/api/dumps/{id}` | Retrieve dump and result status |
| POST | `/api/health-targets` | Configure an authorized watchdog target |
| GET | `/api/sessions/{id}/metrics` | Fetch available system/external metrics |
| GET | `/api/reports/{id}` | Retrieve or download generated report |
| WS | `/ws/sessions/{id}` | Live updates and status |

Add a report creation endpoint (for example `POST /api/reports`), health target list/update/delete endpoints, and process-specific dump endpoints if needed. Use response models and generated OpenAPI documentation. Use correct HTTP statuses: 201 for new session resource, 400/422 for invalid configuration, 403 for denied authorization, 404 for missing resource, 409 for conflicts/incompatible comparisons, 429 for rate limits. Asynchronous capture errors appear as session state and events with stable application error codes; do not expose raw privileged stderr to ordinary clients.

### 9.2 Session request

```json
{
  "pid": 4821,
  "provider": "tachyon",
  "mode": "async",
  "duration_seconds": 2,
  "sampling_rate": "1khz",
  "blocker_threshold_ms": 20
}
```

This initial API uses `duration_seconds` as the capture window. In the full API, add an explicit bounded `max_session_seconds`, target creation time (or a server-issued target identifier), and validated measurement mode. Normalize requested rates to integer Hz internally. Require PID for real providers; demo mode must not silently represent a real process.

### 9.3 Normalized profile

```json
{
  "schema_version": 1,
  "profile_id": "profile-001",
  "session_id": "session-001",
  "provider": "tachyon",
  "pid": 4821,
  "mode": "async",
  "measurement": "wall",
  "duration_seconds": 2,
  "requested_sampling_rate_hz": 1000,
  "effective_sampling_rate_hz": null,
  "total_samples": 1500,
  "stacks": [
    {
      "frames": ["json_endpoint", "process_request", "json.loads"],
      "samples": 450
    },
    {
      "frames": ["other_work"],
      "samples": 1050
    }
  ]
}
```

Illustrative payload, not captured data. The full model should also record runtime/build, host, identity, start/end timestamps, elapsed monotonic duration, output format, count unit, partial/error status and supported capabilities. A frame may be represented as a structured object with name, filename, line number and optional task/thread metadata. Do not manufacture missing timestamps or identifiers.

### 9.4 WebSocket messages

```json
{
  "type": "snapshot",
  "session_id": "session-001",
  "sequence": 12,
  "data": {
    "total_samples": 1500,
    "stacks": [
      {"frames": ["json_endpoint", "json.loads"], "samples": 450},
      {"frames": ["other_work"], "samples": 1050}
    ],
    "alerts": []
  }
}
```

```json
{"type":"error","session_id":"session-001","code":"ATTACH_DENIED","message":"Target inspection permission denied"}
```

Supported event types: `session_started`, `snapshot`, `alert`, `dump`, `status`, `error`, `heartbeat`, `session_stopped`. Define a common versioned envelope with session ID, sequence and UTC timestamp. Validate messages and use authorization at WebSocket handshake and per-session access. Never place reusable credentials in URLs or logs. Reconnect by fetching the latest state and resuming live subscription.

### 9.5 Session lifecycle

```mermaid
stateDiagram-v2
    [*] --> Created
    Created --> Validating
    Validating --> Running
    Validating --> Failed
    Running --> Stopping
    Running --> Failed
    Stopping --> Completed
    Stopping --> Failed
    Completed --> [*]
    Failed --> [*]
```

Persist transitions consistently. A normal deadline transitions through stopping and completion; target exit may be completed with a specific reason or failed according to the documented policy. A server restart must not leave stale sessions falsely marked running. Cancel and reap profiler children during shutdown.

## 10. Four-week development roadmap

### Week 1 — External profiling foundation

**Goal:** Attach to an already-running, compatible CPython process and save real stack observations.

| Day | Tasks | Evidence / deliverable |
|---|---|---|
| 1 | Install Python, Node, Git, VS Code; initialize repository and environment | Runtime versions and profiler CLI help saved |
| 2 | Build independent FastAPI simulator | Health and intentional bottleneck routes |
| 3 | Build concurrent workload generator | Measured baseline p50/p95/p99 and throughput |
| 4 | Manually test Tachyon PID attachment | Real folded/binary profile and HTML graph |
| 5 | Add process discovery and runtime/permission validation | Authorized PID list and explicit errors |
| 6 | Implement asynchronous adapter and folded parser | Provider interface and parser tests |
| 7 | Test timeout, cancel, target exit and version mismatch | Week 1 integration demonstration |

**Week 1 gate:** The sampler imports successfully, matching interpreter/build and permissions are confirmed, a real function appears in the profile, and the target continues serving without a restart. If blocked by the environment, continue UI work with explicitly synthetic demo data, but do not mark real attachment complete.

### Week 2 — Async intelligence and static-to-live UI

| Day | Tasks | Evidence / deliverable |
|---|---|---|
| 8 | Async-aware running and all-task modes | Nested coroutine observations |
| 9 | Separate thread capture and task/thread normalization | Worker and suspended-task fixtures |
| 10 | Conservative external blocker detector | Positive and negative tests |
| 11 | React/Vite dashboard layout and profile types | Working navigation and controls |
| 12 | D3 flamegraph compiler, search/zoom and tooltips | Static real-profile visualization |
| 13 | Connect REST and initial snapshot updates | Browser displays actual captures |
| 14 | Mid-project detection and overhead audit | Reproducible report with uncertainties |

**Mid-project review:** Locate the suspicious call path in the following workload without modifying the target for profiling:

```python
async def handle_request():
    await validate()
    await process_payment()


async def process_payment():
    time.sleep(0.05)
```

This is an illustrative fragment; `validate()` is a placeholder. Compare with normal async sleep and worker-thread sleep. Report whether measured throughput degradation is below 2%; if not, investigate and tune. Folded samples do not prove the exact duration of one block.

### Week 3 — Differential analysis, Rust and streaming

| Day | Tasks | Evidence / deliverable |
|---|---|---|
| 15 | Implement persistent snapshots and SQLite metadata | Saved profile history |
| 16 | Python normalized differential reference | Comparable and incompatible-profile tests |
| 17 | Rust aggregation and stack interning | Rust unit tests |
| 18 | PyO3/Maturin integration or Rust IPC fallback | Python/Rust parity |
| 19 | Differential flamegraph and table | Baseline/current UI |
| 20 | WebSockets, sequence numbers and reconnect | Approximately 2-second updates and gap handling |
| 21 | Large profile tests and end-to-end workflow | Measured analysis performance |

**Week 3 gate:** Two comparable workload captures show expected differences, counts/shares are correctly labeled, and the dashboard updates automatically. Rust speedup and refresh interval are measured, not assumed.

### Week 4 — Hung diagnostics and production hardening

| Day | Tasks | Evidence / deliverable |
|---|---|---|
| 22 | Manual thread and async dumps | Retrievable timestamped diagnostics |
| 23 | Independent health watchdog | Timeout trigger and cooldown tests |
| 24 | Dump storage, alerting and recovery | Hung-process incident view |
| 25 | Optional opt-in `sys.monitoring` agent | Timed execution segments and separate overhead test |
| 26 | Search/filter polish, HTML/JSON exports, access controls | Offline report and authorization tests |
| 27 | Integration, security, recovery and final benchmarks | Test and benchmark results |
| 28 | Documentation, demo rehearsal and final review | Reproducible project release |

If time is limited, prioritize real attach, honest blocker inference, differential analysis, live UI, dumps and benchmarks over optional agent features or speculative optimization. Rust is part of the requested final architecture; document its actual implementation status rather than treating a placeholder as complete.

```mermaid
gantt
    title TachyonPulse proposed 28-day implementation
    dateFormat X
    axisFormat %s
    section Week 1
    Setup and simulator        :a, 0, 4
    PID attach and parser      :b, 3, 4
    section Week 2
    Async and thread analysis  :c, 7, 3
    Blocker detector           :d, 8, 5
    React and flamegraph       :e, 9, 5
    Mid-project audit          :f, 12, 2
    section Week 3
    Differential and storage   :g, 14, 5
    Rust integration           :h, 16, 5
    Live streaming             :i, 17, 4
    section Week 4
    Hung snapshots             :j, 21, 3
    Agent, reports, security   :k, 24, 3
    Tests and final review     :l, 26, 2
```

The day-by-day tables are authoritative for the proposed plan; Mermaid rendering varies by viewer.

## 11. Benchmark and overhead audit

### 11.1 Metrics and formulas

Record requests per second (RPS), error rate, p50/p95/p99 response latency, target CPU, sampler/control-plane CPU, RSS, requested/achieved rate if available, number of observations, failed captures, and actual dashboard refresh/gaps.

```text
Throughput degradation (%) = 100 * (baseline_rps - profiled_rps) / baseline_rps
p99 latency increase (%)   = 100 * (profiled_p99 - baseline_p99) / baseline_p99
```

Example only: 10,000 baseline RPS and 9,850 profiled RPS yield 1.5% throughput degradation. A p99 change from 50 to 51 ms is a 2% increase. These are hypothetical numbers, not project measurements.

### 11.2 Reproducible benchmark procedure

1. Record hardware, OS, Python version/build, profiler settings, dependency versions and application commit.
2. Prepare I/O-heavy, CPU-heavy, threaded and mixed workloads with a fixed request distribution. Measure the client separately; avoid making the load generator the bottleneck.
3. Warm up the app and client, then run at least 10 baseline and 10 profiled trials per tested configuration in alternating/randomized order. Use the same duration, concurrency/offered rate, worker count and machine conditions.
4. Benchmark at 500 Hz, 1 kHz and 2 kHz; test async and thread modes separately. Include the complete control-plane/dashboard pipeline in the end-to-end audit and measure sampler-only cost as an additional experiment.
5. Calculate per-pair overhead for a paired design (or use a clearly defined unpaired estimator); report median and bootstrap 95% confidence interval. Retain individual trials and raw metrics.
6. Monitor errors, dropped samples and timeouts. Compare offered versus completed traffic and use an appropriate load generator to avoid coordinated omission in latency measurements.
7. Run the opt-in `sys.monitoring` agent as a separate configuration; report its independent impact.
8. If the measured overhead exceeds the goal, lower rate, reduce simultaneous captures, optimize analysis and tune resource budgets. Re-run the trials.

A strict pass criterion for a named workload can require the upper confidence bound to remain below 2% throughput degradation, no target crash/data corruption, and a documented p99/error-rate bound. If evidence is inconclusive, state that it is inconclusive. Never use PEP 831's interpreter overhead figures as proof of TachyonPulse overhead.

### 11.3 Results template

| Configuration | RPS | p50 | p95 | p99 | Throughput degradation | 95% CI | Errors |
|---|---|---|---|---|---|---|---|
| Baseline | TBD | TBD | TBD | TBD | 0% reference | TBD | TBD |
| Tachyon 500 Hz | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| Tachyon 1 kHz | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| Tachyon 2 kHz | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| Optional monitoring agent | TBD | TBD | TBD | TBD | TBD | TBD | TBD |

Use additional tables for target/sampler CPU and RSS, capture rates, snapshot refresh intervals and Rust/Python performance. Save CSV/JSON results and methodology under `benchmarks/results/` and summarize them in `docs/BENCHMARKS.md`.

### 11.4 Starter concurrent workload generator

**File: `benchmarks/load_test.py`** (illustrative closed-loop load test; not a complete scientific benchmark harness).

```python
import argparse
import asyncio
import math
import random
import time

import httpx


async def run(url, seconds, concurrency, paths):
    latencies = []
    errors = 0
    deadline = time.perf_counter() + seconds
    start = time.perf_counter()

    async with httpx.AsyncClient(base_url=url, timeout=10.0) as client:
        async def worker(index):
            nonlocal errors
            rng = random.Random(index)
            while time.perf_counter() < deadline:
                path = rng.choice(paths)
                t0 = time.perf_counter()
                try:
                    response = await client.get(path)
                    response.raise_for_status()
                except httpx.HTTPError:
                    errors += 1
                else:
                    latencies.append((time.perf_counter() - t0) * 1000)

        await asyncio.gather(*(worker(i) for i in range(concurrency)))

    elapsed = time.perf_counter() - start
    latencies.sort()

    def percentile(q):
        if not latencies:
            return None
        return latencies[max(0, math.ceil(q * len(latencies)) - 1)]

    return {
        "successful_requests": len(latencies),
        "errors": errors,
        "elapsed_seconds": elapsed,
        "rps": len(latencies) / elapsed,
        "p50_ms": percentile(0.50),
        "p95_ms": percentile(0.95),
        "p99_ms": percentile(0.99),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--paths", nargs="+", default=["/fast", "/block", "/json", "/threaded"])
    args = parser.parse_args()
    if args.seconds <= 0 or args.concurrency <= 0:
        parser.error("seconds and concurrency must be positive")
    print(asyncio.run(run(args.url, args.seconds, args.concurrency, args.paths)))
```

This simple generator stores successful request latencies in memory and reports errors separately. It is suitable for the controlled demo, not unbounded production load or high-fidelity open-loop latency testing. Add warmup, fixed-rate traffic, bounded histogram storage, repeatable trial orchestration and machine metrics for final results.

## 12. Testing strategy

| Category | Required tests |
|---|---|
| Parser | Blank input, duplicate stacks, malformed rows, whitespace, Unicode, deep stacks, size limits, overflow |
| Flamegraph | Self/inclusive invariants, root-to-leaf order, duplicate paths, empty tree |
| Differential | Equivalent distributions with unequal totals, added/removed paths, incompatible modes, zero totals |
| Provider | Missing module, version/build mismatch, permission denied, timeout, canceled subprocess, malformed output |
| Process security | PID 0/self, PID reuse, target exit, unauthorized ownership, shell injection prevention |
| Real integration | Spawn independent target, attach, find expected frame, verify target remains alive and serves health |
| Async | Nested awaits, running/suspended tasks, cancellation, task groups, custom loops marked unsupported until verified |
| Threads | Main and background workers, idle threads, supported native extension observations |
| Blocker positives | Repeated synchronous sleep, known CPU/JSON work, threshold and evidence correctness |
| Blocker negatives | Normal async sleep, idle selector and worker-thread sleep do not automatically alert |
| Rust | Python/Rust parity, checked counts, deterministic order, large datasets |
| WebSocket | Auth, reconnect, missed messages, slow client, session cancellation, server restart |
| Watchdog | Timeout threshold, cooldown, health recovery, target identity mismatch, dump failure |
| UI | Loading/error/empty states, search, zoom, filter, large graphs, synthetic data labels |
| Exports | Offline HTML, escaped content, JSON schema and permission checks |
| Security | Unauthorized API/WS access, invalid rates/durations, quotas, SSRF protection, path traversal and audit |
| Chaos/recovery | Kill sampler, kill target, disconnect browser, malformed profile, disk full and stale records |
| Performance | Mixed workload overhead, memory limits, capture gaps, analysis time and frontend refresh |

Example parser/diff unit tests, adapt imports to your installed package:

```python
from tachyonpulse.analysis.normalizer import parse_folded_stacks
from tachyonpulse.analysis.differential import compare_profiles


def test_duplicate_stacks_merge():
    assert parse_folded_stacks("a;b 2\na;b 3\n") == {("a", "b"): 5}


def test_diff_normalizes_unequal_totals():
    baseline = {("a",): 2, ("b",): 8}
    current = {("a",): 20, ("b",): 80}
    assert all(abs(row["delta_pp"]) < 1e-9 for row in compare_profiles(baseline, current))
```

CI should run ordinary unit tests, frontend build/tests and Rust tests without requiring privileged process inspection. Run real attach integration tests on an explicitly authorized runner with matching CPython, and skip with a clear reason if unavailable. Skipped tests are not passing integration evidence.

## 13. Security and deployment

### 13.1 Local and production topology

```mermaid
flowchart TB
    subgraph Host[Authorized host]
        Browser[Local browser]
        Web[Unprivileged FastAPI service on loopback]
        Worker[Restricted sampler worker]
        Target[Authorized CPython PID]
        Store[(SQLite and protected artifacts)]
        Browser <-->|Authenticated REST / WebSocket| Web
        Web <-->|Validated local IPC| Worker
        Worker <-->|Permitted process inspection| Target
        Web --> Store
    end
```

The initial development prototype can spawn the profiler as a child process. For production, isolate the process-inspection privilege from the browser-facing API. Authenticate IPC peers and restrict allowed operations, targets and flags. Avoid running the entire web backend as root/administrator.

### 13.2 Security requirements

- Profile only processes you own or have explicit authorization to inspect. Enforce target allowlists, process identity checks and per-user/role permissions at both API and worker boundaries.
- On Linux, inspect the host's ptrace/Yama policy and necessary capabilities; use least privilege and appropriate PID namespaces. Do not globally disable protections. Containerized attach may require specific deployment configuration and explicit authorization.
- On Windows, debugging permissions such as `SeDebugPrivilege` may be required. Run the authorized sampler with the minimum rights needed; avoid broad elevation of the control API. macOS has its own process-inspection permission constraints.
- Bind to `127.0.0.1` initially. Local binding alone is not authorization: protect state-changing requests and WebSocket connections, validate origins/hosts, and use authentication. For remote access, add TLS and role-based access, preferably via a protected gateway or secure tunnel.
- Validate PID, capture mode, sampling rate and duration with typed models. Never interpolate user strings into shell commands. Restrict interpreter paths and profiler binaries to trusted configuration.
- Enforce concurrent-session limits, sampler timeouts, output caps, per-target cooldown, bounded queues, disk quotas and retention.
- Prevent watchdog SSRF: only allow preconfigured approved endpoints, validate address resolution and redirects, and block unauthorized access to infrastructure metadata/private services according to deployment policy.
- Treat stack names, source paths and stderr as potentially sensitive. Do not capture locals, arbitrary memory, environment variables or secrets as a feature of this project. Redact where appropriate, restrict artifact access and escape all report/UI content.
- Log who requested attach, dump, stop and export; include target identity, timestamps and result, not reusable secrets.
- Monitor control-plane and sampler health separately. Support safe shutdown, orphan cleanup and graceful recovery.

### 13.3 Deployment phases

1. **Development:** Windows PowerShell or Linux, local target on 8001, API on 8000, Vite on 5173.
2. **Single-host validated deployment:** Linux, unprivileged API, separately authorized sampler, built React assets served locally, persistent data directory and service lifecycle management.
3. **Optional container packaging:** Package ordinary UI/API separately from privileged inspection. Configure namespace/capability policy intentionally; never use unrestricted privileged containers as a default shortcut.
4. **Future multi-host extension:** Local agents per host with authenticated remote control, tenant isolation, central metadata and artifact storage. Not required for the four-week first release.

## 14. Local setup and first milestone

### 14.1 Prerequisites

- CPython 3.15 matching the intended target build: <https://www.python.org/downloads/>
- VS Code: <https://code.visualstudio.com/>
- Node.js supported LTS: <https://nodejs.org/>
- Git: <https://git-scm.com/>
- Rust toolchain: <https://rustup.rs/>

For synthetic demo mode, the uploaded prototype README supports Python 3.11+. Real Tachyon attachment needs a compatible interpreter and permissions. Check actual dependency/runtime support rather than assuming every package has wheels for Python 3.15.

### 14.2 Initialize from scratch (Windows PowerShell)

```powershell
mkdir TachyonPulse
cd TachyonPulse
git init
py -3.15 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install fastapi uvicorn psutil pydantic httpx websockets pytest
python -m profiling.sampling --help
mkdir demo_target
New-Item demo_target\__init__.py
New-Item demo_target\app.py
```

Paste the simulator code from Module 1 into `demo_target/app.py`. Add the backend package and `backend/pyproject.toml` as you implement modules, then install it with `python -m pip install -e ./backend` from the repository root. Until the package exists, do not expect the backend command to work.

On Linux/macOS, use `python3.15 -m venv .venv` and `source .venv/bin/activate`, with a compatible Python executable.

If you already have the actual starter ZIP described in your uploaded README, extract it and follow its existing package layout. The README uses `pip install -e ".[dev]"` at its project root, `tachyonpulse.api:app` as its backend import, and `scripts/load_test.py` for traffic. The expanded architecture in this guide instead uses `backend/` and `benchmarks/`; use one consistent layout or migrate explicitly.

### 14.3 Terminal 1 — Start the target

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn demo_target.app:app --host 127.0.0.1 --port 8001 --loop asyncio
```

Open:

- <http://127.0.0.1:8001/docs> — interactive route documentation
- <http://127.0.0.1:8001/health> — health and PID
- <http://127.0.0.1:8001/block> — intentional blocking sleep
- <http://127.0.0.1:8001/json> — synchronous JSON parsing
- <http://127.0.0.1:8001/threaded> — thread-offloaded work

### 14.4 Terminal 2 — Generate the first real flamegraph

```powershell
.\.venv\Scripts\Activate.ps1
$targetPid = (Invoke-RestMethod http://127.0.0.1:8001/health).pid
$targetPid
python -m profiling.sampling attach `
  -d 10 `
  --async-aware `
  --flamegraph `
  -o first_profile.html `
  $targetPid
Start-Process first_profile.html
```

While the profiler runs, generate traffic from another terminal. Verify flags against `attach --help`; if the command fails, inspect the error and resolve compatibility/permissions before changing the architecture. An alternative is to save a binary profile and replay it to HTML as described in Module 2.

You can also discover the PID on Windows:

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -match 'demo_target.app' } |
  Select-Object ProcessId, Name
```

On Linux/macOS: `pgrep -af 'demo_target.app'` where supported. Prefer the PID returned by the running target's health route for the controlled demo. Avoid targeting a Uvicorn reload supervisor rather than the actual application worker.

### 14.5 Terminal 3 — Generate workload

Once you create `benchmarks/load_test.py` using Section 11:

```powershell
.\.venv\Scripts\Activate.ps1
python benchmarks/load_test.py --url http://127.0.0.1:8001 --seconds 30 --concurrency 10
```

### 14.6 Terminal 4 — Backend (after implementing API)

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ./backend
python -m uvicorn tachyonpulse.api:app --host 127.0.0.1 --port 8000
```

Check <http://127.0.0.1:8000/api/health> and <http://127.0.0.1:8000/docs>. Run one control-plane worker while session state is in memory; multiple workers require shared orchestration and routing.

### 14.7 Terminal 5 — React frontend

From the root, create the project once:

```powershell
npm create vite@latest frontend -- --template react-ts
cd frontend
npm install
npm install d3 d3-flame-graph axios react-router-dom lucide-react
npm run dev
```

Open <http://localhost:5173>. Configure the Vite dev proxy or a tightly scoped CORS/origin policy for the API and WebSocket endpoint. The generated Vite scaffold is not the completed TachyonPulse UI: implement the pages and components in Section 7.

After adding the application, use `npm run build` and serve the built assets for deployment rather than the development server.

| Process | Port |
|---|---:|
| Target FastAPI | 8001 |
| TachyonPulse API | 8000 |
| React Vite dev server | 5173 |
| Load generator | None required |

### 14.8 Troubleshooting

| Issue | Action |
|---|---|
| `No module named profiling.sampling` | Verify the actual executable and Python build; use demo provider for UI work until supported runtime is available |
| Attach permission denied | Verify authorization, OS inspection policy and compatible permissions; do not weaken host-wide security |
| Incompatible runtime/build | Select the matching profiler executable or explicitly supported fallback |
| Empty profile | Generate controlled traffic during capture; check mode, output file and diagnostics |
| Async stack lacks task information | Verify actual asyncio use, supported flags and data format; mark missing metadata unavailable |
| Backend import fails | Check package structure, editable install and current environment |
| WebSocket cannot connect | Verify URL, origin, proxy, authentication and backend session ID |
| Rust extension fails to build | Check Rust/PyO3/Maturin runtime support or use Rust CLI/IPC fallback |
| Overhead exceeds 2% | Measure where overhead occurs, reduce rate/concurrency, optimize and repeat benchmarks |

## 15. Final demonstration

1. Start the independent mixed FastAPI/asyncio/thread simulator and record its PID.
2. Run concurrent traffic; show baseline p99 and a reproducible spike when the blocking/JSON workload is active.
3. Select the running target from TachyonPulse and attach without modifying/restarting the service for profiling.
4. Show real async-aware flamegraph updates and the suspicious nested call path. Display observed evidence and limitations in the potential-blocker alert.
5. Switch to a separate thread profile and demonstrate background thread observations. Show that normal async suspension is not the same as event-loop blockage.
6. Save the problematic baseline profile. Apply an ordinary code optimization/release (this may involve a normal restart of the application, distinct from the profiling attach requirement).
7. Re-run an equivalent workload, capture the new profile and open the differential view. Explain sample-share differences alongside measured latency/throughput.
8. Trigger the controlled hang and show the independent watchdog, resulting diagnostic snapshot(s), timestamp, reason and any partial failures.
9. Demonstrate manual dump, search/filter, saved sessions, standalone HTML/JSON export and authorized access controls.
10. Present the measured overhead audit and Python/Rust parity/performance results. Clearly label incomplete or unavailable features.

## 16. Risks, acceptance criteria and technical contributions

### 16.1 Risk register

| Risk | Impact | Mitigation |
|---|---|---|
| Unsupported interpreter or build | Real attach unavailable | Match runtime; use explicitly labeled demo fixtures for development; evaluate fallback |
| OS permission denied | No profile | Authorized least-privilege deployment and actionable errors |
| PID reuse or target exit | Wrong/stale target | Host/PID/creation-time identity checks and cancellation |
| Unsupported custom loop | Missing async context | Standard asyncio first; capability reporting |
| Short/rare blocker missed | False negative | Repeated capture, rate tuning and optional instrumented timing |
| Aggregate samples mistaken for exact timing | False conclusions | Label statistical evidence; use timestamped data only when verified |
| CPU and wall profiles mixed | Invalid diff | Validate measurement compatibility and units |
| High sampler rate or multiple sessions | Overhead | Limits, tuning, resource isolation and repeatable benchmarks |
| Rust interop cost or runtime incompatibility | Delayed delivery | Python reference plus compatible extension or CLI fallback |
| Slow dashboard or disk | Capture gaps | Bounded queues, quotas, offloaded processing and explicit gap metrics |
| Privileged API compromise | Process data exposure | Worker isolation, authentication, audit and least privilege |
| Health check is not worker-specific | Incorrect diagnostic target | Map endpoints to verified target identities and document scope |

### 16.2 Final acceptance checklist

- [ ] Actual external Tachyon PID attachment verified on a compatible CPython process.
- [ ] Target continues running; no profiling-specific source changes or restart.
- [ ] Async-running and supported all-task capture demonstrated, with separate thread capture.
- [ ] Hidden 50 ms blocking sleep identified as suspicious without external-mode instrumentation; negative controls pass.
- [ ] Measured end-to-end throughput overhead reported against the <2% goal, including uncertainty.
- [ ] Real profile data renders in interactive D3 flamegraph with filters and zoom.
- [ ] Approximately two-second dashboard refresh goal evaluated; gaps/backpressure reported.
- [ ] Normalized differential graph shows controlled before/after changes.
- [ ] Rust implementation integrated and compared against Python reference, or explicitly documented as incomplete.
- [ ] Manual and automatic hung-process diagnostics demonstrated with stored evidence and errors.
- [ ] Optional in-process monitoring agent clearly labeled and separately tested/benchmarked if implemented.
- [ ] Session/profile storage and standalone reports work.
- [ ] Authorization, process identity, cancellation, failure recovery and resource limits tested.
- [ ] README, architecture, API, benchmarks and demo steps reproducible by another developer.

### 16.3 Unique technical contributions

| Contribution | Value |
|---|---|
| Non-instrumented PID-based sampling | Live investigation without a profiling restart |
| Async-aware logical stack inspection | Makes coroutine call paths visible alongside separate thread diagnostics |
| Evidence-driven blocker analysis | Helps identify suspected event-loop stalls and avoid common false positives |
| Python/Rust analysis pipeline | Combines Python orchestration with high-volume stack processing |
| Differential flamegraphs | Enables regression investigations with comparable profiles |
| Live WebSocket dashboard | Unifies investigation controls, profiles and alerts |
| Automatic hung-process snapshots | Preserves otherwise transient diagnostic evidence |
| Benchmark methodology | Validates overhead and exposes tradeoffs instead of promising zero cost |
| Self-hosted design | Keeps control of process inspection and sensitive diagnostics local |

This project is a focused Python diagnostics and profiling platform inspired by APM/continuous profiling products. It is not a complete replacement for every Datadog or Pyroscope capability: distributed tracing, fleet-wide long-term profiling, full request telemetry and heap allocation profiling are outside the initial scope unless implemented separately.

## 17. References and implementation status

### 17.1 Official resources

- PEP 799 — <https://peps.python.org/pep-0799/>
- PEP 831 — <https://peps.python.org/pep-0831/>
- Python 3.15 changes — <https://docs.python.org/3.15/whatsnew/3.15.html>
- Tachyon sampling profiler — <https://docs.python.org/3.15/library/profiling.sampling.html>
- Python `sys.monitoring` — <https://docs.python.org/3.15/library/sys.monitoring.html>
- FastAPI — <https://fastapi.tiangolo.com/>
- FastAPI WebSockets — <https://fastapi.tiangolo.com/advanced/websockets/>
- D3-flame-graph — <https://github.com/spiermar/d3-flame-graph>
- React — <https://react.dev/>
- Vite — <https://vite.dev/>
- PyO3 — <https://pyo3.rs/>
- Maturin — <https://www.maturin.rs/>
- Rust Inferno (optional flamegraph tooling) — <https://docs.rs/inferno/>
- py-spy — <https://github.com/benfred/py-spy>
- psutil — <https://psutil.readthedocs.io/>
- SQLite — <https://www.sqlite.org/docs.html>
- PEP 669 (low-impact monitoring) — <https://peps.python.org/pep-0669/>

### 17.2 Source material consolidated

This guide consolidates the supplied project specification, the complete architecture and roadmap from the preceding conversation, and the uploaded `README.md`, `IMPLEMENTATION_GUIDE.md`, `deep-research-report.md` and `Pasted text.txt` prototype planning notes. The original documents describe an initial prototype and its limitations. The expanded design keeps the major requirements while clarifying mode compatibility, statistical inference, and production security boundaries.

### 17.3 Decisions, blockers and verification status

- Selected a modular monolith, SQLite plus artifact files, Python-first/Rust-second analysis, separate compatible capture modes, and local-first deployment to make the four-week plan feasible.
- The original project title says zero overhead; the implementation target is measured near-zero overhead, specifically below 2% on documented workloads, not a guarantee.
- External blocker detection is heuristic. Exact timing through `sys.monitoring` is an optional instrumented path and cannot be sold as external zero-code-change monitoring.
- The uploaded materials are planning/README files, not the complete starter source ZIP referenced in those files. This Markdown document is not a complete runnable repository. The code examples are starter modules or explicitly marked pseudocode; the full API, Rust extension, agent and React application still need implementation.
- No real Python 3.15 attachment, Rust/frontend build, load test or end-to-end project test was executed while creating this guide. Verify actual CLI flags and output on your installed version, dependencies and host. No performance results are fabricated.
- The first gate is manual real attachment. If this fails due to runtime or permission issues, continue using a clearly labeled demo provider for UI development while resolving the blocker; do not count synthetic samples as evidence of a successful real attach.

### 17.4 Immediate next actions

1. Create the repository and a compatible Python environment.
2. Run the controlled FastAPI workload simulator.
3. Verify profiler help and manually attach to the actual target PID while generating concurrent traffic.
4. Inspect the first real folded profile and HTML flamegraph.
5. Implement the provider interface, parser and tests, then proceed module by module according to the weekly roadmap.

**End of guide.**
