"""Command-line interface with the sampler and process lookup replaced by fakes."""
import json

import pytest
from typer.testing import CliRunner

from tachyonpulse import cli
from tachyonpulse.core.process_manager import TargetInfo
from tachyonpulse.core.runtime_validator import SamplerRuntime
from tachyonpulse.errors import AppError
from tachyonpulse.models.profile import ProfileSnapshot, StackRecord
from tachyonpulse.samplers.base import CaptureResult

runner = CliRunner()


@pytest.fixture
def fake_sampler(monkeypatch):
    async def require(_):
        return SamplerRuntime("py", "3.15.0", True, False)

    async def resolve(pid, *_):
        return TargetInfo(pid=pid, create_time=1.0, name="python", exe=None, cmdline="", username="me")

    class Sampler:
        def __init__(self, *_):
            pass

        async def capture(self, config):
            stack = StackRecord(frames=["<task>", "block (app.py:32)"], samples=80)
            return CaptureResult(provider="tachyon", stacks=[stack], started_at="s", ended_at="2026-01-01T00:00:00Z",
                                 elapsed_seconds=1.0)

    monkeypatch.setattr(cli, "require_sampler", require)
    monkeypatch.setattr(cli, "resolve_target", resolve)
    monkeypatch.setattr(cli, "TachyonSampler", Sampler)


def test_attach_prints_hotspots_alerts_and_writes_json(fake_sampler, tmp_path):
    out = tmp_path / "profile.json"
    result = runner.invoke(cli.app, ["attach", "42", "--duration", "1", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert "80 samples" in result.output and "block" in result.output and "potential blocker" in result.output
    assert json.loads(out.read_text())["profile"]["pid"] == 42


DUMP = {"pid": 42, "captured_at": "t", "python": "3.15.3", "errors": [],
        "threads": [{"interpreter_id": 0, "thread_id": 7, "status": ["HAS_GIL"],
                     "frames": [{"func": "leaf", "file": "app.py", "line": 9},
                                {"func": "main", "file": "app.py", "line": 1}]}],
        "tasks": [{"thread_id": 7, "task_id": 1, "name": "Task-1",
                   "coroutine_stack": [[{"func": "handler", "file": "app.py", "line": 5}]],
                   "awaited_by": [{"task_id": 2, "frames": [{"func": "gather", "file": "tasks.py", "line": 3}]}]}]}


@pytest.mark.parametrize("flag", [[], ["--json"]])
def test_dump_prints_threads_and_tasks(fake_sampler, monkeypatch, flag):
    async def read(python, pid):
        assert pid == 42
        return DUMP

    monkeypatch.setattr(cli, "read_dump", read)
    result = runner.invoke(cli.app, ["dump", "42", *flag])
    assert result.exit_code == 0, result.output
    if flag:
        assert json.loads(result.output)["tasks"][0]["name"] == "Task-1"
    else:
        out = result.output
        assert "== Threads (1) ==" in out and "== Asyncio tasks (1) ==" in out
        assert out.index("in main") < out.index("in leaf")  # oldest call first, like a traceback
        assert "awaited by task id 2" in out


def test_processes_lists_compatibility(fake_sampler, monkeypatch):
    async def listing(*_):
        return [{"pid": 7, "python_version": None, "compatible": None, "cmdline": "python app.py"}]

    monkeypatch.setattr(cli, "list_python_processes", listing)
    result = runner.invoke(cli.app, ["processes"])
    assert result.exit_code == 0, result.output
    assert "Python 3.15.0" in result.output and "unverified" in result.output


def test_app_errors_exit_1_with_the_stable_code(monkeypatch):
    async def unavailable(_):
        raise AppError("SAMPLER_UNAVAILABLE", "needs 3.15", 503)

    monkeypatch.setattr(cli, "require_sampler", unavailable)
    for command in (["processes"], ["attach", "1"], ["dump", "1"]):
        result = runner.invoke(cli.app, command)
        assert result.exit_code == 1 and "SAMPLER_UNAVAILABLE" in result.output, command


def _write(path, mode, frames):
    snap = ProfileSnapshot(profile_id="prof_000000000000", session_id="sess_000000000000", sequence=1,
                           provider="tachyon", mode=mode, duration_seconds=1, requested_sampling_rate_hz=1000,
                           total_samples=10, captured_at="t", stacks=[StackRecord(frames=frames, samples=10)])
    path.write_text(json.dumps({"profile": snap.model_dump()}))
    return str(path)


def test_compare_prints_percentage_points(tmp_path):
    a = _write(tmp_path / "a.json", "async", ["old (a.py:1)"])
    b = _write(tmp_path / "b.json", "async", ["new (a.py:2)"])
    result = runner.invoke(cli.app, ["compare", a, b])
    assert result.exit_code == 0, result.output
    assert "+100.00 pp" in result.output and "-100.00 pp" in result.output


def test_compare_refuses_different_modes(tmp_path):
    a = _write(tmp_path / "a.json", "async", ["f"])
    b = _write(tmp_path / "b.json", "cpu", ["f"])
    result = runner.invoke(cli.app, ["compare", a, b])
    assert result.exit_code == 1 and "INCOMPATIBLE_PROFILES" in result.output


@pytest.mark.parametrize("host, warns", [("127.0.0.1", False), ("0.0.0.0", True)])
def test_serve_warns_when_bound_beyond_loopback(monkeypatch, host, warns):
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: calls.append(kw))
    result = runner.invoke(cli.app, ["serve", "--host", host])
    assert result.exit_code == 0 and calls[0]["host"] == host
    assert ("TACHYONPULSE_TOKEN" in result.output) is warns
