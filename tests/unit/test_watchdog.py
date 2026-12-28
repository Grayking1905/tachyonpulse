"""Health watchdog: failure threshold, cooldown and error reporting, with a fake HTTP transport."""
import asyncio

import httpx
import pytest

from tachyonpulse.errors import AppError, InvalidRequest
from tachyonpulse.monitoring import health_watchdog
from tachyonpulse.monitoring.health_watchdog import HealthWatchdog, validate_health_url


class Fakes:
    def __init__(self):
        self.dumps, self.events, self.audits = [], [], []

    async def capture(self, target, **kwargs):
        self.dumps.append(kwargs["reason"])
        return {"id": "dump_1"}

    def publish(self, channel, type_, data):
        self.events.append((type_, data))

    def audit(self, *args):
        self.audits.append(args)


async def _until(check, seconds=5):
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.01)


@pytest.fixture
async def start(monkeypatch):
    fakes, dogs = Fakes(), []
    real_client = httpx.AsyncClient

    async def resolve(*_):
        return object()

    monkeypatch.setattr(health_watchdog, "resolve_target", resolve)

    def make(handler, url="http://127.0.0.1:1/health", threshold=2):
        calls = []

        def counted(request):
            calls.append(request)
            return handler(request)

        monkeypatch.setattr(health_watchdog.httpx, "AsyncClient",
                            lambda **kw: real_client(transport=httpx.MockTransport(counted), **kw))
        dog = HealthWatchdog(fakes, fakes, fakes, None, lambda: "3.15.0")
        dogs.append(dog)
        dog.start("h1", {"pid": 1, "creation_time": 1.0, "url": url, "interval_seconds": 0.01, "timeout_ms": 100,
                         "failure_threshold": threshold, "cooldown_seconds": 60})
        return dog, calls

    yield make, fakes
    for dog in dogs:
        await dog.shutdown()


@pytest.mark.parametrize("status", [200, 404])
async def test_responses_below_500_are_healthy(start, status):
    make, fakes = start
    dog, calls = make(lambda _: httpx.Response(status))
    await _until(lambda: len(calls) >= 3)
    assert dog.state["h1"]["healthy"] is True and fakes.dumps == []


async def test_repeated_failures_dump_once_per_cooldown(start):
    make, fakes = start
    dog, calls = make(lambda _: httpx.Response(500))
    await _until(lambda: len(calls) >= 6)
    assert len(fakes.dumps) == 1 and "HTTP 500" in fakes.dumps[0]
    assert dog.state["h1"]["last_dump_id"] == "dump_1"
    assert fakes.events[0][0] == "dump" and fakes.audits[0][0] == "watchdog"


async def test_connection_errors_count_as_failures(start):
    make, fakes = start

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    dog, _ = make(refuse)
    await _until(lambda: fakes.dumps)
    assert dog.state["h1"]["last_error"] == "ConnectError"


async def test_dump_failure_is_published_and_loop_continues(start, monkeypatch):
    make, fakes = start

    async def denied(*_):
        raise AppError("ATTACH_DENIED", "no access", 403)

    dog, calls = make(lambda _: httpx.Response(500), threshold=1)
    monkeypatch.setattr(health_watchdog, "resolve_target", denied)
    await _until(lambda: fakes.events)
    seen = len(calls)
    await _until(lambda: len(calls) > seen)
    assert fakes.events[0] == ("error", {"code": "ATTACH_DENIED", "message": "no access", "health_target_id": "h1"})


async def test_stop_cancels_and_forgets_state(start):
    make, _ = start
    dog, calls = make(lambda _: httpx.Response(200))
    await _until(lambda: calls)
    dog.stop("h1")
    dog.stop("h1")  # idempotent
    seen = len(calls)
    await asyncio.sleep(0.05)
    assert len(calls) == seen and "h1" not in dog.state


@pytest.mark.parametrize("url", ["http://127.0.0.1:abc/health", "http://127.0.0.1:99999/health",
                                 "http://localhost:-1/"])
def test_malformed_port_is_rejected(url):
    with pytest.raises(InvalidRequest, match="invalid port"):
        validate_health_url(url)


def test_saved_target_with_bad_url_is_not_started():
    dog = HealthWatchdog(None, None, None, None, lambda: None)
    dog.start("h1", {"url": "http://127.0.0.1:abc/health"})
    assert "h1" not in dog._tasks and "invalid port" in dog.state["h1"]["last_error"]


async def test_unexpected_probe_error_counts_as_failure_and_loop_continues(start):
    make, fakes = start

    def broken(_):
        raise RuntimeError("client bug")

    dog, calls = make(broken)
    await _until(lambda: len(calls) >= 4)
    assert dog.state["h1"]["last_error"] == "RuntimeError" and fakes.dumps


async def test_unexpected_dump_crash_is_reported_and_loop_continues(start, monkeypatch):
    make, fakes = start

    async def crash(*_):
        raise OSError("disk gone")

    dog, calls = make(lambda _: httpx.Response(500), threshold=1)
    monkeypatch.setattr(health_watchdog, "resolve_target", crash)
    await _until(lambda: fakes.events)
    seen = len(calls)
    await _until(lambda: len(calls) > seen)
    assert fakes.events[0][1]["code"] == "INTERNAL_ERROR"
