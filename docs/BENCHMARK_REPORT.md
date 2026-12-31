# TachyonPulse test and benchmark report

Date: 2026-12-27. Code: `main` at `5f204a4`, plus the new tests and benchmark scripts listed here.

## 1. Summary

| Question | Result |
|---|---|
| Do the tests pass? | Yes. 167 backend and 51 frontend tests pass. 3 more are marked as known bugs. |
| Does the dashboard production build work? | **No.** A CSS syntax error stops `npm run build`. |
| Profiler overhead on CPU-bound requests, `async` mode, 1 kHz | **13.2 % lower throughput** (95 % interval 7.6 to 21.3 %). Above the 2 % goal. |
| Profiler overhead on CPU-bound requests, `threads` mode, 1 kHz | 2.8 % (interval -2.9 to 5.8 %). **Unproven** either way. |
| Profiler overhead on sleep-heavy mixed traffic | **Not measurable with this test.** All six settings came out negative, which is not believable. |
| Slowest part of the control plane | Blocker detection and flame graph building on large profiles. |

All overhead numbers come from one laptop that was not idle. Treat them as a first measurement, not a product claim.

## 2. Machine and versions

| Item | Value |
|---|---|
| OS | Windows 11 (10.0.26300) |
| CPU | Intel Core i5-10210U, 4 cores / 8 threads, 1.6 GHz base |
| RAM | 7.84 GB, about 1.2 GB free when the benchmarks started |
| Other load | Not quiet. An editor and a Vite dev server were running. CPU load was 46 % at the start, 14 % at the end. |
| Control plane and tests | CPython 3.14.3 |
| Target and sampler | CPython 3.15.0a6 |
| Node.js | 26.14.0 |

Raw machine readings: [machine.json](../benchmarks/results/2026-12-27/machine.json).

## 3. Tests

### 3.1 Before and after

| Measure | Before | After |
|---|---:|---:|
| Backend tests | 51 | 170 (167 pass, 3 known bugs) |
| Backend line coverage | 79 % | 90 % |
| Frontend tests | 17 | 51 |
| Frontend test files | 4 | 9 |

No backend test was skipped, so the real-attach tests against CPython 3.15 did run. Frontend line coverage was not measured.

### 3.2 What the new tests check

| File | Checks |
|---|---|
| `tests/unit/test_storage.py` | Artifact path safety, size cap, atomic writes, retention, pinned profiles, rollback |
| `tests/unit/test_sampler_capture.py` | Sampler success, empty, failure, timeout, cancel, oversized output (fake subprocess) |
| `tests/unit/test_watchdog.py` | Failure threshold, cooldown, dump errors, stop |
| `tests/unit/test_cli.py` | All five CLI commands and their error codes |
| `tests/unit/test_target_access.py` | Process ownership, PID identity, safe local paths, OpenAPI route eligibility |
| `tests/unit/test_record_and_hub.py` | Recorder launcher, slow WebSocket clients, parser edge cases |
| `tests/integration/test_api_guards.py` | Local-only traffic routes, input limits, 404s, CORS, audit log |
| `frontend/src/api/client.test.ts` | Token header, error mapping, unreachable backend |
| `frontend/src/hooks/useWebSocket.test.tsx` | Auth message, heartbeats, stale state, backoff, close codes |
| `frontend/src/hooks/useProfiling.test.tsx` | Session resume, alert merging, failures, bad saved settings |
| `frontend/src/components/common.test.tsx` | Byte and time formatting, hotspot table |
| `frontend/src/pages/Differential.test.tsx` | Profile selection, URL parameters, server errors |

Coverage still low: `monitoring/traffic_observer.py` shows 0 % because it runs inside the target process, where coverage is not collected. `tests/integration/test_live_traffic.py` does exercise it.

### 3.3 Problems found

No application code was changed. The three code bugs are recorded as `xfail(strict=True)` tests. When someone fixes one, its test starts failing as a reminder to remove the marker.

| # | Severity | Problem | Where |
|---|---|---|---|
| 1 | High | The production build fails: `lightningcss: Unexpected end of input`. Commit `5f204a4` left three duplicated rules and one extra `}`. Delete lines 211 to 214. Unit tests do not catch it because they do not process CSS. | `frontend/src/styles/workspace.css` |
| 2 | Medium | A health URL with a non-numeric port (`http://127.0.0.1:abc/`) passes validation. The HTTP client then raises an error the watchdog does not catch, and that watchdog stops without any alert. | `backend/tachyonpulse/monitoring/health_watchdog.py` |
| 3 | Low | When a slow WebSocket client misses updates, the `dropped_updates` count is written into a message shared with other clients. A client that lost nothing can be told it did. | `backend/tachyonpulse/streaming/websocket_manager.py` |
| 4 | Low | A sample count written as a superscript digit raises `ValueError` instead of `ParseError`. Real sampler output is unlikely to contain one. | `backend/tachyonpulse/analysis/normalizer.py` |

Status on 2026-12-31: all four are fixed. Bug 1 in PR #10, bug 2 in PR #11, bugs 3 and 4 afterwards. Their `xfail` markers are removed,
so the tests now guard against the bugs coming back. The logs below are from 2026-12-27 and still show the old results.

Full logs: [backend-tests.log](../benchmarks/results/2026-12-27/backend-tests.log), [backend-coverage.txt](../benchmarks/results/2026-12-27/backend-coverage.txt), [frontend-tests.log](../benchmarks/results/2026-12-27/frontend-tests.log).

## 4. Profiler overhead

### 4.1 Method

`benchmarks/paired.py` starts the demo target, sends traffic with 4 concurrent clients, and alternates runs with and without a profiling session. Each setting has 10 pairs of 6 second runs, with 2 second capture windows. Overhead is the loss in requests per second inside each pair. The interval is a 95 % bootstrap interval of the median. A positive number means profiling made the target slower.

### 4.2 CPU-bound requests (`/json`), 1 kHz

This is the useful measurement, because throughput depends directly on CPU time.

| Mode | Median overhead | 95 % interval | Requests/s, off to on | p50 ms, off to on | p99 ms, off to on | Pairs where profiled was faster |
|---|---:|---|---|---|---|---:|
| `async` | **13.19 %** | 7.61 to 21.28 | 30.3 to 25.2 | 128 to 153 | 185 to 243 | 1 of 10 |
| `threads` | 2.79 % | -2.90 to 5.83 | 37.1 to 35.4 | 105 to 110 | 159 to 155 | 4 of 10 |

The number covers the whole local system: the sampler reading the target, the control plane analysing and storing each window, and the load generator, which shares a Python process with the control plane. This test does not separate those three. The `async` and `threads` rows ran at different times, so compare each row's off and on values, not one row against the other.

### 4.3 Sleep-heavy mixed traffic (`/fast`, `/threaded`, `/block`, `/fast`)

