# Feature status against the project brief

Checked on 2026-12-30 against CPython 3.15.3 on Windows 11. Each row names the code and the test that proves it.

| # | Brief | Status | Where | Proof |
|---|---|---|---|---|
| 1 | **PID Attachment Engine.** A Python 3.15 CLI wrapper around the Tachyon API that attaches to running PIDs and captures raw stack traces | Done | `backend/tachyonpulse/samplers/tachyon_agent.py` (runs on 3.15, uses `_remote_debugging.RemoteUnwinder`, `SampleProfiler` and `CollapsedStackCollector` from `profiling.sampling`); CLI `tachyonpulse attach` and `tachyonpulse dump PID [--json]`, installed in the 3.15 `.venv` | `tests/integration/test_real_tachyon.py`, `tests/unit/test_sampler_capture.py`, `tests/unit/test_dump_and_recorder.py` |
| 1 | **Target Workload Simulator.** Chaotic FastAPI + asyncio app with memory leaks, CPU spikes and event-loop blockers | Done | `demo_target/app.py`: FastAPI on 3.15.3; `/block`, `/json` blockers, `/cpu` spike, `/leak` and a per-request log leak, `/hang`; background chaos (`DEMO_CHAOS=1` or `POST /chaos/start`): random blockers, CPU spikes, leak bursts and two CPU-burning worker threads | real-attach tests, `test_live_example` |
| 2 | **Async-Aware Walking.** `--async-aware` reconstruction of coroutine await chains alongside OS thread dumps | Done | Async modes use Tachyon's async reconstruction. New `combined` mode reads running tasks **and** every thread in the same tick; Thread Inspector shows both. Dumps include every task's await chain next to every thread | `test_combined_mode_streams_threads_and_await_chains_every_window`, `tests/unit/test_combined_mode.py` |
| 2 | **Flamegraph UI.** React dashboard with `d3-flame-graph` rendering static folded profiles | Done | **Folded Profile** page (`frontend/src/pages/FoldedProfile.tsx`, `components/StaticFlameGraph.tsx`) uses `d3-flame-graph` 5.0.0 for stored profiles and `.collapsed` / `.folded` files | `StaticFlameGraph.test.tsx` (real package), `FoldedProfile.test.tsx`, `tests/unit/test_folded_export.py` |
| 3 | **Differential Analysis.** Diff two snapshots (Commit A vs Commit B) and highlight functions that regressed in CPU time | Done | `analysis/differential.py` adds `regressions`: self time in ms per second of capture, from samples × measured interval; in `cpu` mode this is CPU time. Profiles can be named ("Commit A") on save or imported from folded files (`POST /api/profiles/import`) | `tests/unit/test_diff_time.py`, `tests/integration/test_profile_import.py` |
| 3 | **Live Streaming.** Stream sampled stack frames over WebSockets and update the flame graph every 2 seconds | Done | Sessions attach once; the engine streams a window every `duration_seconds` (2 s default). Each `snapshot` message carries the window's sampled stacks (`data.stacks`) and the flame graph built from them | gaps of 1.5–3.0 s asserted in the combined-mode test; measured about 2.0 s |
| 4 | **Hung-Process Snapshots.** Automatic one-shot dumps when a health check times out, saving full thread and coroutine tracebacks | Done | `monitoring/health_watchdog.py` dumps on the first timed-out check; `monitoring/dump_manager.py` saves Python-style tracebacks of every thread and every task's await chain | `test_watchdog_dumps_when_the_health_check_times_out`, `tests/unit/test_watchdog_timeout.py` |
| 4 | **Refine & Polish.** Search filtering, "Event Loop Blocker" alerts, exportable HTML reports | Done | Search on Live Profiler, Differential, Folded Profile, Event Loop Blockers, Async and Thread Inspectors; **Event Loop Blockers** page; HTML and JSON export | frontend tests, `test_profile_save_analysis_diff_and_reports` |

## Remaining differences, and why

| Brief says | What the project does | Why |
|---|---|---|
| "every 2 seconds" | 2 s by default; the window length is a setting (1–60 s) | Longer windows give more samples per view on quiet services. |
| "full thread/coroutine tracebacks" in one snapshot | Threads are read, then tasks, a few milliseconds apart, without pausing the target | Pausing (`--blocking`) would stop a production service. The two reads are back to back in one process. |
| Dump "whenever" a check times out | One dump per incident, then a cooldown (default 60 s) | A hung service fails every check; without a cooldown it would produce a dump every interval. |
| "deliberate memory leaks" | The leaks stop at `DEMO_LEAK_LIMIT_MB` (default 256 MB; `0` = no limit) | The test laptop has 8 GB and often under 2 GB free. |
| d3-flame-graph for the flame graph | d3-flame-graph for static folded profiles; the custom D3 renderer for live, async, thread and diff views | Those views need signed diff colours, zoom that stays on a frame across 2 s refreshes, and theme colours. |
| "CPU time" | CPU time in `cpu` mode; in other modes the same table shows observed wall time and says so | Wall-clock samples include waiting, so they cannot be called CPU time. |

## Environment change

The project first ran on the CPython 3.15.0a6 alpha, which had no `dump` command and could not load FastAPI. `.venv` now uses
CPython 3.15.3. The old environment is kept as `.venv-315a6` (git-ignored). Run `.\scripts\setup.ps1` with a current uv to rebuild.
