import asyncio
from pathlib import Path

import pytest

from tachyonpulse.errors import CaptureError
from tachyonpulse.models.session import parse_rate
from tachyonpulse.samplers.base import CaptureConfig
from tachyonpulse.samplers.demo import DemoSampler
from tachyonpulse.samplers.tachyon import AGENT, classify_failure, stream_command
from tachyonpulse.streaming.websocket_manager import Hub
from tachyonpulse.monitoring.health_watchdog import validate_health_url
from tachyonpulse.errors import InvalidRequest


def test_rate_parsing():
    assert parse_rate("1khz") == 1000 and parse_rate("500hz") == 500 and parse_rate("2k") == 2000
    assert parse_rate(1000) == 1000
    for bad in ("fast", "10hz", "9khz", 99999):
        with pytest.raises(ValueError):
            parse_rate(bad)


@pytest.mark.parametrize("mode", ["async", "async_all", "threads", "cpu", "combined"])
def test_stream_command_per_mode(mode):
    cfg = CaptureConfig(pid=42, mode=mode, duration_seconds=2, rate_hz=1000)
    cmd = stream_command("py", cfg, 30, 1000)
    assert cmd[:4] == ["py", str(AGENT), "stream", "42"]
    assert cmd[cmd.index("--mode") + 1] == mode and cmd[cmd.index("--window") + 1] == "2"
    assert cmd[cmd.index("--duration") + 1] == "30.000" and "--duration" not in stream_command("py", cfg, None, 1)


def test_stream_command_rejects_bad_input():
    with pytest.raises(CaptureError):
        stream_command("py", CaptureConfig(pid=None, mode="async", duration_seconds=1, rate_hz=1000), None, 1)
    with pytest.raises(CaptureError):
        stream_command("py", CaptureConfig(pid=1, mode="gil", duration_seconds=1, rate_hz=1000), None, 1)


def test_failure_classification_has_distinct_codes():
    assert classify_failure(1, "PermissionError: Operation not permitted", True).code == "ATTACH_DENIED"
    assert classify_failure(1, "boom", False).code == "TARGET_EXITED"
    assert classify_failure(1, "unsupported version", True).code == "INCOMPATIBLE_RUNTIME"
    assert classify_failure(1, "weird", True).code == "CAPTURE_FAILED"
    assert classify_failure(3, "", True).code == "TARGET_EXITED"  # engine exit code for a vanished target


async def test_demo_sampler_is_marked_synthetic_and_deterministic():
    s = DemoSampler(simulate_wait=False)
    cfg = CaptureConfig(pid=None, mode="async", duration_seconds=2, rate_hz=1000, scenario="regressed", sequence=3)
    a, b = await s.capture(cfg), await s.capture(cfg)
    assert a.synthetic and "SYNTHETIC" in a.diagnostics[0]
    assert [x.samples for x in a.stacks] == [x.samples for x in b.stacks]


async def test_hub_coalesces_snapshots_but_keeps_alerts():
    hub = Hub(queue_size=3)
    sub = hub.subscribe("s1")
    hub.publish("s1", "alert", {"n": 0})
    for i in range(10):
        hub.publish("s1", "snapshot", {"i": i})
    msgs = [await sub.get(0.1) for _ in range(3)]
    assert "alert" in [m["type"] for m in msgs]
    snaps = [m for m in msgs if m["type"] == "snapshot"]
    assert snaps[-1]["data"]["i"] == 9                       # newest snapshot survives
    assert any(m["data"].get("dropped_updates", 0) > 0 for m in snaps)  # loss is visible


async def test_hub_reports_dropped_updates_and_replays_latest():
    hub = Hub(queue_size=2)
    sub = hub.subscribe("s1")
    for i in range(5):
        hub.publish("s1", "snapshot", {"i": i})
    msg = await sub.get(0.1)
    assert msg["data"]["dropped_updates"] >= 1
    late = hub.subscribe("s1")
    assert (await late.get(0.1))["data"]["i"] == 4


async def test_subscriber_timeout_returns_none():
    assert await Hub().subscribe("x").get(0.05) is None


def test_health_url_loopback_only():
    assert validate_health_url("http://127.0.0.1:8001/health")
    assert validate_health_url("http://localhost:8001/health")
    for bad in ("http://example.com/h", "http://10.0.0.5/h", "ftp://127.0.0.1/", "http://u:p@127.0.0.1/"):
        with pytest.raises(InvalidRequest):
            validate_health_url(bad)