| Mode | Rate | Median overhead | 95 % interval | Requests/s, off to on | Samples per run | Pairs where profiled was faster |
|---|---:|---:|---|---|---:|---:|
| `async` | 500 Hz | -3.41 % | -4.19 to -1.46 | 52.6 to 54.4 | 1,352 | 8 of 10 |
| `async` | 1000 Hz | -3.07 % | -3.87 to -2.52 | 52.8 to 54.3 | 2,758 | 10 of 10 |
| `async` | 2000 Hz | -3.79 % | -4.74 to -1.59 | 52.9 to 54.4 | 5,579 | 9 of 10 |
| `threads` | 500 Hz | -3.50 % | -4.82 to -1.68 | 52.5 to 54.5 | 9,718 | 9 of 10 |
| `threads` | 1000 Hz | -4.58 % | -5.33 to -3.52 | 52.5 to 54.7 | 19,538 | 10 of 10 |
| `threads` | 2000 Hz | -3.69 % | -4.92 to -3.25 | 52.7 to 54.6 | 39,158 | 10 of 10 |

A profiler cannot make its target faster, so this test has a bias. To check, `benchmarks/control.py` repeats the same design with no profiler at all.

| Placebo in place of the profiler | Median "overhead" | 95 % interval |
|---|---:|---|
| An unrelated process keeping one core busy | -1.19 % | -4.30 to -0.09 |
| An unrelated idle process requesting 1 ms Windows timer resolution | -0.73 % | -1.68 to 0.19 |

A busy process that profiles nothing also makes the target look faster, so part of the effect comes from the machine. The placebos do not explain all of it. A likely reason is that this traffic mostly waits on timers, and its speed depends on how Windows wakes sleeping processes more than on CPU time. That has not been proven. **Do not quote these rows as "zero overhead" or as a speedup.**

The earlier committed result, [async-1000.json](../benchmarks/results/async-1000.json) (median -3.21 %, interval -10.64 to +6.94 %), used this same traffic mix.

## 5. Demo route latency without profiling

8 concurrent clients, 10 seconds per route, no errors on any route.

| Route | What it does | Requests/s | Mean ms | p50 ms | p95 ms | p99 ms |
|---|---|---:|---:|---:|---:|---:|
| `/fast` | 5 ms async sleep | 329.4 | 24.1 | 21.7 | 39.7 | 61.6 |
| `/fix` | 50 ms async sleep | 117.1 | 68.1 | 65.3 | 82.6 | 90.4 |
| `/threaded` | 50 ms sleep in a thread | 144.9 | 55.1 | 54.5 | 57.6 | 66.8 |
| `/block` | 50 ms blocking sleep | **19.3** | 410.4 | 412.4 | 427.9 | 443.0 |
| `/json` | Parses a large JSON | 39.9 | 199.2 | 199.1 | 214.9 | 225.9 |
| `/cpu` | CPU loop | 10.7 | 738.7 | 728.2 | 863.8 | 866.0 |
| `/leak` | Keeps memory, capped | 321.7 | 24.8 | 21.0 | 25.7 | 31.0 |

The blocking sleep in `/block` costs 6 times the throughput of the async version in `/fix`. `/fast` asks for 5 ms and takes about 22 ms, which shows how coarse Windows timers are on this machine.

## 6. Control plane speed

Script: `benchmarks/components.py`. Median of 30 runs after one warm-up (10 runs for process listing). Synthetic inputs have 30 frames per stack.

### 6.1 Analysing one capture window (milliseconds, median / p95)

| Step | Real fixture (203 stacks) | 1,000 stacks | 10,000 stacks |
|---|---:|---:|---:|
| Parse sampler output | 4.1 / 6.1 | 38.4 / 59.5 | 328.6 / 469.3 |
| Merge by call path | 0.2 / 0.2 | 1.5 / 3.0 | 11.5 / 14.1 |
| Build flame graph | 0.6 / 1.5 | 47.9 / 75.1 | 465.8 / 596.8 |
| Rank hotspots | 0.4 / 0.9 | 13.2 / 16.0 | 66.2 / 70.0 |
| Detect blockers | 9.7 / 10.8 | 199.1 / 233.8 | 1,087.3 / 1,394.8 |
| **Full analysis** | 14.6 / 16.9 | 238.7 / 353.6 | **2,427.1 / 4,383.3** |
| Differential of two profiles | 1.4 / 2.4 | 157.0 / 227.8 | 1,139.6 / 1,781.4 |

Full analysis includes every step except parsing, plus the thread and task views. At 10,000 distinct stacks it takes longer than the default 2 second capture window, so live updates would fall behind. Blocker detection is the largest single step.

### 6.2 Storage (1,000-stack profile)

| Operation | Median ms | p95 ms |
|---|---:|---:|
| Save a profile (compress, write, insert) | 18.1 | 19.1 |
| Load a profile | 8.4 | 11.8 |
| List 50 sessions | 1.2 | 1.3 |
| List 200 sessions | 4.4 | 4.8 |

### 6.3 Compression level (793,634 bytes of profile JSON)

| gzip level | Median ms | Output bytes |
|---:|---:|---:|
| 1 | 1.7 | 158,542 |
| 3 | 3.4 | 92,961 |
| 6 | 10.0 | 43,855 |
| 9 (current) | 11.3 | 39,095 |

Level 3 saves about 8 ms per window and uses 2.4 times the disk. Level 6 saves about 1 ms. Synthetic stacks may compress differently from real ones.

### 6.4 Sending one snapshot to WebSocket clients

| Clients | Median ms | p95 ms |
|---:|---:|---:|
| 1 | 11.1 | 12.1 |
| 10 | 112.0 | 117.5 |
| 50 | 551.0 | 577.6 |

The cost grows with the number of clients because the same snapshot is turned into JSON once per client. This benchmark copies that serialisation step; it does not open network connections.

### 6.5 Other costs

| Item | Result |
|---|---|
| Route recorder, added time per request | 10.1 microseconds (28.3 without, 39.0 with) |
| Listing Python processes (21 found) | 154.7 ms |

The recorder figure comes from calling a tiny app directly in memory, 2,000 requests per round, 15 rounds.

### 6.6 Flame graph layout in the browser code (Node.js, 1600 px wide)

| Tree nodes | Boxes drawn | Median ms | p95 ms |
|---:|---:|---:|---:|
| 100 | 100 | 0.07 | 0.26 |
| 1,000 | 1,000 | 0.31 | 1.04 |
| 4,000 | 1,000 | 0.25 | 0.51 |
| 20,000 | 1,250 | 0.34 | 1.72 |

Layout is not a bottleneck. Drawing in a real browser was not measured.

## 7. Suggested next steps, by measured impact

| Order | Change | Evidence |
|---:|---|---|
| 1 | Fix the CSS error so the dashboard builds | Problem 1 |
| 2 | Find where the 13 % in `async` mode comes from: run the sampler alone, then with the control plane in its own process | 4.2 |
| 3 | Speed up blocker detection, for example by matching each unique frame label once | 6.1 |
| 4 | Serialise each snapshot once and send the same text to every client | 6.4 |
| 5 | Fix bugs 2 to 4 | 3.3 |
| 6 | Try gzip level 3 or 6 | 6.3 |

Listing sessions and flame graph layout need no work at these sizes.

## 8. Limits of this report

