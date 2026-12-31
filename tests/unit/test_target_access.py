"""Which processes may be touched: ownership, identity and the local route catalog."""
import json
import os
import subprocess
import sys

import httpx
import psutil
import pytest

from tachyonpulse.config import Settings
from tachyonpulse.core import process_manager as pm
from tachyonpulse.errors import AppError, InvalidRequest
from tachyonpulse.monitoring import pid_http


def _info(**kw):
    base = dict(pid=1, create_time=1.0, name="python", exe=None, cmdline="", username="other")
    return pm.TargetInfo(**(base | kw))


def test_control_plane_refuses_to_profile_itself():
    with pytest.raises(AppError) as err:
        pm.authorize(_info(pid=os.getpid(), username=pm._current_user()), Settings())
    assert err.value.status == 422


@pytest.mark.parametrize("username", ["someone-else", None])
def test_other_or_unknown_owner_is_denied(username):
    with pytest.raises(AppError) as err:
        pm.authorize(_info(username=username), Settings())
    assert err.value.code == "ATTACH_DENIED"


def test_allow_other_users_is_opt_in():
    pm.authorize(_info(), Settings(allow_other_users=True))


@pytest.fixture
def child():
    proc = psutil.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield proc
    for p in [*proc.children(recursive=True), proc]:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    proc.wait(timeout=10)


async def test_identity_is_pid_plus_creation_time(child):
    info = await pm.resolve_target(child.pid, None, Settings(), None)
    assert info.identity == f"{child.pid}:{info.create_time:.3f}"
    assert pm.still_same_process(info)
    with pytest.raises(AppError) as err:
        await pm.resolve_target(child.pid, info.create_time - 5, Settings(), None)
    assert err.value.code == "TARGET_IDENTITY_CHANGED"


async def test_missing_pid():
    with pytest.raises(AppError) as err:
        await pm.resolve_target(4_000_000, None, Settings(), None)
    assert err.value.code == "TARGET_NOT_FOUND"
    assert pm.still_same_process(_info(pid=4_000_000)) is False


def test_unknown_interpreter_version():
    assert pm.python_version_of(None) is None
    assert pm.python_version_of("definitely-not-a-python") is None


@pytest.mark.parametrize("path", ["/", "/health", "/items/{id}", "/a-b/c_d.json"])
def test_local_paths_accepted(path):
    assert pid_http.local_path(path)


@pytest.mark.parametrize("path", ["health", "//elsewhere/", "/a/../b", "/./a", "/a?x=1", "/a#b", "/a b",
                                  "http://evil/", "/a@b", "/%2e%2e", "/" + "a" * 300])
def test_unsafe_paths_rejected(path):
    assert not pid_http.local_path(path)


async def _catalog(monkeypatch, body, *, ports=(8001,), schema="/openapi.json"):
    monkeypatch.setattr(pid_http, "listeners", lambda _: dict.fromkeys(ports, "127.0.0.1"))
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=content))
    async with httpx.AsyncClient(transport=transport) as client:
        return await pid_http.read_catalog(client, _info(), 8001, schema)


async def test_only_safe_get_routes_are_eligible(monkeypatch):
    spec = {"openapi": "3.1.0", "info": {"title": "T" * 200}, "paths": {
        "/ok": {"get": {}},
        "/optional": {"get": {"parameters": [{"name": "q", "required": False}]}},
        "/required": {"get": {"parameters": [{"name": "q", "required": True}]}},
        "/ref": {"get": {"parameters": [{"$ref": "#/x"}]}},
        "/secure": {"get": {"security": [{"key": []}]}},
        "/body": {"get": {"requestBody": {}}},
        "/item/{id}": {"get": {}},
        "/write": {"post": {}},
        "//evil": {"get": {}},
    }}
    result = await _catalog(monkeypatch, spec)
    assert sorted(r["path"] for r in result["routes"] if r["eligible"]) == ["/ok", "/optional"]
    assert "//evil" not in [r["path"] for r in result["routes"]]
    assert len(result["application"]) == 75


async def test_global_security_blocks_every_route(monkeypatch):
    result = await _catalog(monkeypatch, {"openapi": "3.0.0", "security": [{"k": []}], "paths": {"/ok": {"get": {}}}})
    assert not result["routes"][0]["eligible"]


@pytest.mark.parametrize("body", [b"not json", [], {"swagger": "2.0"}, {"openapi": "3.0.0"},
                                  b" " * 2_000_001])
async def test_bad_documents_are_rejected(monkeypatch, body):
    with pytest.raises(InvalidRequest):
        await _catalog(monkeypatch, body)


@pytest.mark.parametrize("kwargs", [{"ports": (9999,)}, {"schema": "//evil/openapi.json"},
                                    {"schema": "/{x}"}])
async def test_port_and_schema_path_are_checked(monkeypatch, kwargs):
    with pytest.raises(InvalidRequest):
        await _catalog(monkeypatch, {"openapi": "3.0.0", "paths": {}}, **kwargs)
