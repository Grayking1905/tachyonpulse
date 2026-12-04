# Project Overview  
**TachyonPulse** aims to deliver a **low-overhead production profiler for live Python services** (especially FastAPI with asyncio + threads) by leveraging Python 3.15’s new sampling profiler (“Tachyon”). Key goals include **no code changes or restarts**, attaching to a running PID, sampling both OS thread stacks and asyncio tasks, detecting long event-loop blocks, computing *differential* flame graphs, and streaming live profiles to a React dashboard. We verify all premises against authoritative sources (Python PEPs, docs, and tools).

## Python 3.15 Profiling Enhancements  
### Tachyon Sampling Profiler (PEP 799, `profiling.sampling`)  
Python 3.15 introduces **Tachyon**, a built-in *statistical sampler* in `profiling.sampling` (PEP 799) that can **attach to any running Python process** by PID without modifying code or restarting it. Because it reads stacks *externally*, the target runs **“at full speed” (virtually zero overhead)**. Tachyon supports multi-threaded programs and even “free-threaded” GIL-less builds (used in e.g. Windows Py). It provides CLI commands (`run`, `attach`, `dump`, `replay`) for profiling, flame-graph generation, line heatmaps, etc. Notably:  
- **No Intrusion:** Samples via OS APIs (`ptrace`/`process_vm_readv` on Linux, `task_for_pid()` on macOS, etc.) so the target is never paused (unless `--blocking` is used).  
- **Real-time & Live:** Tachyon can run in “live” mode to update flame graphs on the fly, and can attach to a running process for a specified duration or until the process exits.  
- **Advanced Modes:** It supports filtering by who holds the GIL, including/excluding GC frames, and capturing C-level (<native>) frames.  

In sum, Tachyon is a *mature, production-ready profiler* built into CPython 3.15. It runs on **Linux, macOS, Windows** with appropriate privileges (the same code base implements all). For example, Tachyon’s authors note that it **“works the same way on macOS, Windows, and Linux”**. (By contrast, other tools like `py-spy` also support multiple OSes, but Tachyon is now built-in for 3.15+.)

### Frame Pointers (PEP 831)  
CPython 3.15 enables *frame pointers by default* on supported architectures (PEP 831). Frame pointers greatly improve the reliability of stack unwinding for external profilers (perf, eBPF, etc.). The PEP reports measured overhead under 2% for typical workloads. In practice, this means tools like `perf` or `bcc` can capture Python stack frames more easily, and Tachyon’s sampling (which uses these unwinds) is more accurate. Thus our stack capture can leverage frame pointers to read raw C-level call stacks as well as Python frames (with `<native>` markers). (On architectures that *don’t* support frame pointers, builds can opt-out, but production CPython builds use them.)  

### Event Monitoring (`sys.monitoring`, Python 3.12+)  
Python 3.12 introduced the `sys.monitoring` API (partially documented in Python 3.15) for execution event callbacks. It defines events like `CALL`, `PY_RETURN`, **`PY_YIELD`** (coroutine yield), and **`PY_RESUME`** (coroutine resume). In principle, `sys.monitoring` could be used to detect **when coroutines yield/resume** (and potentially measure blocking durations) by registering callbacks inside the target process. However, **critically** this requires *in-process* instrumentation (a “tool” ID, hooking callbacks), which violates the “no code-change” requirement. External sampling *alone* cannot directly observe these events – it only sees the current C call stack. We must therefore treat `sys.monitoring` as a possible extension (e.g. via an agent) but **not as a pure external solution**. In practice, we will rely on Tachyon’s async sampling and custom analysis to flag event-loop stalls (see below), and treat `sys.monitoring` insights as context rather than a core mechanism.

## Sampling Approaches & Tradeoffs  
Tachyon (profiling.sampling) is the primary sampler, but we compare alternatives to understand tradeoffs:

- **Tachyon (profiling.sampling)**: External process, reads memory via OS APIs. Advantages: zero instrumentation, async-aware mode, built-in flamegraph/diff, cross-OS (given privileges). Limitations: *requires* same Python 3.15 executable (version match) and appropriate privileges. Cannot profile CPython <3.12. Not intrusive.

