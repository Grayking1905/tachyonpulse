"""TachyonSampler against a fake attachment engine: a real subprocess that prints canned JSON lines.

No CPython 3.15 needed. The real engine is covered by tests/integration/test_real_tachyon.py.
"""
import asyncio
import json
import sys
import textwrap

import pytest

from tachyonpulse.config import Settings
from tachyonpulse.core.process_manager import TargetInfo
from tachyonpulse.errors import CaptureError
from tachyonpulse.samplers import tachyon
from tachyonpulse.samplers.base import CaptureConfig

TARGET = TargetInfo(pid=42, create_time=1.0, name="python.exe", exe=None, cmdline="", username="me")
CONFIG = CaptureConfig(pid=42, mode="async", duration_seconds=1, rate_hz=1000)


def window(seq=1, stacks="tid:1;<task>:T:0;a.py:f:1 7\n", thread_stacks=None, ticks=990, expected=1000, **extra):
    return {"type": "window", "seq": seq, "started_at": "s", "ended_at": f"e{seq}", "elapsed": 1.0,
            "ticks": ticks, "failed": 0, "expected": expected, "stacks": stacks, "thread_stacks": thread_stacks,
            **extra}


FAKE = textwrap.dedent("""
    import json, sys, time
    lines, code, err, hang = json.loads(open(sys.argv[-1]).read())
    open(sys.argv[-1] + ".args", "w").write(json.dumps(sys.argv[1:-1]))
    for line in lines:
        print(line if isinstance(line, str) else json.dumps(line), flush=True)
    if err:
        print(err, file=sys.stderr)
    if hang:
        time.sleep(60)
    sys.exit(code)
""")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """engine(lines, code=0, stderr="", hang=False) -> sampler whose engine prints `lines` then exits."""
    monkeypatch.setattr(tachyon, "still_same_process", lambda _: True)
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE)
    spec = tmp_path / "spec.json"

    def make(lines, code=0, stderr="", hang=False, settings=None):
        spec.write_text(json.dumps([lines, code, stderr, hang]))
        real = tachyon.agent_command
        monkeypatch.setattr(tachyon, "agent_command", lambda python, *args: [sys.executable, str(script),
                                                                           *real(python, *args)[2:], str(spec)])
        return tachyon.TachyonSampler(settings or Settings(tachyon_python=sys.executable), TARGET, "3.15.3")

    make.args = lambda: json.loads((tmp_path / "spec.json.args").read_text())
    return make


async def collect(sampler, total=None):
    return [w async for w in sampler.stream(CONFIG, total_seconds=total)]


async def test_streams_one_result_per_window_with_measured_rate(engine):
    sampler = engine([{"type": "started"}, window(1), window(2, ticks=500), {"type": "end", "reason": "duration"}])
    results = await collect(sampler, 2)
    assert [r.ended_at for r in results] == ["e1", "e2"]
    first = results[0]
    assert first.stacks[0].samples == 7 and first.stacks[0].task == "T" and first.thread_stacks is None
    assert first.effective_rate_hz == 990.0 and first.runtime == "3.15.3" and first.status == "complete"
    assert results[1].diagnostics == ["Sampler missed 500 of 1,000 expected samples (50.0%). "
                                      "Time estimates use the measured rate."]
    assert engine.args()[:4] == ["stream", "42", "--mode", "async"]


async def test_combined_window_carries_thread_stacks(engine):
    sampler = engine([window(thread_stacks="tid:2;b.py:g:3 4\ntid:3;c.py:h:5 1\n"), {"type": "end"}])
    [result] = await collect(sampler)
    assert [s.samples for s in result.thread_stacks] == [4, 1]


async def test_capture_returns_a_single_window(engine):
    result = await engine([window(1), window(2, stacks="tid:1;b.py:g:2 3\n"), {"type": "end"}]).capture(CONFIG)
    assert sorted(s.samples for s in result.stacks) == [3, 7] and result.ended_at == "e2"
    assert any("took" in d for d in result.diagnostics)


async def test_idle_target_gives_an_empty_window(engine):
    [result] = await collect(engine([window(stacks=""), {"type": "end"}]))
    assert result.status == "empty" and result.stacks == []
    assert any("no samples" in d for d in result.diagnostics)


async def test_attach_failure_is_classified_and_stderr_stays_private(engine):
    with pytest.raises(CaptureError) as err:
        await collect(engine([], code=2, stderr="Permission denied attaching to 42: secret/path"))
    assert err.value.code == "ATTACH_DENIED"
    assert "secret" not in err.value.message and "secret" in err.value.detail


async def test_target_exit_mid_stream_keeps_earlier_windows(engine):
    sampler = engine([window(1), {"type": "end", "reason": "exited"}], code=3)
    got = []
    with pytest.raises(CaptureError) as err:
        async for result in sampler.stream(CONFIG):
            got.append(result)
    assert err.value.code == "TARGET_EXITED" and len(got) == 1


@pytest.mark.parametrize("lines, code", [
    (["not json"], "PARSE_ERROR"),
    ([window(stacks="not a stack\n")], "PARSE_ERROR"),
    ([window(stacks=None, oversized=True)], "CAPTURE_FAILED"),
])
async def test_bad_engine_output(engine, lines, code):
    with pytest.raises(CaptureError) as err:
        await collect(engine(lines))
    assert err.value.code == code


async def test_line_longer_than_the_size_limit_is_rejected(engine):
    huge = window(stacks="tid:1;a.py:f:1 1\n" * 2000)
    with pytest.raises(CaptureError) as err:
        await collect(engine([huge], settings=Settings(tachyon_python=sys.executable, max_artifact_bytes=1000)))
    assert err.value.code == "CAPTURE_FAILED"


async def test_silent_engine_times_out_and_is_killed(engine, monkeypatch):
    monkeypatch.setattr(tachyon, "_START_GRACE_SECONDS", 0.5)
    started = asyncio.get_running_loop().time()
    with pytest.raises(CaptureError) as err:
        await collect(engine([], hang=True))
    assert err.value.code == "CAPTURE_TIMEOUT"
    assert asyncio.get_running_loop().time() - started < 10  # killed, not waited out


async def test_cancel_kills_the_engine(engine):
    sampler = engine([window(1)], hang=True)
    task = asyncio.create_task(collect(sampler))
    await asyncio.sleep(1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 10)


async def test_spawn_failure_is_sampler_unavailable(monkeypatch):
    monkeypatch.setattr(tachyon, "still_same_process", lambda _: True)
    sampler = tachyon.TachyonSampler(Settings(tachyon_python="definitely-not-python"), TARGET)
    with pytest.raises(CaptureError) as err:
        await sampler.capture(CONFIG)
    assert err.value.code == "SAMPLER_UNAVAILABLE"


async def test_reused_pid_is_refused_before_spawning(monkeypatch):
    monkeypatch.setattr(tachyon, "still_same_process", lambda _: False)
    with pytest.raises(CaptureError) as err:
        await tachyon.TachyonSampler(Settings(tachyon_python="py"), TARGET).capture(CONFIG)
    assert err.value.code == "TARGET_EXITED"
