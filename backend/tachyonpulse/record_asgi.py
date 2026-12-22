"""Launch a single ASGI worker with request attribution, using the app's Python environment."""
import argparse
import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler

import uvicorn
from uvicorn.importer import import_from_string

from .recorder import RouteRecorder

log = logging.getLogger("tachyonpulse.record")


def publish(recording, port):
    request = Request(f"http://127.0.0.1:{port}/api/reports",
                      data=json.dumps({"source": "import", "recording": recording}).encode(),
                      headers={"Content-Type": "application/json"})
    token = os.getenv("TACHYONPULSE_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with build_opener(ProxyHandler({})).open(request, timeout=8) as response:
        return json.load(response)["id"]


async def run(args):
    app = import_from_string(args.app)
    if args.factory:
        app = app()
    # Uvicorn normally detects ASGI3 from an async __call__.
    recorder = RouteRecorder(app, args.name or args.app)
    args.output.mkdir(parents=True, exist_ok=True)
    server = uvicorn.Server(uvicorn.Config(recorder, host=args.host, port=args.port, interface="asgi3"))
    cursor = 0

    async def flush():
        nonlocal cursor
        end, recording = recorder.snapshot_since(cursor)
        if not recording["requests"]:
            return
        with tempfile.NamedTemporaryFile(dir=args.output, prefix="routes-", suffix=".tmp",
                                         mode="w", encoding="utf-8", delete=False) as handle:
            json.dump(recording, handle)
            temporary = Path(handle.name)
        path = temporary.with_suffix(".json")
        temporary.replace(path)
        cursor = end
        print(f"Saved {len(recording['requests'])} requests to {path}", flush=True)
        if args.publish_port:
            try:
                report_id = await asyncio.to_thread(publish, recording, args.publish_port)
                print(f"Dashboard report {report_id}", flush=True)
            except (OSError, ValueError, KeyError):
                log.warning("Dashboard upload failed. Import the saved JSON to view this window.")

    task = asyncio.create_task(server.serve())
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=args.interval)
            await flush()
        await task
    finally:
        recorder.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", help="ASGI import target such as main:app")
    parser.add_argument("--factory", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--name")
    parser.add_argument("--output", type=Path, default=Path("tachyon-recordings"))
    parser.add_argument("--interval", type=float, default=10)
    parser.add_argument("--publish-port", type=int, help="Optional local TachyonPulse API port")
    args = parser.parse_args()
    if not 1 <= args.interval <= 3600:
        parser.error("--interval must be between 1 and 3600 seconds")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