- **py-spy/Pyflame (ptrace)**: Both are external samplers using `ptrace` (Linux/Mac) or OS calls. E.g. *py-spy* (Rust) runs outside and inspects the Python process memory. It supports many Python versions (2.3–3.15) and OSes, requiring ptrace or debug privileges (similar to Tachyon). Overhead is low but not zero (some CPU on sampler side, but target not instrumented). Unlike Tachyon, py-spy has been used in production for years. A fallback design could invoke py-spy when Tachyon is unavailable.  

- **`perf` / `samply` (kernel profiling)**: With frame pointers enabled, Linux `perf` (and eBPF tools) can sample stack traces at high rates. Python 3.12+ supports perf-map trampolines so Python function names show up in `perf report`. `perf record -g` on a Python process (with `-F` Hz) yields a `.data` file for analysis. This works out-of-process, needs similar privileges (CAP_PERFMON or root) and can handle any Python version. Overhead is modest but higher than Tachyon, and it lacks async context reconstruction – it will just show the native stacks (often the same `PyEval_EvalFrame` frames unless perf-map is enabled). It’s a possible fallback: if Tachyon attach fails, one could run `perf` and post-process with `inferno`/`speedscope`. However, integrating perf is complex and yields different output formats. The PEP notes that sampling profilers like perf and eBPF rely on frame pointers, motivating PEP 831.  

- **eBPF Tracing**: Modern Linux eBPF (e.g. bcc/bpftrace) can sample call stacks or hook on function entry. This is powerful and low-overhead, but is OS-specific (Linux only) and requires kernel capabilities. With frame pointers, eBPF can sample Python C stacks and translate them to symbols (with perf-map support). It can also attach uprobes on Python APIs. It’s more complex to implement, but in principle could serve as a high-frequency sampler if Tachyon weren’t available. For TachyonPulse MVP, we will focus on Tachyon.  

- **In-Process Instrumentation (tracing)**: Traditional tracing profilers (cProfile, sys.settrace) or manual timers are intrusive and high-overhead, unsuitable for live production. We will not use them. One mention: Python’s `profiling.tracing` (cProfile) exists, but is not near-zero overhead. TachyonPulse will be *sampling-based only*.

In summary, **Tachyon via `profiling.sampling`** is the best fit: low overhead, external attach, async-aware mode (unlike perf), and built-in features. We will validate that the target runs on Python 3.15 (or else fall back to py-spy/perf) and handle privileges (see below).

## Async Stack Reconstruction  
A key feature is presenting *logical* call stacks that include coroutine chains across `await`. Tachyon’s `--async-aware` mode does this by **inserting synthetic `<task>` frames** and “walking the task graph”. Empirically, Tachyon will locate all `asyncio.Task` objects in the target and reconstruct the await hierarchy (even showing tasks that are currently suspended if `--async-mode=all` is used). This is essential for profiling FastAPI or any asyncio-based code, since normal sampling would only see the raw frame (which typically runs the event loop’s scheduling code). For example, Tachyon’s docs note that in async-aware mode it “reconstructs call stacks based on the task structure rather than the raw Python frames”. 

**Externally Inferrable vs Limitations:** Without cooperation, an external sampler only sees currently executing stacks. It cannot see *pending* coroutines. Tachyon’s ability to show suspended tasks suggests it introspects Python’s asyncio internals (likely by reading memory or calling the target’s event loop state). We will leverage Tachyon’s built-in async stack handling rather than re-invent it. However, we must be aware of limitations: if the target has not imported `asyncio` yet, async-aware sampling won’t work. Also, Tachyon’s async mode is incompatible with some options (e.g. `--all-threads` and `--native`). We should test to ensure that `attach --async-aware` on a live FastAPI worker indeed shows the awaited call chain (e.g. it should reveal the higher-level coroutine calling the offending sync code).

In practice, our sampler engine will simply invoke `profiling.sampling attach/dump --async-aware`. If we need more control, we could use the Tachyon library (if exposed) or re-read its binary output. But for MVP, we likely treat Tachyon as a black box (invoking its CLI) and parse the results.

