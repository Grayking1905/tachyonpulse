"""Recorder launcher, hub isolation between clients and parser edge cases."""
import argparse
import io
import json

import pytest

from tachyonpulse import record_asgi
from tachyonpulse.analysis.normalizer import ParseError, parse_folded_stacks
from tachyonpulse.streaming.websocket_manager import Hub


@pytest.mark.parametrize("interval", ["0", "0.5", "3601"])
def test_launcher_rejects_bad_interval(monkeypatch, interval):
    monkeypatch.setattr("sys.argv", ["record_asgi", "main:app", "--interval", interval])
    with pytest.raises(SystemExit) as err:
        record_asgi.main()
    assert err.value.code == 2


@pytest.mark.parametrize("token", [None, "s3cret"])
def test_publish_sends_the_token_only_when_set(monkeypatch, token):
    sent = []

    class Opener:
        def open(self, request, timeout):
            sent.append(request)
            return io.BytesIO(b'{"id": "app_1"}')

    monkeypatch.setattr(record_asgi, "build_opener", lambda *_: Opener())
    monkeypatch.delenv("TACHYONPULSE_TOKEN", raising=False)
    if token:
        monkeypatch.setenv("TACHYONPULSE_TOKEN", token)
    assert record_asgi.publish({"requests": []}, 8000) == "app_1"
    assert sent[0].full_url == "http://127.0.0.1:8000/api/reports"
    assert sent[0].get_header("Authorization") == (f"Bearer {token}" if token else None)


async def test_launcher_saves_completed_requests(monkeypatch, tmp_path):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    class Server:
        def __init__(self, config):
            self.app = config

        async def serve(self):
            async def receive():
                return {"type": "http.request"}

            async def send(_):
                pass

            await self.app({"type": "http", "method": "GET"}, receive, send)

    monkeypatch.setattr(record_asgi, "import_from_string", lambda _: app)
    monkeypatch.setattr(record_asgi.uvicorn, "Config", lambda recorder, **_: recorder)
    monkeypatch.setattr(record_asgi.uvicorn, "Server", Server)
    args = argparse.Namespace(app="m:a", factory=False, name=None, output=tmp_path, host="127.0.0.1", port=1,
                              interval=1.0, publish_port=None)
    await record_asgi.run(args)
    files = list(tmp_path.iterdir())
    assert len(files) == 1 and files[0].suffix == ".json"
    assert json.loads(files[0].read_text())["requests"][0]["status"] == 200


@pytest.mark.xfail(strict=True, reason="BUG: Hub.get writes dropped_updates into the message dict that all "
                                       "subscribers and the replay cache share")
async def test_slow_client_loss_is_not_reported_to_fast_client():
    hub = Hub(queue_size=1)
    slow, fast = hub.subscribe("s"), hub.subscribe("s")
    for i in range(3):
        hub.publish("s", "snapshot", {"i": i})
        if i < 2:
            await fast.get(0.1)  # the fast client keeps up
    assert (await slow.get(0.1))["data"]["dropped_updates"] == 2  # the slow client lost two
    assert "dropped_updates" not in (await fast.get(0.1))["data"]  # the fast client lost none


async def test_unsubscribed_client_receives_nothing():
    hub = Hub()
    sub = hub.subscribe("s")
    hub.unsubscribe("s", sub)
    hub.publish("s", "snapshot", {})
    assert hub.subscriber_count("s") == 0 and await sub.get(0.01) is None


async def test_closed_channel_is_not_replayed():
    hub = Hub()
    hub.publish("s", "snapshot", {})
    hub.close_channel("s")
    assert await hub.subscribe("s").get(0.01) is None


async def test_queue_of_must_keep_messages_stays_bounded():
    hub = Hub(queue_size=2)
    sub = hub.subscribe("s")
    for i in range(5):
        hub.publish("s", "alert", {"i": i})
    assert [(await sub.get(0.01))["data"]["i"] for _ in range(2)] == [3, 4]


@pytest.mark.xfail(strict=True, raises=ValueError,
                   reason="BUG: str.isdigit() accepts superscripts, int() then raises ValueError, not ParseError")
def test_non_ascii_digit_count_is_a_parse_error():
    with pytest.raises(ParseError):
        parse_folded_stacks("a.py:f:1 \u00b2")
