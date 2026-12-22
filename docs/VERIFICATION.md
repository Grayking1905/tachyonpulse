# Local prototype verification

This Windows run used Python 3.14 for FastAPI and CPython 3.15.0a6 for both the separate Starlette service and the external sampler. The [Python sampling documentation](https://docs.python.org/3.15/library/profiling.sampling.html) describes the separate async and thread options. The [Grafana Pyroscope example](https://grafana.com/docs/pyroscope/latest/get-started/ride-share-tutorial/) informed the baseline/current investigation flow.

## Real incident exercise

Run `.\.venv-backend\Scripts\python.exe scripts/example.py` from the repository root with both servers running. The script starts only its own target on loopback port 8766, checks the PID, exercises REST and WebSocket traffic through port 5173 and removes its watchdog and target on exit. It writes [results](../data/example/results.json), a [standalone report](../data/example/blocking.html) and [full analysis](../data/example/blocking.json). These ignored runtime files regenerate on each run. IDs and measurements vary.

| Capture | Last window samples | Requests | Requests/s | p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Worker threads | 9,080 | 241 | 78.3 | 138.41 |
| Suspended tasks | 11,209 | 244 | 76.8 | 116.03 |
| Async sleep + JSON | 1,514 | 159 | 23.7 | 448.34 |
| Blocking sleep + JSON | 1,930 | 111 | 17.0 | 431.84 |

Four concurrent clients cycled through the equivalent sleep routes, JSON parsing and fast requests in the last two scenarios. Both include synchronous JSON work. The blocking variant had lower throughput. Its measured p99 was also slightly lower, so this short run does not demonstrate a p99 regression. Load metrics cover the full exercise for each session. Counts refer to the displayed window and can include multiple tasks or threads per sampling tick.

The blocking variant showed 671 samples in `block` at app.py line 32, up from 0 to 34.77% self share. Another 1,106 samples landed in `JSONDecoder.raw_decode`. These are statistical indications of blocking. Individual uninterrupted durations cannot be inferred. Both manual and watchdog captures completed and the target answered the final health check with the original PID. Two-second sampling windows refreshed after 3.19 and 3.36 seconds including startup and processing.

## Checks

- 49 backend tests passed, including real attach, history, application reports and load-result validation. FastAPI issued a TestClient dependency deprecation warning.
- 17 frontend tests passed and the production bundle built. The installed Node 24.13.1 is below the declared jsdom engine range. Use Node 24.15+ for a fresh setup.
- The [API performance exercise](API_PERFORMANCE.md) ran from the production preview. All nine endpoint snapshots and 49 requests persisted. Checked light and dark themes, request details, a reload and both downloads.
- In-browser verification covered the real dashboard, profile selection, the differential graph and a synthetic session from start to live samples to stop.
- See [database validation](../database/README.md) for independent MySQL and PostgreSQL checks.

## Paired overhead experiment

Run `.\.venv-backend\Scripts\python.exe benchmarks/paired.py --seconds 5` to reproduce the configuration in [the raw trial file](../benchmarks/results/async-1000.json). Use `--rate`, `--mode`, `--pairs` and `--seconds` to vary it. Run on an otherwise quiet machine. A repeated configuration replaces its result file.

Ten alternating pairs, four clients, 1 kHz async sampling, two-second capture windows and a mixed workload produced a median throughput degradation of −3.21% with a bootstrap 95% interval of −10.64% to +6.94%. Variability exceeds the project's 2% threshold. A speedup and a sub-2% guarantee are both unsupported. This short test includes sampling, analysis and local storage through FastAPI TestClient. It excludes browser rendering and network streaming to a dashboard. Concurrent setup activity on this machine could affect individual measurements. Longer trials across modes and rates remain necessary for a production claim.
