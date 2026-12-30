"""Chaotic FastAPI + asyncio target with deliberate memory leaks, CPU spikes and event-loop blockers.

Run it on the CPython 3.15 environment (the sampler must match the target's Python version):

    .venv\\Scripts\\python.exe -m uvicorn demo_target.app:app --host 127.0.0.1 --port 8001 --loop asyncio

Problems you can trigger per request:
  /block     time.sleep inside `async def`            event-loop blocker
  /json      synchronous json.loads of a big payload  event-loop blocker (CPU)
  /cpu       pure-Python loop on the event loop        CPU spike
  /leak      keeps 1 MB per call, never freed          memory leak
  /hang      five-second time.sleep                    hung service
Negative controls: /fast and /fix (async sleep), /threaded (blocking work moved to a thread).

Background chaos (off by default, so tests and benchmarks stay repeatable): set DEMO_CHAOS=1 or
POST /chaos/start. Then a loop task fires random blockers, CPU spikes and leak bursts every
0.5-2 s, and two worker threads burn CPU in bursts. DEMO_CHAOS_SEED makes the sequence repeatable.

Every request also leaks a 10 kB record into an unbounded request log (a second, slower leak).
All leaks stop growing at DEMO_LEAK_LIMIT_MB (default 256; 0 = no limit) so the demo cannot take the
whole machine down. POST /leak/reset frees them. Run only on loopback, in development.
"""
import asyncio
import json
import os
import random
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

PAYLOAD = json.dumps(list(range(250_000)))
LEAK_LIMIT = int(os.environ.get("DEMO_LEAK_LIMIT_MB", "256")) * 1024 * 1024
memory_cache: list[bytearray] = []      # leak 1: grows on /leak and on chaos leak bursts
request_log: list[dict] = []            # leak 2: every request leaves a 10 kB record behind
_chaos: dict = {"task": None, "threads": [], "stop": threading.Event(), "events": 0}


def leaked_bytes() -> int:
    return sum(len(b) for b in memory_cache) + sum(len(r["context"]) for r in request_log)


def _leak(nbytes: int) -> bool:
    if LEAK_LIMIT and leaked_bytes() + nbytes > LEAK_LIMIT:
        return False
    memory_cache.append(bytearray(nbytes))
    return True


# ---------------------------------------------------------------- chaos
def chaos_blocker(rng: random.Random) -> None:
    time.sleep(rng.uniform(0.02, 0.2))  # blocks the event loop


def chaos_cpu_spike(rng: random.Random) -> int:
    return sum(i * i for i in range(rng.randint(200_000, 1_500_000)))  # CPU on the event loop


async def chaos_loop(rng: random.Random) -> None:
    while True:
        await asyncio.sleep(rng.uniform(0.5, 2.0))
        _chaos["events"] += 1
        choice = rng.choice(("block", "cpu", "leak"))
        if choice == "block":
            chaos_blocker(rng)
        elif choice == "cpu":
            chaos_cpu_spike(rng)
        else:
            _leak(1_000_000)


def background_worker(rng: random.Random, stop: threading.Event) -> None:
    while not stop.is_set():
        end = time.perf_counter() + rng.uniform(0.05, 0.3)
        while time.perf_counter() < end:  # CPU burst in a worker thread
            sum(range(1000))
        stop.wait(rng.uniform(0.2, 1.0))


def start_chaos() -> bool:
    if _chaos["task"] and not _chaos["task"].done():
        return False
    seed = os.environ.get("DEMO_CHAOS_SEED")
    rng = random.Random(int(seed) if seed else None)
    _chaos["stop"] = threading.Event()
    _chaos["task"] = asyncio.get_running_loop().create_task(chaos_loop(rng), name="chaos")
    _chaos["threads"] = [threading.Thread(target=background_worker, args=(random.Random(rng.random()), _chaos["stop"]),
                                          name=f"chaos-worker-{i}", daemon=True) for i in range(2)]
    for thread in _chaos["threads"]:
        thread.start()
    return True


def stop_chaos() -> bool:
    task = _chaos["task"]
    if not task or task.done():
        return False
    task.cancel()
    _chaos["stop"].set()
    return True


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.environ.get("DEMO_CHAOS") == "1":
        start_chaos()
    yield
    stop_chaos()


app = FastAPI(title="TachyonPulse demo target", lifespan=lifespan)


class KeepRequestContext:
    """Deliberate leak: a per-request "audit" record that nothing ever removes.

    Plain ASGI middleware on purpose. Starlette's BaseHTTPMiddleware (`@app.middleware("http")`) runs the
    endpoint in another task, which would hide the endpoint from TachyonPulse's per-request recorder.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (not LEAK_LIMIT or leaked_bytes() + 10_240 <= LEAK_LIMIT):
            request_log.append({"path": scope["path"], "context": "x" * 10_240})
        await self.app(scope, receive, send)


app.add_middleware(KeepRequestContext)


# ---------------------------------------------------------------- routes
@app.get("/health")
async def health():
    return {"status": "healthy", "pid": os.getpid()}


@app.get("/fast")
async def fast():
    await asyncio.sleep(0.005)
    return {"status": "ok"}


@app.get("/block")
async def block():
    time.sleep(0.05)  # deliberate event-loop blocker
    return {"status": "blocked"}


@app.get("/cpu")
async def cpu():
    return {"result": sum(i * i for i in range(1_000_000))}


def parse_payload():
    return json.loads(PAYLOAD)


async def process_request():
    return parse_payload()


@app.get("/json")
async def json_endpoint():
    return {"items": len(await process_request())}


@app.get("/threaded")
async def threaded():
    await asyncio.to_thread(time.sleep, 0.05)  # negative control: runs off-loop
    return {"status": "thread completed"}


@app.get("/leak")
async def leak():
    grew = _leak(1_000_000)
    return {"allocated_blocks": len(memory_cache), "leaked_mb": round(leaked_bytes() / 1048576, 1),
            "at_limit": not grew}


@app.get("/hang")
async def hang():
    time.sleep(5)
    return {"status": "recovered"}


@app.get("/fix")
async def fix():
    await asyncio.sleep(0.05)  # negative control: non-blocking equivalent
    return {"status": "non-blocking"}


# ---------------------------------------------------------------- controls (not part of the API surface)
@app.get("/leak/status", include_in_schema=False)
async def leak_status():
    return {"cache_blocks": len(memory_cache), "request_log_records": len(request_log),
            "leaked_bytes": leaked_bytes(), "limit_bytes": LEAK_LIMIT or None}


@app.post("/leak/reset", include_in_schema=False)
async def leak_reset():
    memory_cache.clear()
    request_log.clear()
    return {"leaked_bytes": 0}


@app.post("/chaos/start", include_in_schema=False)
async def chaos_start():
    return {"started": start_chaos()}


@app.post("/chaos/stop", include_in_schema=False)
async def chaos_stop():
    return {"stopped": stop_chaos()}


@app.get("/chaos", include_in_schema=False)
async def chaos_status():
    task = _chaos["task"]
    return {"running": bool(task and not task.done()), "events": _chaos["events"]}
