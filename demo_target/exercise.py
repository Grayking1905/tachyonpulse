"""Run only the bundled target on an OS-assigned loopback port."""
import asyncio
import http.client
import json
import socket

import uvicorn

from backend.tachyonpulse.recorder import RouteRecorder
from .app import app


async def exercise():
    recorder = RouteRecorder(app, "Demo service")
    config = uvicorn.Config(recorder, log_level="warning", access_log=False, loop="asyncio")
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Demo startup failed")
                await asyncio.sleep(.02)
            port = sock.getsockname()[1]

            def request(route):
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
                try:
                    client.request("GET", route)
                    response = client.getresponse()
                    response.read()
                    if response.status != 200:
                        raise RuntimeError(route)
                finally:
                    client.close()

            for path in ["/health", "/fast", "/fix", "/threaded", "/block", "/cpu", "/json", "/leak", "/hang"]:
                for _ in range(1 if path == "/hang" else 6):
                    await asyncio.to_thread(request, path)
        finally:
            server.should_exit = True
            await task
    return recorder.snapshot()


if __name__ == "__main__":
    print(json.dumps(asyncio.run(exercise())))
