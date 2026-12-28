"""TachyonSampler.capture with a fake sampler subprocess: no CPython 3.15 needed."""
import asyncio
from pathlib import Path

import pytest

from tachyonpulse.config import Settings
from tachyonpulse.core.process_manager import TargetInfo
from tachyonpulse.errors import CaptureError
from tachyonpulse.samplers import tachyon
from tachyonpulse.samplers.base import CaptureConfig

TARGET = TargetInfo(pid=42, create_time=1.0, name="python.exe", exe=None, cmdline="", username="me")
CONFIG = CaptureConfig(pid=42, mode="async", duration_seconds=1, rate_hz=1000)


class FakeProcess:
    def __init__(self, output: Path, *, text=None, returncode=0, stderr=b"", stdout=b"", behaviour=None):
        self.output, self.text, self.final, self.stderr = output, text, returncode, stderr
        self.stdout = stdout
        self.behaviour = behaviour
        self.returncode = None
        self.killed = False

    async def communicate(self):
        if not self.killed:
            if self.behaviour == "timeout":
                raise asyncio.TimeoutError
            if self.behaviour == "hang":
                await asyncio.Event().wait()
        if self.text is not None:
            self.output.write_text(self.text, encoding="utf-8")
        self.returncode = self.final
        return self.stdout, self.stderr

    def kill(self):
        self.killed = True


@pytest.fixture
def run(monkeypatch):
    """Return (capture coroutine factory, list of spawned fake processes)."""
    spawned: list[FakeProcess] = []
    monkeypatch.setattr(tachyon, "still_same_process", lambda _: True)

    def make(settings=None, **fake):
        async def spawn(*cmd, **_):
            proc = FakeProcess(Path(cmd[cmd.index("-o") + 1]), **fake)
            spawned.append(proc)
            return proc

        monkeypatch.setattr(tachyon.asyncio, "create_subprocess_exec", spawn)
        sampler = tachyon.TachyonSampler(settings or Settings(tachyon_python="py"), TARGET, "3.15.0")
        return sampler.capture(CONFIG)

    return make, spawned


async def test_complete_capture(run):
    make, spawned = run
    result = await make(text="tid:1;a.py:f:1 7\n")
    assert result.status == "complete" and result.stacks[0].samples == 7
    assert result.runtime == "3.15.0" and result.measurement == "wall" and not result.synthetic
    assert not spawned[0].output.parent.exists()  # private temp directory is removed


# Real `attach` stdout from CPython 3.15.0a6 (threads mode, 1 s at 1 kHz).
REAL_SUMMARY = b"""Captured 979 samples in 1.01 seconds
Sample rate: 966.48 samples/sec
Error rate: 1.63
Warning: missed 33 samples from the expected total of 1012 (3.26%)
Collapsed stack output written to C:\\tmp\\profile.collapsed
"""


async def test_measured_rate_and_missed_samples_are_kept(run):
    make, _ = run
    result = await make(text="tid:1;a.py:f:1 7\n", stdout=REAL_SUMMARY)
    assert result.effective_rate_hz == pytest.approx(966.48)
    assert result.diagnostics == ["Sampler missed 33 of 1,012 expected samples (3.3%). "
                                  "Time estimates use the measured rate."]


@pytest.mark.parametrize("stdout, rate", [
    ("Sample rate: 1,000.5 samples/sec", 1000.5),
    ("Sample rate: 0.00 samples/sec", None),
    ("Captured 0 samples", None),
    ("", None),
])
def test_parse_summary_rate(stdout, rate):
    assert tachyon.parse_summary(stdout) == (rate, [])


@pytest.mark.parametrize("text", [None, ""])
async def test_idle_target_gives_an_empty_window(run, text):
    make, _ = run
    result = await make(text=text)
    assert result.status == "empty" and result.stacks == []
    assert "no samples" in result.diagnostics[0]


async def test_nonzero_exit_is_classified_and_stderr_stays_private(run):
    make, _ = run
    with pytest.raises(CaptureError) as err:
        await make(returncode=1, stderr=b"PermissionError: secret/path")
    assert err.value.code == "ATTACH_DENIED"
    assert "secret" not in err.value.message and "secret" in err.value.detail


async def test_malformed_output_is_a_parse_error(run):
    make, _ = run
    with pytest.raises(CaptureError) as err:
        await make(text="not a stack\n")
    assert err.value.code == "PARSE_ERROR" and "line 1" in err.value.detail


async def test_oversized_output_is_rejected(run):
    make, _ = run
    with pytest.raises(CaptureError) as err:
        await make(Settings(tachyon_python="py", max_artifact_bytes=4), text="a.py:f:1 1\n")
    assert err.value.code == "CAPTURE_FAILED"


async def test_timeout_kills_only_the_sampler(run):
    make, spawned = run
    with pytest.raises(CaptureError) as err:
        await make(behaviour="timeout")
    assert err.value.code == "CAPTURE_TIMEOUT" and spawned[0].killed


async def test_cancel_reaps_the_sampler(run):
    make, spawned = run
    task = asyncio.create_task(make(behaviour="hang"))
    for _ in range(100):
        if spawned:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert spawned[0].killed


async def test_spawn_failure_is_sampler_unavailable(monkeypatch):
    async def spawn(*_, **__):
        raise FileNotFoundError("py")

    monkeypatch.setattr(tachyon, "still_same_process", lambda _: True)
    monkeypatch.setattr(tachyon.asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(CaptureError) as err:
        await tachyon.TachyonSampler(Settings(tachyon_python="py"), TARGET).capture(CONFIG)
    assert err.value.code == "SAMPLER_UNAVAILABLE"


async def test_reused_pid_is_refused_before_spawning(monkeypatch):
    monkeypatch.setattr(tachyon, "still_same_process", lambda _: False)
    with pytest.raises(CaptureError) as err:
        await tachyon.TachyonSampler(Settings(tachyon_python="py"), TARGET).capture(CONFIG)
    assert err.value.code == "TARGET_EXITED"
