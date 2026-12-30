"""The health watchdog dumps on the first timed-out check; other failures still need the threshold."""
import asyncio

import httpx
import pytest

from tachyonpulse.monitoring import health_watchdog
from tachyonpulse.monitoring.health_watchdog import HealthWatchdog


@pytest.fixture
async def watchdog(monkeypatch):
    dumps, dogs = [], []

    class Dumps:
        async def capture(self, target, **kw):
            dumps.append(kw["reason"])
            return {"id": "dump_1"}

    class Fake:
        def publish(self, *a): pass
        def audit(self, *a): pass

    async def resolve(*_):
        return object()

    monkeypatch.setattr(health_watchdog, "resolve_target", resolve)
    real = httpx.AsyncClient

    def start(handler, **cfg):
        monkeypatch.setattr(health_watchdog.httpx, "AsyncClient",
                            lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
        dog = HealthWatchdog(Fake(), Dumps(), Fake(), None, lambda: None)
        dogs.append(dog)
        dog.start("h", {"pid": 1, "creation_time": 1.0, "url": "http://127.0.0.1:1/health", "interval_seconds": 0.01,
                        "timeout_ms": 100, "failure_threshold": 5, "cooldown_seconds": 60, **cfg})
        return dog

    yield start, dumps
    for dog in dogs:
        await dog.shutdown()


async def _until(check):
    async with asyncio.timeout(5):
        while not check():
            await asyncio.sleep(0.01)


async def test_a_single_timeout_triggers_a_dump(watchdog):
    start, dumps = watchdog

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    start(slow)
    await _until(lambda: dumps)
    assert "timed out after 100 ms" in dumps[0] and "failed 1x" in dumps[0]
    await asyncio.sleep(0.1)
    assert len(dumps) == 1  # cooldown: one dump per incident


async def test_other_failures_still_need_the_threshold(watchdog):
    start, dumps = watchdog
    dog = start(lambda _: httpx.Response(503))
    await _until(lambda: dog.state["h"]["consecutive_failures"] >= 4)
    assert dumps == []
    await _until(lambda: dumps)
    assert "HTTP 503" in dumps[0]