- One Windows laptop, not idle. Linux and macOS were not tested.
- The overhead runs are short (6 seconds each) and use a demo target, not a real service.
- Overhead excludes browser drawing and network streaming to a dashboard.
- The `async_all` and `cpu` modes were not benchmarked. CPU-bound traffic was tested at 1 kHz only.
- Memory use of the profiler and the target was not measured.
- Production bundle size and load time were not measured, because the build fails.

## 9. How to reproduce

```powershell
# Tests
.\.venv-backend\Scripts\python.exe -m pytest tests -c backend/pyproject.toml --rootdir . -rsx
npm.cmd --prefix frontend test

# All benchmarks, about 30 minutes; writes benchmarks/results/<today>/
.\benchmarks\run_all.ps1
```

Coverage used `coverage run --source=backend/tachyonpulse -m pytest ...`. The `coverage` package is not a project dependency.

The first run of these results used `run_all.ps1` for sections 5 and 6 and the mixed traffic matrix. The CPU-bound runs and placebos were run afterwards with the same arguments that the script now contains.

## 10. Raw results

All files are in [benchmarks/results/2026-12-27/](../benchmarks/results/2026-12-27/).

| File | Content |
|---|---|
| `paired-<mode>-<rate>.json` | Every trial of the mixed traffic matrix |
| `paired-cpu-<mode>-1000.json` | Every trial of the CPU-bound runs |
| `control-spin.json`, `control-timer.json` | Placebo trials |
| `routes.json` | Per-route latency |
| `components.json` | Control plane timings, with min and max |
| `flame_layout.json` | Layout timings |
| `benchmarks.log` | Console output of the main run |
| `backend-tests.log`, `backend-coverage.txt`, `frontend-tests.log` | Test output |
| `machine.json` | Machine state before and after |

The appendices below copy the trial data and test output into this document.

## 11. Follow-up: where the async overhead comes from (2026-12-28)

Script: `benchmarks/overhead_breakdown.py`. It uses the same CPU-bound workload as section 4.2 (`/json`, 4 clients, 6 second runs), with 6 alternating pairs per arm. Each arm turns on one piece. Free memory was about 1 GB, so the run used 6 pairs instead of 10. Background CPU load was 12 to 16 %.

| Arm | What runs next to the target | Median slowdown | 95 % interval | Sampler CPU (% of one core) |
|---|---|---:|---|---:|
| `sampler-async`, 500 Hz | Async sampler only | 16.7 % | 1.5 to 22.6 | 21 |
| `sampler-async`, 1000 Hz | Async sampler only | 8.3 % | 3.1 to 27.0 | 30 |
| `sampler-async`, 2000 Hz | Async sampler only | 12.1 % | 9.1 to 21.0 | 42 |
| `sampler-threads`, 1000 Hz | Thread sampler only | 3.0 % | -21.0 to 11.8 | 24 |
| `spin` | A process keeping one core busy, no profiler | **10.3 %** | 6.3 to 16.1 | 0 |
| `full-api`, 1000 Hz | Full product, control plane in its own process | 8.8 % | 1.5 to 46.4 | 32 |
| `full-inproc`, 1000 Hz | Full product, control plane in the load generator's process (as `paired.py`) | 13.8 % | 1.6 to 23.9 | 28 |

The control plane used 1.8 % of one core in `full-api`.

What this shows:

1. The control plane is not the cause. It uses under 2 % of a core, and `full-api` costs about the same as the sampler alone.
2. The sampler's CPU use grows with the rate (21 → 30 → 42 %), but the slowdown does not. All three rates fall between 8 and 17 %, and their intervals overlap.
3. A process that profiles nothing and just keeps one core busy costs 10 %. So on this laptop, a CPU-bound target slows by about this much whenever any second busy process runs. The cost does not come from anything particular to async sampling.
4. The gap between `async` (13.2 %) and `threads` (2.8 %) in section 4.2 is not confirmed. Here the thread sampler's interval spans -21 to 12 %.
5. Running the control plane inside the load generator may add a few points (13.8 vs 8.8 %). The intervals overlap, so this is not proven.

Likely mechanism, **not proven**: the i5-10210U has 4 physical cores and a shared power budget. A second busy process can lower the clock speed or share a physical core with the target. A test that pins the target and the sampler to separate physical cores would confirm or rule this out.

Practical meaning: on a busy 4-core laptop, expect a CPU-bound service to run about 10 % slower while any profiler process runs beside it. A lower rate cuts the sampler's CPU use but did not measurably cut the slowdown here. Machines with spare cores should be measured separately.

Raw data: [benchmarks/results/2026-12-28/](../benchmarks/results/2026-12-28/) (`overhead-breakdown.json`, `overhead-breakdown-sampler-async-500.json`, `overhead-breakdown-sampler-async-2000.json`, `overhead-breakdown.log`).

## Appendix A. Every paired trial

Columns: requests per second, p50 and p99 in milliseconds. `On` is the profiled run, or the placebo run.

### paired-cpu-async-1000

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 23.91 | 25.02 | 165.8 | 155.9 | 199.2 | 203.2 | -4.64 |
| 2 | 28.86 | 22.82 | 136.3 | 158.5 | 165.8 | 278.1 | 20.93 |
| 3 | 27.46 | 25.37 | 134.9 | 149.5 | 247.7 | 244.5 | 7.61 |
| 4 | 29.29 | 25.79 | 133.4 | 142.9 | 185.2 | 247.8 | 11.95 |
| 5 | 21.49 | 18.39 | 172.2 | 183.6 | 311.6 | 441.1 | 14.43 |
| 6 | 31.35 | 26.49 | 122.2 | 143.3 | 180.5 | 241.5 | 15.50 |
| 7 | 32.05 | 22.30 | 114.4 | 170.2 | 237.9 | 286.4 | 30.42 |
| 8 | 33.59 | 24.50 | 117.3 | 158.7 | 184.5 | 219.3 | 27.06 |
| 9 | 34.83 | 33.01 | 112.6 | 113.8 | 162.7 | 158.9 | 5.23 |
| 10 | 37.78 | 33.83 | 105.7 | 111.7 | 113.1 | 192.5 | 10.46 |

### paired-cpu-threads-1000

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 37.31 | 35.52 | 106.2 | 109.7 | 125.5 | 130.1 | 4.80 |
| 2 | 34.83 | 35.31 | 108.3 | 109.8 | 156.8 | 151.9 | -1.38 |
| 3 | 34.29 | 36.14 | 104.5 | 106.8 | 160.8 | 158.7 | -5.40 |
| 4 | 37.78 | 37.20 | 104.2 | 104.5 | 126.8 | 140.6 | 1.54 |
| 5 | 38.66 | 36.01 | 102.3 | 109.6 | 115.3 | 129.6 | 6.85 |
| 6 | 38.53 | 36.97 | 101.4 | 106.0 | 169.2 | 131.6 | 4.05 |
| 7 | 39.20 | 33.96 | 101.0 | 113.8 | 122.2 | 159.3 | 13.37 |
| 8 | 30.59 | 34.96 | 130.8 | 110.1 | 202.6 | 158.0 | -14.29 |
| 9 | 36.84 | 34.77 | 105.7 | 110.9 | 173.2 | 182.5 | 5.62 |
| 10 | 30.22 | 30.34 | 125.5 | 128.9 | 200.1 | 170.5 | -0.40 |