## Event-Loop Blocker Detection  
The project proposes an “Event-Loop Blocker Detector” to highlight coroutines that block the asyncio loop (e.g. CPU-bound or sync calls inside `async def`). Tachyon sampling alone won’t directly flag *duration*, since it only gathers periodic snapshots. A pragmatic strategy:
- **High-frequency sampling + detection:** Configure TachyonPulse to sample the main thread at high rate (e.g. 1–5 kHz). If the same Python call stack (belonging to an asyncio coroutine) appears continuously for a period >> expected, we can infer a block. For example, if `time.sleep` or a heavy compute loop is visible in >X consecutive samples spanning 50 ms, flag it. This is noisy but simple.  
- **Combining counters:** Tachyon outputs counts of how often each function appears. We can compare the hotspot profile of the async event loop thread against an expected distribution. If a coroutine’s function dominates >Y% of samples over a time window, it likely blocked the loop.  
- **Anchoring to event loop code:** Often the stack will include something like `asyncio.BaseEventLoop._run_once` or similar. If within that we see a user function (e.g. `json.loads`) repeatedly, we attribute it to an event-loop block.  
- **Caveats:** This cannot detect very short spikes (< sampling interval) or very rare blocks. Also, if the app uses thread pools for blocking tasks, the loop isn’t blocked. We should explicitly *not* assume detection is perfect.  

Because pure external sampling has these limits, **sys.monitoring** could offer more precise hooks (e.g. catching each yield vs resume) but only from inside. As an advanced extension, one could imagine injecting a minimal Python “tool” into the target that uses `sys.set_monitored_events({PY_START,PY_RETURN,PY_YIELD,PY_RESUME})` and reports delays – but that **breaks “no code change”**. Instead, we will label event-loop detection as a heuristic: e.g. TachyonPulse might post-process profiles to highlight any function that accounted for a contiguous span of time above threshold. The UI can highlight these as “potential blockers.” We will clarify limits (it’s best-effort) in documentation.

## Architecture & Data Flow  

### Module Breakdown  
1. **Sampler Engine (Tachyon Wrapper):** A Python 3.15 component that invokes `profiling.sampling` (the Tachyon CLI or library) to attach to a target PID and collect raw samples. It should support subcommands like `attach`, `dump`, with configurable sampling rate. It outputs data in a *binary or textual format* (e.g. folded stacks or raw samples). This module must handle permissions (e.g. requiring `sudo` or CAP_SYS_PTRACE on Linux) and ensure the target is a compatible Python 3.15 process.  

2. **Async-Aware Stack Processor:** Takes Tachyon’s output and, if `--async-aware` was used, interprets the `<task>` frames and combines suspended tasks. Essentially, it transforms the raw sample trees into *logical call stacks* for presentation. Tachyon’s output in flamegraph or pstats format already does some of this (with `<task>` markers). We may only need to parse Tachyon’s binary profile (`.bin`) via `profiling.sampling replay` if further processing is needed.

