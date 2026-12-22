# Recording FastAPI and Starlette endpoints

## Attach to an already-running worker

Open **Monitor by PID**, select the Uvicorn worker, and choose **Record live traffic**. Keep sending requests through your normal clients. The view updates as each three-second window is saved. Select **Open report** to inspect request-level timing, status, sampled call paths, and frequently sampled functions. Stop the recording when you are done. The observer also detaches automatically when the duration expires. Previously saved windows stay in **API performance → Recording**.

This mode uses CPython's supported debugger attachment to install a temporary Uvicorn observer in memory. The app's files and command line stay unchanged. It requires a local IPv4 listener, a same-user worker, and a matching CPython 3.14 or newer interpreter with remote debugging enabled. Select each worker separately for a multi-worker service. FastAPI and Starlette route templates are supported. OpenAPI is only needed for the separate inventory and synthetic checks.

Only requests that begin after attachment are captured. Timing covers ASGI completion, including work awaited by the app after sending response headers. The recorder samples the Python code actively running inside a request. It can miss brief functions, suspended coroutines, and work in another thread. Unknown route templates are grouped under `/<unresolved>`. No request header, body, query value, or raw path parameter is included. Long requests still in flight after the final drain are excluded.

## Live request attribution without source edits

From your application's directory and Python environment, start one worker with the recorder launcher. Install the local TachyonPulse package into that environment first. Use the same ASGI import target and port as your normal Uvicorn command.

```powershell
python -m tachyonpulse.record_asgi main:app --port 8001 --publish-port 8000
```

Add `--factory` if the import target creates the ASGI app. The launcher needs to start the worker to wrap it in memory. It cannot add per-request attribution to a worker that is already running. Use the ordinary client URL to send traffic. Every ten seconds with completed requests, the recorder writes a fresh JSON file in `tachyon-recordings` and publishes it to **API performance → Recording**. Refresh the page to load new reports. If the dashboard is unavailable, import the saved JSON later. On normal shutdown the launcher also saves the final pending window.

The sampled function inside a request is evidence for investigation. Async waits, native code holding the GIL, and separate worker threads can leave incomplete stack evidence. The launcher is intended for a controlled single-worker run.

## Monitor a running process

Open **Monitor by PID** and select the Python server process. TachyonPulse checks that the process owns an IPv4 loopback-accessible TCP listener and reads the OpenAPI document on that port. Enter the port and schema path if your server uses a custom setup. The catalog includes published operations for every HTTP method.

Select GET endpoints that are safe to call repeatedly and choose **Start monitoring**. Up to 12 checks run while the page stays open. Each check saves a report with status and time to response headers. Select a saved timestamp to inspect the report. After leaving the monitor, saved checks are available in **API performance → Recording**.

Choose **Profile PID** to collect process-wide stacks, CPU and memory with a compatible Tachyon sampler. PID probes work independently of that sampler. Probe times describe the test requests. Existing request traffic, authenticated or parameterized operations and routes missing from OpenAPI require another source of HTTP telemetry. The recorder described below can collect requests actually handled by your app.

Open **API performance → Generate report**. The local example runs the bundled service on a temporary loopback port. It issues 49 sequential HTTP requests across nine routes, including one deliberate five-second hang. This workload checks attribution and rendering. It is too small for production capacity estimates.

## Your Python service

The external PID profiler continues to work without application changes. For HTTP attribution, use the optional ASGI recorder in a controlled run. Copy [recorder.py](../backend/tachyonpulse/recorder.py) next to your app, or use the installed `tachyonpulse.recorder` module. The file uses only the standard library. Wrap the application **after** registering routes.

```python
from recorder import RouteRecorder

app = RouteRecorder(app, name="Orders", output="orders.json")
```

1. Start one ASGI worker with lifespan enabled. Use a new output path for each recording.
2. Exercise the endpoints with representative traffic. Stop gracefully so the lifespan shutdown writes the file. Alternatively, call `app.snapshot()` from your own code and save the returned dictionary as JSON. Each worker needs its own recording.
3. Select **Import recording**, choose the JSON file and press **Analyze recording**. The application stores the report and endpoint summaries locally. HTML exports work offline. JSON exports include every retained request observation.

Only observed endpoints receive snapshots. The recorder lists unobserved declared top-level methods when available, excluding automatic HEAD and OPTIONS. Missing or ambiguous route templates are grouped under `/<unresolved>`. Use stable route templates to avoid mixing mounted applications. Route parameters, query strings, headers, bodies, local variables and raw URLs are excluded. Review any code names and template literals before sharing reports. The recorder retains the last 5,000 completed requests per worker. The browser import limit is 10 MB.

## Reading the report

Each snapshot groups an HTTP method and route template. Durations cover entry to ASGI return, including any awaited background work. Percentiles use nearest ranks. A separate sampler checks the active Python stack under the exact request wrapper. It targets a 5 ms interval and caps each observed interval at 50 ms. The report includes the most frequent path for each request, limited to eight frames. Active time is an estimate. It can miss short calls, worker-thread code, suspended tasks and native work that holds the GIL.

Critical means any 5xx response or p95 at least 1 second. Review means p95 at least 250 ms or at least 20 ms of estimated sampled activity in the most sampled request. These thresholds guide investigation. They do not diagnose memory leaks or prove causation.

With at least five observed endpoints, a local 100-tree Isolation Forest compares p95 latency, estimated active time and server error fraction. A high outlier score indicates unusual behavior within the current report. Thresholds set priority independently so one slow outlier cannot mask a second blocking endpoint. Guidance is rule-based. No remote AI provider is called and no model key is stored.

## Verified example

The live browser run produced [HTML](../data/example/application.html) and [JSON](../data/example/application.json). It recorded all nine routes and no HTTP 5xx responses. GET /hang took 5,001.5 ms in its single observation. GET /cpu, GET /block and GET /json also crossed review thresholds. The JSON route sampled `raw_decode` in decoder.py. The async sleep and worker-thread controls stayed below the review thresholds.