### paired-async-500

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 52.96 | 54.43 | 65.7 | 62.9 | 168.3 | 165.7 | -2.78 |
| 2 | 52.13 | 54.22 | 68.4 | 60.9 | 170.4 | 166.6 | -4.01 |
| 3 | 54.33 | 54.21 | 61.5 | 63.6 | 166.3 | 166.6 | 0.22 |
| 4 | 52.31 | 54.32 | 64.8 | 65.7 | 171.6 | 163.2 | -3.84 |
| 5 | 51.69 | 54.40 | 65.3 | 63.7 | 222.2 | 165.7 | -5.24 |
| 6 | 52.05 | 54.33 | 63.6 | 62.8 | 178.1 | 168.5 | -4.38 |
| 7 | 52.45 | 54.60 | 64.4 | 61.7 | 210.1 | 167.7 | -4.10 |
| 8 | 54.39 | 54.36 | 63.9 | 64.7 | 166.4 | 169.1 | 0.06 |
| 9 | 53.36 | 54.80 | 63.6 | 62.1 | 172.6 | 165.8 | -2.70 |
| 10 | 52.77 | 54.34 | 62.9 | 63.2 | 169.3 | 168.5 | -2.98 |

### paired-async-1000

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 52.84 | 53.75 | 64.6 | 64.8 | 169.9 | 182.3 | -1.72 |
| 2 | 52.94 | 54.45 | 68.0 | 62.0 | 169.4 | 166.2 | -2.85 |
| 3 | 52.91 | 54.35 | 66.6 | 60.6 | 168.4 | 163.0 | -2.72 |
| 4 | 51.58 | 52.78 | 68.5 | 63.7 | 169.3 | 173.3 | -2.33 |
| 5 | 52.83 | 54.65 | 65.5 | 64.6 | 168.7 | 161.9 | -3.45 |
| 6 | 52.43 | 54.15 | 64.5 | 64.2 | 169.7 | 162.0 | -3.28 |
| 7 | 52.99 | 54.75 | 64.5 | 63.3 | 167.4 | 164.4 | -3.32 |
| 8 | 52.05 | 54.70 | 66.7 | 60.3 | 183.9 | 170.8 | -5.09 |
| 9 | 52.82 | 54.24 | 63.9 | 61.7 | 175.1 | 169.9 | -2.69 |
| 10 | 51.88 | 54.17 | 65.8 | 63.0 | 208.7 | 162.6 | -4.41 |

### paired-async-2000

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 52.48 | 55.25 | 64.9 | 62.4 | 169.1 | 160.1 | -5.28 |
| 2 | 51.75 | 54.15 | 65.7 | 63.9 | 215.4 | 160.9 | -4.64 |
| 3 | 53.17 | 54.98 | 63.4 | 60.7 | 171.0 | 164.2 | -3.40 |
| 4 | 54.83 | 54.34 | 61.4 | 58.2 | 170.3 | 166.8 | 0.89 |
| 5 | 52.66 | 55.07 | 68.3 | 63.4 | 167.5 | 162.8 | -4.58 |
| 6 | 53.77 | 54.33 | 63.1 | 63.2 | 171.7 | 165.7 | -1.04 |
| 7 | 52.18 | 54.36 | 63.9 | 61.8 | 181.1 | 205.9 | -4.18 |
| 8 | 51.82 | 54.36 | 66.6 | 63.5 | 177.7 | 164.9 | -4.90 |
| 9 | 53.31 | 54.18 | 65.7 | 63.3 | 172.0 | 166.7 | -1.63 |
| 10 | 53.35 | 54.49 | 64.6 | 63.8 | 166.4 | 165.2 | -2.14 |

### paired-threads-500

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 51.80 | 54.53 | 66.2 | 64.5 | 174.8 | 162.1 | -5.27 |
| 2 | 52.34 | 54.44 | 64.7 | 65.2 | 183.4 | 166.7 | -4.01 |
| 3 | 52.08 | 54.59 | 65.1 | 63.7 | 179.7 | 162.3 | -4.82 |
| 4 | 54.71 | 54.28 | 62.8 | 62.9 | 165.0 | 171.3 | 0.79 |
| 5 | 54.51 | 55.05 | 58.2 | 59.1 | 162.6 | 165.3 | -0.99 |
| 6 | 53.51 | 54.41 | 65.4 | 60.5 | 166.0 | 163.3 | -1.68 |
| 7 | 52.73 | 54.25 | 62.7 | 60.6 | 210.9 | 169.9 | -2.88 |
| 8 | 51.66 | 54.52 | 64.8 | 62.3 | 213.0 | 203.8 | -5.54 |
| 9 | 52.94 | 54.67 | 62.7 | 62.4 | 210.5 | 171.6 | -3.27 |
| 10 | 52.27 | 54.22 | 65.4 | 63.4 | 181.2 | 161.9 | -3.73 |

### paired-threads-1000

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 51.85 | 54.45 | 67.2 | 63.9 | 171.2 | 163.0 | -5.01 |
| 2 | 52.51 | 55.03 | 65.0 | 60.0 | 170.5 | 168.7 | -4.80 |
| 3 | 52.26 | 54.80 | 63.7 | 63.4 | 178.7 | 162.6 | -4.86 |
| 4 | 52.80 | 55.10 | 65.5 | 63.1 | 174.8 | 161.8 | -4.36 |
| 5 | 52.90 | 54.37 | 64.9 | 62.5 | 174.2 | 167.3 | -2.78 |
| 6 | 53.78 | 54.64 | 63.8 | 61.1 | 173.4 | 166.0 | -1.60 |
| 7 | 52.66 | 55.71 | 65.3 | 61.9 | 168.0 | 165.7 | -5.79 |
| 8 | 52.31 | 54.54 | 65.1 | 59.4 | 172.1 | 166.4 | -4.26 |
| 9 | 52.52 | 54.52 | 65.6 | 62.8 | 218.4 | 165.6 | -3.81 |
| 10 | 51.43 | 54.87 | 64.1 | 60.5 | 173.5 | 166.7 | -6.69 |

### paired-threads-2000

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 52.66 | 54.79 | 65.3 | 58.5 | 177.6 | 205.8 | -4.04 |
| 2 | 52.43 | 55.01 | 66.5 | 60.1 | 169.6 | 165.8 | -4.92 |
| 3 | 52.31 | 54.10 | 63.3 | 60.0 | 213.1 | 167.6 | -3.42 |
| 4 | 51.91 | 55.10 | 64.1 | 61.8 | 175.8 | 166.6 | -6.15 |
| 5 | 51.72 | 54.64 | 68.4 | 60.2 | 174.8 | 166.4 | -5.65 |
| 6 | 52.71 | 54.64 | 67.0 | 61.5 | 173.4 | 167.2 | -3.66 |
| 7 | 52.81 | 54.35 | 67.5 | 60.9 | 163.8 | 170.9 | -2.92 |
| 8 | 52.88 | 54.60 | 64.9 | 63.4 | 170.0 | 165.5 | -3.25 |
| 9 | 52.76 | 54.46 | 64.1 | 59.4 | 172.6 | 165.7 | -3.22 |
| 10 | 53.02 | 54.99 | 66.5 | 59.8 | 172.1 | 166.0 | -3.72 |