3. **Differential Flamegraph Compiler:** A Rust (or Python) component that takes two folded-stack profiles (baseline vs current) and computes differences. Tachyon supports a `--diff-flamegraph` mode, but if we need custom output (e.g. JSON diff data), we can implement it. Essentially, given two maps `stack→count`, compute the difference per stack or per function. We may adapt an existing crate (like [inferno](https://docs.rs/inferno) or write a lightweight diff: aggregate functions by name and output increased/decreased CPU time). The output is a **folded-stack diff** or a format consumable by the flamegraph UI.

4. **Storage/Backend:** An API server (likely Python FastAPI or Node.js) that manages profiling sessions. For each target PID, it coordinates:
   - Launching the sampler engine (possibly as a subprocess). 
   - Receiving and storing samples or aggregated stats (e.g. in memory or temporary files).
   - Triggering differential analysis between snapshots (if requested).
   - Handling client connections via WebSockets or HTTP: streaming flamegraph JSON or serving static HTML.

5. **WebSockets & Streaming:** The backend pushes live updates to the frontend every *n* seconds. A WebSocket message might contain a new folded profile (or incremental diff) for updating the flamegraph. We define message types such as `{"type":"profile","data":{…}}`, `{"type":"thread_dump","data":…}`, `{"type":"alert","data":…}`.  

6. **React Dashboard:** A single-page app (TypeScript) that connects via WebSockets to the backend, receives profile data, and renders it. Key pages/components:  
   - **Live Flamegraph View:** Uses a D3 flame graph library (e.g. [d3-flame-graph](https://github.com/spiermar/d3-flame-graph) or a React wrapper). Displays profiles over time, allows zooming, panning, and highlighting differences.  
   - **Thread Dump Viewer:** Shows the raw Python stack of each thread from a one-shot `dump` (readable text format).  
   - **Event-Loop Alerts:** UI element listing coroutines or functions flagged as blocking.  
   - **Controls:** Connect/disconnect to a target (by PID), start/stop profiling, set thresholds, export reports (e.g. save HTML/JSON).  

### Data Schemas & Interfaces  
- **Raw Sample Record:** (Internal) `{timestamp, thread_id, frames:[...], task_id?}`. Tachyon produces these internally.  
- **Folded Stack:** A mapping `"funcA;funcB;funcC": sample_count`. We can use this as the canonical format for flamegraphs. (Tachyon’s `--flamegraph` already writes a folded format.)  
- **Differential Data:** A list of `(stack, count_baseline, count_current)` or aggregated per-function diffs. Frontend can compute visual diff from this or we generate formatted flamegraph HTML.  
- **Thread Dump:** For each thread: a list of frame strings. Could be sent as JSON or preformatted text.  

- **CLI Commands (backend tool):**  
  - `tachyonpulse attach <PID> [options]` – starts profiling the given process.  
  - `tachyonpulse dump <PID>` – one-shot capture.  
  - `tachyonpulse serve` – starts the API server (with optional web UI).  
  - (These could simply wrap Tachyon or call internal functions.)  

- **WebSocket Message Types:**  
  - `{"type": "profile", "snapshot": folded_stack_JSON, "mode": "running/all"}`  
  - `{"type": "diff", "data": diff_JSON}`  
  - `{"type": "dump", "data": thread_stacks_JSON}`  
  - `{"type": "error", "message": "Permission denied"}`  

### Security & Permissions  
Profiling requires elevated rights. The backend must either run as root (bad practice) or the user must grant `CAP_SYS_PTRACE` (Linux) or similar. The UI/API should likely be local-only or protected (e.g. only accessible via `localhost:`, or with a simple token). We should explicitly warn users about `ptrace_scope` on Linux (the docs suggest `echo 0 > /proc/sys/kernel/yama/ptrace_scope` to allow same-user ptrace). The deployment model might be “run TachyonPulse on the same host as the target application” with proper rights. 

## Technology Stack Recommendations  
- **Python Runtime:** Require **Python 3.15** for the profiler engine (to use `profiling.sampling`). The target services also must be Python 3.15 (Tachyon requires same minor version). If backward compatibility is desired, consider falling back to `py-spy` or skip profiling.  
- **Sampler Library:** Use the standard `profiling.sampling` module. We can invoke it as a subprocess (`python -m profiling.sampling attach ...`) or use its API if feasible.  
- **Aggregation & Diff:** For performance, use **Rust** (e.g. via a CLI tool or library) to handle large sample sets. The [inferno](https://docs.rs/inferno) crate can parse folded stacks or help generate flamegraphs. Otherwise, Python can manage small profiles, but Rust is more robust for millions of samples.  
- **Backend/API:** A Python web server (FastAPI or Flask) with WebSockets support (via `websockets` or `starlette`). It manages the sampler subprocess and streams results.  
- **Frontend:** **React** (TypeScript). Use a flamegraph component (e.g. [react-d3-flamegraph](https://github.com/spiermar/d3-flame-graph)) for visualization. D3-Flame-Graph (by Spiermar) works well for interactive flame charts. Use Webpack or Vite to bundle.  
- **WebSockets:** Either a Python async server or a lightweight Node proxy (e.g. with `ws`) can deliver profiler data.  
- **Storage:** In-memory for live profiling; optionally allow saving profiles to files (binary or JSON).  
- **Packaging:** The CLI and backend can be a Python package (installable via pip). For the frontend, serve static files or via `npm run build`.  

We would explicitly version-lock to current **stable releases** (e.g. React 18, Node 20, Rust stable, Python 3.15.x). Avoid experimental features beyond 3.15. 

## Four-Week Plan and Milestones  

**Week 1 (Sampler & Workload):**  
- *PID Attachment Engine:* Prototype a CLI (`tachyonpulse attach <PID>`) that simply invokes `python3.15 -m profiling.sampling attach <PID> --duration 10s --binary` and saves output. Verify it can attach to a test Python script and dump a binary profile. Handle errors for version mismatch or permission.   
- *Workload Simulator:* Build a test FastAPI (or asyncio) service that simulates realistic load, with endpoints that include deliberate inefficiencies (e.g. `await asyncio.sleep(0.05)`, `json.loads()`, CPU loops). Also add multi-threaded tasks. Use a client (e.g. `locust` or `asyncio` script) to generate concurrent requests and background tasks (e.g. simulating a Celery worker).  
- **Demo 1:** Show that TachyonPulse can attach to this service and produce a raw sample dump or flamegraph (static HTML) using Tachyon itself (e.g. run `profiling.sampling attach`).  

*Acceptance:* CLI should attach without restarting the service, produce a profile file or console output. The simulator should generate CPU spikes and event-loop blocks.

**Week 2 (Async & UI Skeleton):**  
- *Async-Aware Stacks:* Integrate `--async-aware` into attachment. Parse Tachyon’s output (e.g. using `replay --flamegraph`) to get folded stacks. Confirm that asynchronous chains are reconstructed (e.g. the flamegraph shows logical tasks rather than just the event loop frame).  
- *Blocking Detection:* Implement a basic analyzer that scans recent samples and flags any frame (by function name) that appeared continuously for >20ms. For example, check if the same sample appears in 20 successive sample ticks. Mark that function/coroutine as a blocker.  
- *Static UI:* Scaffold the React dashboard. Include an empty flamegraph component, a button to start/stop profiling, and a pane to show alerts (blockers). The backend can be stubbed to send dummy data.  
- *Overhead Audit:* Measure baseline throughput of the test service (requests/sec). Then attach TachyonPulse at default 1 kHz sampling for 60s and re-measure throughput. Compute overhead percentage (target <2%). Use a realistic load. Document the results. If overhead is >2%, tune sampling rate (e.g. 1 kHz is likely fine; 5 kHz may slow).  
- **Demo 2:** Show dashboard fetching a profile and rendering a flamegraph (even if static). Demonstrate detection of a hidden 50 ms `time.sleep` (or `json.loads()`) call: e.g., the flamegraph or alerts should indicate that function as the culprit.  

*Acceptance:* Async chains are correctly shown in profile; overhead benchmark (with error bars) confirms <5% overhead; UI can render a static flamegraph from profile JSON and highlight a known blocking function.

**Week 3 (Differential & Streaming):**  
- *Differential Analysis:* Implement a diff engine. Either use Tachyon’s `--diff-flamegraph` (fixing any known normalization bug) or custom code. The engine should take two profiles (A vs B) and produce a list of functions with increased CPU%. Emit a diff flamegraph (e.g. highlight in red where CPU went up). Test with modified code (like incrementing a sleep).  
- *Live Streaming:* Set up the WebSocket server: every 2–5 seconds, pull the latest folded stacks from the sampler and send to connected clients. Integrate with the React frontend so that it updates the flamegraph in real-time (e.g. adding new samples or refreshing entire graph).  
- **Demo 3:** Show a continuous profiling session: the flamegraph on UI updates live as requests come in. Show two snapshots (before/after code change) and display the diff flamegraph highlighting regressions (functions where “Current Self” > “Baseline Self”).  

*Acceptance:* Real-time profiling works (graph updates without page reload). Differential view clearly flags changed functions. Correct handling of Tachyon’s diff output (with normalized times fixed as needed).

**Week 4 (Hung Snapshots & Polishing):**  
- *Hung-Process Trigger:* Allow configuring a “hang detector” (e.g. if a health check or request takes >1s). On such an event, automatically run `profiling.sampling dump` (blocking or non-blocking) on the target to capture all threads. Save the thread dump (call stacks for each thread). Make it accessible in UI (e.g. a modal listing stacks).  
- *Search/Filter & Export:* In the UI, enable searching by function name and filtering by thread/task. Add an “Export HTML report” which collects current flamegraph (as interactive SVG/HTML) and event logs.  
- *Event-Loop Alerts:* Flesh out the blocker alerts with color coding (e.g. show % of time). Possibly categorize “IO blocker” vs “CPU blocker” if inferrable (e.g. if stack includes `time.sleep` vs `socket.recv`). If `sys.monitoring` was used as probe (unlikely), skip. Otherwise, base alerts on sampling anomalies.  
- *Tests & CI:* Write automated tests: unit tests for diff logic, integration tests launching a dummy server and attaching (mocking Tachyon output), UI snapshot tests (optional). Set up CI pipeline.  
- *Final Audit:* Re-run benchmarks, especially on threaded loads and async loads, to ensure overhead stays minimal. Compile a summary table of profiling cost vs request throughput (with confidence intervals).  

*Acceptance:* All UI features function; dumping on hang works; final overhead <5% at chosen sampling rate. The product is documented with clear instructions, and all tests pass.

Throughout, we will maintain a **Milestone matrix** that tracks tasks, responsible person, and completion criteria. If any scope is unachievable (e.g. true blocker detection), we will replace it with a clear explanation and the best effort implementation.

## Benchmark Methodology  
To measure overhead, we will run controlled benchmarks. For example: deploy the FastAPI demo server; run `wrk` or `locust` for a fixed duration to measure baseline RPS and latency (with no profiler). Then run it again with `tachyonpulse attach` at various sampling rates (1kHz, 5kHz, blocking vs non-blocking) under the same load. We will record mean and p99 latency, CPU usage, and throughput. Overhead = (baseline vs profiled) difference. We expect under ~2–3% at 1kHz non-blocking (Frame pointer PEP suggests ~2% overhead from pointer maintenance). We'll include error bars (multiple runs) to ensure statistically significant results. If overhead is too high, we can lower rate or switch to non-blocking mode. We **will not** claim “zero overhead” – instead we’ll report measured overhead with confidence intervals.

## Pseudocode Sketches  
Below is a high-level sketch of critical flows (details to be refined in implementation):

```python
# Example: Attaching and sampling
def sample_target(pid, duration, async_aware=False):
    cmd = ["python3.15", "-m", "profiling.sampling", "attach", str(pid),
           "-d", str(duration), "-r", "1khz"]
    if async_aware:
        cmd += ["--async-aware"]
    # e.g. save binary output
    cmd += ["--binary", "-o", "profile.bin"]
    subprocess.run(cmd, check=True)
    # Convert binary to folded stacks JSON (via replay)
    folded = subprocess.check_output(["python3.15","-m","profiling.sampling",
                                      "replay","--flamegraph","-o","-", "profile.bin"])
    return parse_flamegraph(folded)
```

```rust
// Example: Diff engine in Rust (pseudo)
fn diff_profiles(baseline: &FoldedStacks, current: &FoldedStacks) -> DiffResult {
    // For each stack or function, compute diff of counts.
    let mut diff = HashMap::new();
    for (stack, count) in current.iter() {
        diff.insert(stack.clone(), count - baseline.get(stack).unwrap_or(0));
    }
    // Optionally combine related stacks by common prefix (functions).
    // Return data structure for frontend (e.g. JSON).
    diff
}
```

These are sketches; real code will handle I/O, errors, etc. All code will be thoroughly documented.

## Testing Strategy  
- **Unit Tests:** For Python code: test parsing Tachyon output (folded stacks, diff). For Rust code: test diff logic on synthetic data. For front-end: component snapshot tests (flamegraph renders on sample data).  
- **Integration Tests:** Spin up a simple target service within a test, run TachyonPulse attach against it, and verify output has expected keys (e.g. known functions appear in flamegraph). Use pytest with `subprocess` or `pexpect`.  
- **Compatibility Matrix:** Test on Linux (Ubuntu), macOS, and Windows if possible. Check at least one scenario on each OS (though trainees may focus on Linux).  
- **Security Tests:** Attempt to attach without privileges (expect failure), ensure we handle errors gracefully. Test CLI help messages.  
- **Chaos/Fault Tests:** Kill the target process mid-profile to see if TachyonPulse recovers. Stress test by running multiple back-to-back profiles.  
- **Benchmarking Tests:** Automate the overhead measurement with a performance test framework (like `pytest-benchmark`), verifying overhead under threshold.

All tests and results will be documented. We will use CI (GitHub Actions) to run unit tests on each commit.

## Risks & Fallbacks  
- **Tachyon Unavailable or Unstable:** If Python 3.15 is not available in the deployment environment, the core plan fails. As a fallback, we could integrate **py-spy** for older versions: py-spy can attach to any CPython and output flamegraphs. We would lose async-aware stacks and differential from Tachyon, but could still provide basic profiling. We should list this explicitly: *Go/No-go:* If target must run <3.15 and we cannot upgrade, we fallback to py-spy mode.  
- **Permissions Blocked:** In locked-down containers (ptrace disabled, no root), external attach may be disallowed. The fallback might be to require running TachyonPulse as an agent (sidecar) inside the same process, but that’s a different product. For now, we will clearly note that root/CAP needed (citing [25]) and if not available, profiling cannot proceed.  
- **High Overhead Concern:** If profiling at needed rate causes >5% slow-down, we may reduce rate or sample shorter windows. We’ll avoid misclaims by phrasing overhead as “~1–3% with default settings” (and cite our benchmarks).  
- **Async Reconstruction Limits:** If Tachyon’s async mode misses something (e.g. custom event loops), we must detect this. The fallback is to at least profile the underlying thread stacks. We will note that *fully accurate task-tree discovery* is not guaranteed unless `asyncio` is used and imported.  
- **sys.monitoring Feasibility:** We suspect pure external `sys.monitoring` for blocking detection is not feasible. We’ll document this and not promise a silver-bullet. If the team finds a clever hack, it will be bonus. Otherwise, rely on our sampling heuristic.  
- **UI Complexity:** Real-time flamegraphs in React can be tricky. We’ll mitigate by using existing libraries. If real-time streaming proves too complex in 4 weeks, we can fall back to periodic manual refresh or a simpler UI that reloads on button click.  
- **Scope Creep:** Given only 4 weeks and likely a small team, we must prioritize a working MVP: focus on core profiling and basic UI. Features like “exportable HTML report” or “search filtering” are lower priority than capturing and displaying the data.

We will maintain a concise risk register and re-assess after each milestone. If major issues arise (e.g. Tachyon diff-flamegraph bug), we will adjust the plan (e.g. implement our own normalization fix).

## Conclusion: MVP Architecture  
In summary, the recommended MVP is:

- **Backend:** Python (requires 3.15) with minimal CLI that wraps Tachyon. A FastAPI/WebSocket server handles commands and pushes JSON data.  
- **Sampler:** Leverage `profiling.sampling` as the engine (no need to re-implement sampling).  
- **Aggregator:** Use Rust for diff/aggregate (optional; Python OK if simpler).  
- **UI:** React + D3 flamegraph (existing lib) + simple controls.

This meets the core goal: a **self-hosted, near-zero-overhead APM** for Python. It parallels commercial tools (Pyroscope, Datadog), but is sized for a student team to deliver a prototype: no full-scale product polish, but a technically honest implementation. All claims are grounded in Python’s 3.15 features and existing profiler research.

**Sources:** Python 3.15 PEPs and docs; Tachyon usage guides; talkpython.fm coverage; `py-spy` GitHub; sys.monitoring docs. All are cited above. Images of Tachyon output and flamegraphs illustrate expected output.