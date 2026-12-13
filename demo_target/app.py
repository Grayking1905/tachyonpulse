"""Controlled ASGI target with deliberate, reproducible performance problems.

Built on Starlette (the framework underneath FastAPI) because pydantic-core
does not yet load on the CPython 3.15 alpha that Tachyon requires. The routes
and behaviour match the project guide's FastAPI simulator.

Run only in a development environment. Never expose these routes publicly.
"""
import asyncio
import json
import os
import time

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

PAYLOAD = json.dumps(list(range(250_000)))
memory_cache: list[bytearray] = []


async def health(request):
    return JSONResponse({"status": "healthy", "pid": os.getpid()})


async def fast(request):
    await asyncio.sleep(0.005)
    return JSONResponse({"status": "ok"})


async def block(request):
    time.sleep(0.05)  # deliberate event-loop blocker
    return JSONResponse({"status": "blocked"})


async def cpu(request):
    result = sum(i * i for i in range(1_000_000))
    return JSONResponse({"result": result})


def parse_payload():
    return json.loads(PAYLOAD)


async def process_request():
    return parse_payload()


async def json_endpoint(request):
    result = await process_request()
    return JSONResponse({"items": len(result)})


async def threaded(request):
    await asyncio.to_thread(time.sleep, 0.05)  # negative control: runs off-loop
    return JSONResponse({"status": "thread completed"})


async def leak(request):
    if len(memory_cache) < 100:
        memory_cache.append(bytearray(1_000_000))
    return JSONResponse({"allocated_blocks": len(memory_cache)})


async def hang(request):
    time.sleep(5)
    return JSONResponse({"status": "recovered"})


async def fix(request):
    await asyncio.sleep(0.05)  # negative control: non-blocking equivalent
    return JSONResponse({"status": "non-blocking"})


app = Starlette(
    routes=[
        Route("/health", health),
        Route("/fast", fast),
        Route("/block", block),
        Route("/cpu", cpu),
        Route("/json", json_endpoint),
        Route("/threaded", threaded),
        Route("/leak", leak),
        Route("/hang", hang),
        Route("/fix", fix),
    ]
)