### control-spin

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 53.38 | 54.41 | 65.2 | 58.1 | 207.7 | 166.1 | -1.93 |
| 2 | 54.53 | 54.38 | 62.1 | 60.2 | 162.2 | 167.5 | 0.28 |
| 3 | 52.28 | 54.87 | 65.8 | 58.1 | 207.2 | 165.6 | -4.95 |
| 4 | 54.43 | 54.67 | 62.6 | 60.3 | 165.7 | 169.7 | -0.44 |
| 5 | 54.48 | 54.70 | 61.9 | 60.3 | 167.5 | 166.5 | -0.40 |
| 6 | 53.28 | 54.70 | 64.1 | 60.6 | 173.0 | 165.0 | -2.67 |
| 7 | 54.41 | 54.55 | 61.4 | 58.9 | 206.0 | 200.4 | -0.26 |
| 8 | 51.69 | 54.24 | 63.8 | 58.6 | 172.7 | 165.8 | -4.93 |
| 9 | 52.06 | 54.30 | 62.2 | 59.9 | 213.5 | 165.8 | -4.30 |
| 10 | 54.47 | 54.35 | 64.9 | 60.2 | 164.9 | 164.8 | 0.22 |

### control-timer

| Pair | Off req/s | On req/s | Off p50 | On p50 | Off p99 | On p99 | Overhead % |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 52.48 | 52.38 | 67.7 | 63.8 | 169.4 | 177.1 | 0.19 |
| 2 | 51.76 | 52.63 | 65.8 | 66.4 | 175.8 | 174.1 | -1.68 |
| 3 | 54.37 | 52.68 | 60.5 | 64.0 | 203.9 | 173.7 | 3.11 |
| 4 | 52.65 | 53.12 | 63.9 | 66.2 | 212.0 | 169.2 | -0.89 |
| 5 | 51.86 | 52.49 | 64.3 | 66.2 | 175.1 | 169.4 | -1.21 |
| 6 | 52.44 | 52.73 | 67.1 | 65.0 | 181.6 | 173.9 | -0.55 |
| 7 | 53.14 | 54.26 | 65.0 | 61.8 | 169.9 | 170.2 | -2.11 |
| 8 | 52.69 | 52.99 | 66.9 | 64.6 | 168.6 | 171.4 | -0.57 |
| 9 | 52.61 | 52.31 | 63.3 | 63.1 | 169.9 | 170.6 | 0.57 |
| 10 | 52.65 | 54.48 | 64.7 | 62.7 | 178.7 | 167.2 | -3.48 |

## Appendix B. Test output

### Backend tests

