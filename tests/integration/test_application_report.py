import json
import time
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tachyonpulse.api import create_app
from tachyonpulse.config import Settings
from tachyonpulse.recorder import RouteRecorder
from tachyonpulse.reports.application import isolation_scores
from ..conftest import tachyon_python


def observation(path="/books/{id}", ms=5, status=200):
    return dict(method="GET", route=path, status=status, ms=ms, captured_at="2026-01-01T10:00:00Z",
                stack=[], samples=0)


def test_template_privacy_and_uncovered_coverage(client):
    app = FastAPI(docs_url=None, openapi_url=None, redoc_url=None)

    @app.get("/items/{item}")
    async def item(item: str):
        return {"item": item}

    @app.post("/unused")
    async def unused():
        return {}

    recorder = RouteRecorder(app, "demo")
    with TestClient(recorder) as service:
        service.get("/items/private?token=secret")
        service.get("/items/another")
        service.get("/missing/private")
    data = recorder.snapshot()
    assert all(x not in json.dumps(data) for x in ("private", "secret", "another"))
    body = {"source":"import", "recording":data}
    result = client.post("/api/reports", json=body).json()
    assert result["requests"] == 3
    assert result["uncovered"] == ["POST /unused"]
    assert any(e["endpoint"]=="GET /items/{item}" and e["count"]==2 for e in result["endpoints"])
    assert any(e["client_errors"]==1 for e in result["endpoints"])


async def test_concurrent_async_wait_not_charged_for_other_request():
    app = FastAPI()

    @app.get("/slow")
    async def slow():
        time.sleep(.15)
        return {}

    @app.get("/waiting")
    async def waiting():
        await asyncio.sleep(.2)
        return {}

    import httpx
    recorder = RouteRecorder(app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=recorder),base_url="http://local") as c:
        await asyncio.gather(c.get("/waiting"), c.get("/slow"))
    recorder.close()
    rows = {r["route"]:r for r in recorder.snapshot()["requests"]}
    assert rows["/slow"]["samples"] > 0
    assert "slow" in rows["/slow"]["stack"][-1]
    assert not any("slow" in f for f in rows["/waiting"]["stack"])


def test_application_persistence_html_and_thresholds(tmp_path):
    cfg = Settings(data_dir=tmp_path)
    body = {"source":"import","recording":{"application":"<script>unsafe()</script>", "requests":[
        observation("/error", 1, 500), observation("/slow", 300), observation("/slow", 20)]}}
    with TestClient(create_app(cfg)) as c:
        r = c.post("/api/reports", json=body)
        assert r.status_code == 201
        report = r.json()
        rid = report["id"]
        assert report["errors"] == 1 and report["p95"] == 300
        assert report["model"] is None
        assert [e["level"] for e in report["endpoints"]] == ["Critical","Review"]
        assert report["endpoints"][1]["p50"] == 20
    with TestClient(create_app(cfg)) as c:
        assert c.get("/api/reports").json()["reports"] == []
        saved = c.get("/api/reports?kind=applications").json()["reports"][0]
        assert saved["id"] == rid and saved["endpoints"] == 2
        assert c.get(f"/api/reports/{rid}").json() == report
        html = c.get(f"/api/reports/{rid}?export=html")
        assert "&lt;script&gt;" in html.text and "<script>" not in html.text
        assert "GET /error" in html.text and "attachment" in html.headers["Content-Disposition"]


def test_input_validation_and_auth(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path,token="test"))) as c:
        assert c.post("/api/reports",json={"source":"example"}).status_code == 401
        assert c.get("/api/reports?kind=applications").status_code == 401
        c.headers["Authorization"]="Bearer test"
        for requests in ([],[observation("/private?x=y")],[observation(ms=-1)]):
            body = {"source":"import","recording":{"application":"test","requests":requests}}
            assert c.post("/api/reports",json=body).status_code == 422


def test_local_isolation_forest():
    data = [(10,1,0)] * 8 + [(5000,5000,1)]
    scores = isolation_scores(data)
    assert scores == isolation_scores(data)
    assert scores[-1] > max(scores[:-1])
    assert isolation_scores(data[:4]) == [None]*4


@pytest.mark.skipif(not tachyon_python(), reason="Requires demo environment")
def test_live_example(client):
    r = client.post("/api/reports",json={"source":"example"})
    assert r.status_code == 201, r.text
    result = r.json()
    rows = {e["endpoint"]:e for e in result["endpoints"]}
    assert result["requests"] == 49 and not result["uncovered"] and len(rows) == 9
    assert rows["GET /hang"]["level"]=="Critical"
    assert "hang" in rows["GET /hang"]["leaf"]
    assert rows["GET /block"]["sampled_ms"] >= 20
    assert rows["GET /fix"]["level"]=="Normal"
    assert rows["GET /threaded"]["level"]=="Normal"
    assert client.get("/api/reports/"+result["id"]).json()==result
