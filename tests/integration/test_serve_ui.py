"""The API serves the built dashboard, and accepts its own loopback origin without listing it."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tachyonpulse.api import create_app, origin_allowed
from tachyonpulse.config import Settings


@pytest.fixture
def ui_client(tmp_path):
    ui = tmp_path / "dist"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html><div id=root></div>")
    (ui / "assets" / "app-1a2b.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("not for you")
    settings = Settings(data_dir=tmp_path / "data", ui_dir=ui)
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as c:
        yield c


def test_index_and_client_side_routes(ui_client):
    for path in ("/", "/folded", "/sessions/abc/live"):
        r = ui_client.get(path)
        assert r.status_code == 200 and "id=root" in r.text, path
        assert r.headers["cache-control"] == "no-cache"
        assert r.headers["x-content-type-options"] == "nosniff"


def test_assets_are_cached_and_missing_files_404(ui_client):
    r = ui_client.get("/assets/app-1a2b.js")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert ui_client.get("/assets/gone-9z.js").status_code == 404


def test_api_routes_win_and_unknown_api_paths_stay_json(ui_client):
    assert ui_client.get("/api/health").json()["status"] == "ok"
    r = ui_client.get("/api/no-such-route")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"])
def test_no_files_outside_the_build(ui_client, path):
    r = ui_client.get(path)
    assert "not for you" not in r.text


def test_no_ui_without_a_build(client):
    assert client.get("/").status_code == 404


def test_websocket_accepts_same_loopback_origin_only(ui_client):
    url = "ws://127.0.0.1:8000/ws/events"  # the test client defaults WebSockets to ws://testserver
    with ui_client.websocket_connect(url, headers={"origin": "http://127.0.0.1:8000"}) as ws:
        ws.send_text("hi")  # accepted
    with pytest.raises(WebSocketDisconnect) as exc:
        with ui_client.websocket_connect(url, headers={"origin": "http://evil.example"}) as ws:
            ws.receive_text()
    assert exc.value.code == 4403


@pytest.mark.parametrize("origin,host,ok", [
    (None, "127.0.0.1:8000", True),
    ("http://127.0.0.1:5173", "127.0.0.1:8000", True),  # listed default
    ("http://127.0.0.1:8000", "127.0.0.1:8000", True),  # served by this API
    ("http://localhost:9000", "localhost:9000", True),
    ("http://[::1]:8000", "[::1]:8000", True),
    ("http://evil.example:8000", "evil.example:8000", False),  # DNS rebinding
    ("http://evil.example", "127.0.0.1:8000", False),
    ("http://127.0.0.1:8000", None, False),
    ("http://127.0.0.1:8000", "[bad", False),
])
def test_origin_rules(origin, host, ok):
    assert origin_allowed(Settings(), origin, host) is ok