```text
tests/integration/test_api_demo.py::test_health_and_settings PASSED      [  0%]
tests/integration/test_api_demo.py::test_history_and_load_guards PASSED  [  1%]
tests/integration/test_api_demo.py::test_demo_session_streams_snapshots_over_websocket PASSED [  1%]
tests/integration/test_api_demo.py::test_stop_is_idempotent_and_session_completes PASSED [  2%]
tests/integration/test_api_demo.py::test_profile_save_analysis_diff_and_reports PASSED [  2%]
tests/integration/test_api_demo.py::test_diff_rejects_incompatible_modes PASSED [  3%]
tests/integration/test_api_demo.py::test_validation_and_error_shapes PASSED [  4%]
tests/integration/test_api_demo.py::test_unknown_session_websocket_closes PASSED [  4%]
tests/integration/test_api_demo.py::test_foreign_origin_websocket_rejected PASSED [  5%]
tests/integration/test_api_demo.py::test_token_required_when_configured PASSED [  5%]
tests/integration/test_api_demo.py::test_stale_sessions_failed_on_restart PASSED [  6%]
tests/integration/test_api_guards.py::test_traffic_endpoints_are_local_only[10.0.0.9-http://127.0.0.1-None] PASSED [  7%]
tests/integration/test_api_guards.py::test_traffic_endpoints_are_local_only[127.0.0.1-http://dashboard.example-None] PASSED [  7%]
tests/integration/test_api_guards.py::test_traffic_endpoints_are_local_only[127.0.0.1-http://127.0.0.1-http://evil.example] PASSED [  8%]
tests/integration/test_api_guards.py::test_local_dashboard_may_list_traffic PASSED [  8%]
tests/integration/test_api_guards.py::test_health_target_lifecycle PASSED [  9%]
tests/integration/test_api_guards.py::test_health_target_limits[change0] PASSED [ 10%]
tests/integration/test_api_guards.py::test_health_target_limits[change1] PASSED [ 10%]
tests/integration/test_api_guards.py::test_health_target_limits[change2] PASSED [ 11%]
tests/integration/test_api_guards.py::test_health_target_limits[change3] PASSED [ 11%]
tests/integration/test_api_guards.py::test_health_target_limits[change4] PASSED [ 12%]
tests/integration/test_api_guards.py::test_health_target_limits[change5] PASSED [ 12%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/sessions/sess_000000000000/profiles] PASSED [ 13%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/sessions/sess_000000000000/alerts] PASSED [ 14%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/sessions/sess_000000000000/metrics] PASSED [ 14%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/profiles/prof_000000000000] PASSED [ 15%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/profiles/prof_000000000000/analysis] PASSED [ 15%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/dumps/dump_000000000000] PASSED [ 16%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/dumps/not-an-id] PASSED [ 17%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/reports/rept_000000000000] PASSED [ 17%]
tests/integration/test_api_guards.py::test_missing_resources_are_404[/api/reports/not-an-id] PASSED [ 18%]
tests/integration/test_api_guards.py::test_list_limits[/api/sessions?limit=0] PASSED [ 18%]
tests/integration/test_api_guards.py::test_list_limits[/api/sessions?limit=201] PASSED [ 19%]
tests/integration/test_api_guards.py::test_list_limits[/api/sessions?offset=-1] PASSED [ 20%]
tests/integration/test_api_guards.py::test_list_limits[/api/alerts?limit=1001] PASSED [ 20%]
tests/integration/test_api_guards.py::test_list_limits[/api/reports?kind=other] PASSED [ 21%]
tests/integration/test_api_guards.py::test_session_input_limits[body0] PASSED [ 21%]
tests/integration/test_api_guards.py::test_session_input_limits[body1] PASSED [ 22%]
tests/integration/test_api_guards.py::test_session_input_limits[body2] PASSED [ 22%]
tests/integration/test_api_guards.py::test_session_input_limits[body3] PASSED [ 23%]
tests/integration/test_api_guards.py::test_session_input_limits[body4] PASSED [ 24%]
tests/integration/test_api_guards.py::test_session_input_limits[body5] PASSED [ 24%]
tests/integration/test_api_guards.py::test_session_input_limits[body6] PASSED [ 25%]
tests/integration/test_api_guards.py::test_demo_session_cannot_be_dumped_and_is_audited PASSED [ 25%]
tests/integration/test_api_guards.py::test_cors_allows_only_the_dashboard PASSED [ 26%]
tests/integration/test_application_report.py::test_template_privacy_and_uncovered_coverage PASSED [ 27%]
tests/integration/test_application_report.py::test_concurrent_async_wait_not_charged_for_other_request PASSED [ 27%]
tests/integration/test_application_report.py::test_application_persistence_html_and_thresholds PASSED [ 28%]
tests/integration/test_application_report.py::test_input_validation_and_auth PASSED [ 28%]
tests/integration/test_application_report.py::test_local_isolation_forest PASSED [ 29%]
tests/integration/test_application_report.py::test_live_example PASSED   [ 30%]
tests/integration/test_live_traffic.py::test_attach_request_correlation_and_detach PASSED [ 30%]
tests/integration/test_pid_http.py::test_catalog_and_snapshots_by_pid PASSED [ 31%]
tests/integration/test_real_tachyon.py::test_real_attach_finds_hidden_blocker_and_target_survives PASSED [ 31%]
tests/integration/test_real_tachyon.py::test_missing_and_foreign_targets_have_distinct_errors PASSED [ 32%]
tests/unit/test_analysis.py::test_flamegraph_totals_and_merge PASSED     [ 32%]
tests/unit/test_analysis.py::test_flamegraph_pruning_keeps_totals PASSED [ 33%]
tests/unit/test_analysis.py::test_hotspots_rank_by_self PASSED           [ 34%]
tests/unit/test_analysis.py::test_diff_normalizes_unequal_totals PASSED  [ 34%]
tests/unit/test_analysis.py::test_diff_tree_widths_non_negative_and_signed_delta PASSED [ 35%]
tests/unit/test_analysis.py::test_empty_diff_rejected PASSED             [ 35%]
tests/unit/test_analysis.py::test_detects_blockers_in_real_capture PASSED [ 36%]
tests/unit/test_analysis.py::test_detector_unavailable_for_non_async_modes PASSED [ 37%]
tests/unit/test_analysis.py::test_negative_controls_not_flagged PASSED   [ 37%]
tests/unit/test_analysis.py::test_below_threshold_not_flagged PASSED     [ 38%]
tests/unit/test_analysis.py::test_async_and_thread_summaries PASSED      [ 38%]
tests/unit/test_cli.py::test_attach_prints_hotspots_alerts_and_writes_json PASSED [ 39%]
tests/unit/test_cli.py::test_dump_prints_both_sections PASSED            [ 40%]
tests/unit/test_cli.py::test_processes_lists_compatibility PASSED        [ 40%]
tests/unit/test_cli.py::test_app_errors_exit_1_with_the_stable_code PASSED [ 41%]
tests/unit/test_cli.py::test_compare_prints_percentage_points PASSED     [ 41%]
tests/unit/test_cli.py::test_compare_refuses_different_modes PASSED      [ 42%]
tests/unit/test_cli.py::test_serve_warns_when_bound_beyond_loopback[127.0.0.1-False] PASSED [ 42%]
tests/unit/test_cli.py::test_serve_warns_when_bound_beyond_loopback[0.0.0.0-True] PASSED [ 43%]
tests/unit/test_hub_and_samplers.py::test_rate_parsing PASSED            [ 44%]
tests/unit/test_hub_and_samplers.py::test_command_flags_per_mode PASSED  [ 44%]
tests/unit/test_hub_and_samplers.py::test_failure_classification_has_distinct_codes PASSED [ 45%]
tests/unit/test_hub_and_samplers.py::test_demo_sampler_is_marked_synthetic_and_deterministic PASSED [ 45%]
tests/unit/test_hub_and_samplers.py::test_hub_coalesces_snapshots_but_keeps_alerts PASSED [ 46%]
tests/unit/test_hub_and_samplers.py::test_hub_reports_dropped_updates_and_replays_latest PASSED [ 47%]
tests/unit/test_hub_and_samplers.py::test_subscriber_timeout_returns_none PASSED [ 47%]
tests/unit/test_hub_and_samplers.py::test_health_url_loopback_only PASSED [ 48%]
tests/unit/test_normalizer.py::test_parses_real_tachyon_async_output PASSED [ 48%]
tests/unit/test_normalizer.py::test_task_names_do_not_affect_path_identity PASSED [ 49%]
tests/unit/test_normalizer.py::test_duplicate_paths_merge PASSED         [ 50%]
tests/unit/test_normalizer.py::test_malformed_rows_raise_not_skip[a.py:f:1] PASSED [ 50%]
tests/unit/test_normalizer.py::test_malformed_rows_raise_not_skip[a.py:f:1 x] PASSED [ 51%]
tests/unit/test_normalizer.py::test_malformed_rows_raise_not_skip[a.py:f:1 -3] PASSED [ 51%]
tests/unit/test_normalizer.py::test_malformed_rows_raise_not_skip[;;; 3] PASSED [ 52%]
tests/unit/test_normalizer.py::test_malformed_rows_raise_not_skip[a.py:f:1;;b.py:g:2 4] PASSED [ 52%]
tests/unit/test_normalizer.py::test_malformed_rows_raise_not_skip[ 4] PASSED [ 53%]
tests/unit/test_normalizer.py::test_limits PASSED                        [ 54%]
tests/unit/test_normalizer.py::test_split_label PASSED                   [ 54%]
tests/unit/test_record_and_hub.py::test_launcher_rejects_bad_interval[0] PASSED [ 55%]
tests/unit/test_record_and_hub.py::test_launcher_rejects_bad_interval[0.5] PASSED [ 55%]
tests/unit/test_record_and_hub.py::test_launcher_rejects_bad_interval[3601] PASSED [ 56%]
tests/unit/test_record_and_hub.py::test_publish_sends_the_token_only_when_set[None] PASSED [ 57%]
tests/unit/test_record_and_hub.py::test_publish_sends_the_token_only_when_set[s3cret] PASSED [ 57%]
tests/unit/test_record_and_hub.py::test_launcher_saves_completed_requests PASSED [ 58%]
tests/unit/test_record_and_hub.py::test_slow_client_loss_is_not_reported_to_fast_client XFAIL [ 58%]
tests/unit/test_record_and_hub.py::test_unsubscribed_client_receives_nothing PASSED [ 59%]
tests/unit/test_record_and_hub.py::test_closed_channel_is_not_replayed PASSED [ 60%]
tests/unit/test_record_and_hub.py::test_queue_of_must_keep_messages_stays_bounded PASSED [ 60%]
tests/unit/test_record_and_hub.py::test_non_ascii_digit_count_is_a_parse_error XFAIL [ 61%]
tests/unit/test_sampler_capture.py::test_complete_capture PASSED         [ 61%]
tests/unit/test_sampler_capture.py::test_idle_target_gives_an_empty_window[None] PASSED [ 62%]
tests/unit/test_sampler_capture.py::test_idle_target_gives_an_empty_window[] PASSED [ 62%]
tests/unit/test_sampler_capture.py::test_nonzero_exit_is_classified_and_stderr_stays_private PASSED [ 63%]
tests/unit/test_sampler_capture.py::test_malformed_output_is_a_parse_error PASSED [ 64%]
tests/unit/test_sampler_capture.py::test_oversized_output_is_rejected PASSED [ 64%]
tests/unit/test_sampler_capture.py::test_timeout_kills_only_the_sampler PASSED [ 65%]
tests/unit/test_sampler_capture.py::test_cancel_reaps_the_sampler PASSED [ 65%]
tests/unit/test_sampler_capture.py::test_spawn_failure_is_sampler_unavailable PASSED [ 66%]
tests/unit/test_sampler_capture.py::test_reused_pid_is_refused_before_spawning PASSED [ 67%]
tests/unit/test_storage.py::test_generated_ids_are_valid_and_paths_are_not PASSED [ 67%]
tests/unit/test_storage.py::test_artifact_store_rejects_caller_supplied_paths[<lambda>0] PASSED [ 68%]
tests/unit/test_storage.py::test_artifact_store_rejects_caller_supplied_paths[<lambda>1] PASSED [ 68%]
tests/unit/test_storage.py::test_artifact_store_rejects_caller_supplied_paths[<lambda>2] PASSED [ 69%]
tests/unit/test_storage.py::test_artifact_size_cap_writes_nothing PASSED [ 70%]
tests/unit/test_storage.py::test_failed_write_leaves_no_temp_file PASSED [ 70%]
tests/unit/test_storage.py::test_missing_artifacts_read_as_none PASSED   [ 71%]
tests/unit/test_storage.py::test_profile_round_trip PASSED               [ 71%]
tests/unit/test_storage.py::test_retention_prunes_oldest_but_keeps_pinned PASSED [ 72%]
tests/unit/test_storage.py::test_pin_unknown_profile_returns_false PASSED [ 72%]
tests/unit/test_storage.py::test_dump_retention_removes_row_and_file PASSED [ 73%]
tests/unit/test_storage.py::test_session_updates_are_limited_to_known_columns PASSED [ 74%]
tests/unit/test_storage.py::test_stale_sessions_are_failed_once PASSED   [ 74%]
tests/unit/test_storage.py::test_process_identity_includes_creation_time PASSED [ 75%]
tests/unit/test_storage.py::test_alerts_round_trip_and_transaction_rollback PASSED [ 75%]
tests/unit/test_storage.py::test_audit_detail_is_truncated PASSED        [ 76%]
tests/unit/test_storage.py::test_health_target_delete_reports_existence PASSED [ 77%]
tests/unit/test_target_access.py::test_control_plane_refuses_to_profile_itself PASSED [ 77%]
tests/unit/test_target_access.py::test_other_or_unknown_owner_is_denied[someone-else] PASSED [ 78%]
tests/unit/test_target_access.py::test_other_or_unknown_owner_is_denied[None] PASSED [ 78%]
tests/unit/test_target_access.py::test_allow_other_users_is_opt_in PASSED [ 79%]
tests/unit/test_target_access.py::test_identity_is_pid_plus_creation_time PASSED [ 80%]
tests/unit/test_target_access.py::test_missing_pid PASSED                [ 80%]
tests/unit/test_target_access.py::test_unknown_interpreter_version PASSED [ 81%]
tests/unit/test_target_access.py::test_local_paths_accepted[/] PASSED    [ 81%]
tests/unit/test_target_access.py::test_local_paths_accepted[/health] PASSED [ 82%]
tests/unit/test_target_access.py::test_local_paths_accepted[/items/{id}] PASSED [ 82%]
tests/unit/test_target_access.py::test_local_paths_accepted[/a-b/c_d.json] PASSED [ 83%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[health] PASSED [ 84%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[//elsewhere/] PASSED [ 84%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[/a/../b] PASSED [ 85%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[/./a] PASSED [ 85%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[/a?x=1] PASSED [ 86%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[/a#b] PASSED [ 87%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[/a b] PASSED [ 87%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[http://evil/] PASSED [ 88%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[/a@b] PASSED [ 88%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[/%2e%2e] PASSED [ 89%]
tests/unit/test_target_access.py::test_unsafe_paths_rejected[path10] PASSED [ 90%]
tests/unit/test_target_access.py::test_only_safe_get_routes_are_eligible PASSED [ 90%]
tests/unit/test_target_access.py::test_global_security_blocks_every_route PASSED [ 91%]
tests/unit/test_target_access.py::test_bad_documents_are_rejected[not json] PASSED [ 91%]
tests/unit/test_target_access.py::test_bad_documents_are_rejected[body1] PASSED [ 92%]
tests/unit/test_target_access.py::test_bad_documents_are_rejected[body2] PASSED [ 92%]
tests/unit/test_target_access.py::test_bad_documents_are_rejected[body3] PASSED [ 93%]
tests/unit/test_target_access.py::test_bad_documents_are_rejected[body4] PASSED [ 94%]
tests/unit/test_target_access.py::test_port_and_schema_path_are_checked[kwargs0] PASSED [ 94%]
tests/unit/test_target_access.py::test_port_and_schema_path_are_checked[kwargs1] PASSED [ 95%]
tests/unit/test_target_access.py::test_port_and_schema_path_are_checked[kwargs2] PASSED [ 95%]
tests/unit/test_watchdog.py::test_responses_below_500_are_healthy[200] PASSED [ 96%]
tests/unit/test_watchdog.py::test_responses_below_500_are_healthy[404] PASSED [ 97%]
tests/unit/test_watchdog.py::test_repeated_failures_dump_once_per_cooldown PASSED [ 97%]
tests/unit/test_watchdog.py::test_connection_errors_count_as_failures PASSED [ 98%]
tests/unit/test_watchdog.py::test_dump_failure_is_published_and_loop_continues PASSED [ 98%]
tests/unit/test_watchdog.py::test_stop_cancels_and_forgets_state PASSED  [ 99%]
tests/unit/test_watchdog.py::test_malformed_port_is_rejected XFAIL (...) [100%]
================= 167 passed, 3 xfailed, 1 warning in 44.45s ==================
```

