"""Measure explicitly selected routes on an authorized PID's local HTTP socket."""
import asyncio
import json
import re
from time import perf_counter

import httpx
import psutil

from ..core.process_manager import still_same_process
from ..errors import InvalidRequest
from ..reports.application import Observation, Recording
from ..storage.repositories import now_iso

METHODS = {"get", "post", "put", "delete", "patch", "head", "options", "trace"}
LOCAL_PATH = re.compile(r"/(?:[A-Za-z0-9_~.{}-]+/)*[A-Za-z0-9_~.{}-]*")


def local_path(path):
    return len(path) <= 300 and LOCAL_PATH.fullmatch(path) and not {".", ".."}.intersection(path.split("/"))


# Listener address -> loopback address to connect to. "::" may be IPv6-only (the Windows default), so it gets ::1.
_REACHABLE = {"127.0.0.1": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::1": "::1", "::": "::1",
              "::ffff:127.0.0.1": "127.0.0.1"}


def listeners(target) -> dict[int, str]:
    """Local HTTP listeners of the PID, IPv4 and IPv6: port -> loopback host to reach it on. IPv4 wins a tie."""
    found: dict[int, str] = {}
    try:
        if still_same_process(target):
            for c in psutil.Process(target.pid).net_connections(kind="tcp"):
                host = _REACHABLE.get(c.laddr.ip) if c.status == psutil.CONN_LISTEN else None
                if host and found.get(c.laddr.port) != "127.0.0.1":
                    found[c.laddr.port] = host
    except psutil.NoSuchProcess:
        pass
    except (psutil.AccessDenied, RuntimeError):
        raise InvalidRequest("The operating system denied access to the TCP listener table.") from None
    return dict(sorted(found.items()))


def sockets(target) -> list[int]:
    return list(listeners(target))


def base_url(host: str, port: int) -> str:
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


async def read_catalog(client, target, port, schema_path):
    if not local_path(schema_path) or "{" in schema_path or "}" in schema_path:
        raise InvalidRequest("Use a local path such as /openapi.json.")
    host = (await asyncio.to_thread(listeners, target)).get(port)
    if host is None:
        raise InvalidRequest("The selected PID has no matching local HTTP listener.")
    base = base_url(host, port)
    try:
        async with asyncio.timeout(4), client.stream("GET", base + schema_path) as response:
            response.raise_for_status()
            buf = bytearray()
            async for chunk in response.aiter_bytes():
                buf.extend(chunk)
                if len(buf) > 2_000_000:
                    raise InvalidRequest("OpenAPI document exceeds 2 MB.")
        spec = json.loads(buf)
    except (TimeoutError, httpx.HTTPError, ValueError, RecursionError):
        raise InvalidRequest(f"No readable OpenAPI document at {base}{schema_path}.") from None
    if not isinstance(spec, dict) or not str(spec.get("openapi", "")).startswith("3."):
        raise InvalidRequest("This listener did not return an OpenAPI 3 document.")
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        raise InvalidRequest("The OpenAPI document has no route inventory.")
    routes = []
    for path, item in sorted(paths.items()):
        if not local_path(path) or not isinstance(item, dict):
            continue
        for method in sorted(METHODS & item.keys()):
            op = item[method]
            if not isinstance(op, dict):
                continue
            params = [item.get("parameters", []), op.get("parameters", [])]
            required = any(not isinstance(group, list) or any(
                not isinstance(p, dict) or "$ref" in p or p.get("required")
                for p in group) for group in params)
            eligible = (method == "get" and "{" not in path and "}" not in path
                        and not required and not op.get("security", spec.get("security"))
                        and "requestBody" not in op and "$ref" not in item)
            routes.append({"path": path, "method": method.upper(), "eligible": eligible})
    info = spec.get("info")
    title = info.get("title") if isinstance(info, dict) else None
    return {"application": str(title or "Python service")[:75], "port": port, "host": host, "routes": routes[:2000],
            "omitted": max(0, len(routes) - 2000)}


def client():
    return httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False)


async def capture(target, port, schema_path, paths):
    async with client() as http:
        catalog = await read_catalog(http, target, port, schema_path)
        allowed = {r["path"] for r in catalog["routes"] if r["eligible"]}
        if not set(paths) <= allowed:
            raise InvalidRequest("Select documented GET routes that require no credentials or parameters.")
        requests = []
        # Sequential requests keep probe load low. Read status and headers only.
        for path in dict.fromkeys(paths):
            if (await asyncio.to_thread(listeners, target)).get(port) != catalog["host"]:
                raise InvalidRequest("The process or HTTP listener changed during the capture.")
            started = perf_counter()
            try:
                async with asyncio.timeout(3), http.stream("GET", base_url(catalog["host"], port) + path) as response:
                    status = response.status_code
            except (TimeoutError, httpx.RequestError):
                status = 0
            requests.append(Observation(method="GET", route=path, status=status,
                                        ms=round((perf_counter() - started) * 1000, 2),
                                        samples=0, stack=[], captured_at=now_iso()))
        return Recording(application=f"{catalog['application']} · PID {target.pid}",
                         inventory=[f"{r['method']} {r['path']}" for r in catalog["routes"]], requests=requests)