### Backend coverage

```text
Name                                                  Stmts   Miss  Cover
-------------------------------------------------------------------------
backend\tachyonpulse\__init__.py                          1      0   100%
backend\tachyonpulse\analysis\__init__.py                 0      0   100%
backend\tachyonpulse\analysis\async_analyzer.py          28      0   100%
backend\tachyonpulse\analysis\blocker_detector.py        63      3    95%
backend\tachyonpulse\analysis\differential.py            69      4    94%
backend\tachyonpulse\analysis\flamegraph.py              61      1    98%
backend\tachyonpulse\analysis\normalizer.py              66      5    92%
backend\tachyonpulse\analysis\pipeline.py                14      0   100%
backend\tachyonpulse\analysis\thread_analyzer.py         23      0   100%
backend\tachyonpulse\api.py                             406     26    94%
backend\tachyonpulse\cli.py                              92      1    99%
backend\tachyonpulse\config.py                           31      0   100%
backend\tachyonpulse\core\__init__.py                     0      0   100%
backend\tachyonpulse\core\process_manager.py            136     18    87%
backend\tachyonpulse\core\runtime_validator.py           43      5    88%
backend\tachyonpulse\core\session_manager.py            153     22    86%
backend\tachyonpulse\errors.py                           20      0   100%
backend\tachyonpulse\models\__init__.py                   4      0   100%
backend\tachyonpulse\models\alert.py                     17      0   100%
backend\tachyonpulse\models\profile.py                   34      0   100%
backend\tachyonpulse\models\session.py                   58      0   100%
backend\tachyonpulse\monitoring\__init__.py               0      0   100%
backend\tachyonpulse\monitoring\dump_manager.py          55      5    91%
backend\tachyonpulse\monitoring\health_watchdog.py       74      0   100%
backend\tachyonpulse\monitoring\pid_http.py              80      9    89%
backend\tachyonpulse\monitoring\system_metrics.py        22      4    82%
backend\tachyonpulse\monitoring\traffic.py              158     31    80%
backend\tachyonpulse\monitoring\traffic_observer.py     101    101     0%
backend\tachyonpulse\record_asgi.py                      67      9    87%
backend\tachyonpulse\recorder.py                        127     11    91%
backend\tachyonpulse\reports\__init__.py                  0      0   100%
backend\tachyonpulse\reports\application.py             137     10    93%
backend\tachyonpulse\reports\html_exporter.py            30      1    97%
backend\tachyonpulse\reports\json_exporter.py             5      0   100%
backend\tachyonpulse\samplers\__init__.py                 0      0   100%
backend\tachyonpulse\samplers\base.py                    28      0   100%
backend\tachyonpulse\samplers\demo.py                    49      0   100%
backend\tachyonpulse\samplers\tachyon.py                 89      5    94%
backend\tachyonpulse\security\__init__.py                 0      0   100%
backend\tachyonpulse\security\authentication.py          12      0   100%
backend\tachyonpulse\storage\__init__.py                  0      0   100%
backend\tachyonpulse\storage\database.py                 44      0   100%
backend\tachyonpulse\storage\profile_store.py            61      0   100%
backend\tachyonpulse\storage\repositories.py            116      1    99%
backend\tachyonpulse\streaming\__init__.py                0      0   100%
backend\tachyonpulse\streaming\websocket_manager.py      70      2    97%
-------------------------------------------------------------------------
TOTAL                                                  2644    274    90%
```

### Frontend tests

```text
PASS src/pages/ApplicationReport.test.tsx > loads persisted reports and filters priorities, paths and requests 246ms
PASS src/pages/ApplicationReport.test.tsx > downloads the chosen report as HTML 34ms
PASS src/pages/Differential.test.tsx > <Differential> > needs two different profiles 187ms
PASS src/pages/Differential.test.tsx > <Differential> > takes the pair from the URL and shows the server error 60ms
PASS src/hooks/useProfiling.test.tsx > useProfiling > resumes a session that is still running after a reload 98ms
PASS src/hooks/useProfiling.test.tsx > useProfiling > merges the same alert across windows and records metrics 80ms
PASS src/pages/Overview.test.tsx > pairs the same process and opens the requested stored profile 160ms
PASS src/pages/Overview.test.tsx > offers a first capture with an empty history 8ms
PASS src/hooks/useProfiling.test.tsx > useProfiling > shows the reason when a session fails 81ms
PASS src/hooks/useProfiling.test.tsx > useProfiling > ignores a corrupt saved configuration 85ms
PASS src/hooks/useProfiling.test.tsx > useProfiling > treats only live states as running 1ms
PASS src/components/common.test.tsx > shared formatting > formats null bytes 2ms
PASS src/components/common.test.tsx > shared formatting > formats undefined bytes 0ms
PASS src/components/common.test.tsx > shared formatting > formats 2097152 bytes 0ms
PASS src/components/common.test.tsx > shared formatting > formats 3221225472 bytes 0ms
PASS src/components/common.test.tsx > shared formatting > does not invent a time 0ms
PASS src/components/common.test.tsx > shared formatting > names the measurement in units 0ms
PASS src/components/common.test.tsx > <HotspotTable> > has an empty state 32ms
PASS src/components/common.test.tsx > <HotspotTable> > lists functions with their share 33ms
PASS src/components/flame.test.tsx > flame layout > allocates width proportional to value and children never overflow 3ms
PASS src/components/flame.test.tsx > flame layout > rescales diff children whose widths exceed the parent 1ms
PASS src/components/flame.test.tsx > flame layout > skips sub-pixel frames and respects the rect cap 3ms
PASS src/components/flame.test.tsx > flame layout > zooms into a path and finds nodes 1ms
PASS src/components/flame.test.tsx > flame layout > matches names and locations case-insensitively 1ms
PASS src/components/flame.test.tsx > flame layout > buckets signed diff changes with a neutral band 0ms
PASS src/components/flame.test.tsx > <FlameGraph> > renders an accessible chart with one group per visible frame 105ms
PASS src/components/flame.test.tsx > <FlameGraph> > shows an explicit empty state instead of a blank chart 6ms
PASS src/components/flame.test.tsx > <FlameGraph> > highlights search matches and dims the rest 12ms
PASS src/components/flame.test.tsx > <FlameGraph> > colours diff nodes by signed change 11ms
PASS src/theme/theme.test.tsx > theme > toggles light/dark, persists the choice and sets data-theme 87ms
PASS src/theme/theme.test.tsx > theme > restores a saved preference on load 7ms
PASS src/theme/theme.test.tsx > theme > ignores corrupt stored values 9ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > stays idle without a path 39ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > authenticates in the first message, not in the URL 12ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > delivers messages but not heartbeats or malformed frames 9ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > goes stale after 40 s of silence 6ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > reconnects with growing backoff 7ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > does not retry after close code 4401 4ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > does not retry after close code 4403 3ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > does not retry after close code 4404 3ms
PASS src/hooks/useWebSocket.test.tsx > useWebSocket > closes on unmount and does not come back 6ms
PASS src/api/client.test.ts > api client > sends the token as a header and never in the URL 12ms
PASS src/api/client.test.ts > api client > omits the header once the token is cleared 1ms
PASS src/api/client.test.ts > api client > posts an empty object when there is no body 1ms
PASS src/api/client.test.ts > api client > returns undefined for 204 1ms
PASS src/api/client.test.ts > api client > maps a 409 response to a typed error 1ms
PASS src/api/client.test.ts > api client > maps a 422 response to a typed error 1ms
PASS src/api/client.test.ts > api client > maps a 500 response to a typed error 1ms
PASS src/api/client.test.ts > api client > reports an unreachable backend 1ms
PASS src/api/client.test.ts > api client > formats errors for display 0ms
PASS src/api/client.test.ts > api client > fails a download without creating a link 8ms
 Test Files  9 passed (9)
      Tests  51 passed (51)
```
