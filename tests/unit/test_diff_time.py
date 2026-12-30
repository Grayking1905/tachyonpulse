"""Differential: functions that regressed in time (CPU time in cpu mode)."""
import pytest

from tachyonpulse.analysis.differential import diff_profiles
from tachyonpulse.models.profile import ProfileSnapshot, StackRecord


def snap(stacks, *, mode="cpu", rate=1000, effective=None, seconds=2.0, sid="a"):
    return ProfileSnapshot(profile_id=f"prof_00000000000{sid}", session_id="sess_000000000000", sequence=1,
                           provider="import", mode=mode, measurement="cpu" if mode == "cpu" else "wall",
                           duration_seconds=seconds, elapsed_seconds=seconds, requested_sampling_rate_hz=rate,
                           effective_sampling_rate_hz=effective, total_samples=sum(s.samples for s in stacks),
                           captured_at="t", stacks=stacks)


def rec(*frames, n):
    return StackRecord(frames=list(frames), samples=n)


def test_diff_reports_functions_that_regressed_in_cpu_time():
    # Commit A: work 400 samples in 2 s at 1 kHz = 200 ms/s. Commit B: 1000 samples in 2 s = 500 ms/s.
    a = snap([rec("main", "work", n=400), rec("main", "idle", n=100)])
    b = snap([rec("main", "work", n=1000), rec("main", "idle", n=100), rec("main", "new_hot", n=10)], sid="b")
    result = diff_profiles(a, b)
    assert result["time_basis"] == "cpu" and result["time_unit"] == "ms_per_second"
    regressed = {r["name"]: r for r in result["regressions"]}
    assert regressed["work"]["delta_ms_per_s"] == pytest.approx(300.0)
    assert regressed["new_hot"]["baseline_ms_per_s"] == 0 and regressed["new_hot"]["current_ms_per_s"] == 5.0
    assert "idle" not in regressed  # same time in both
    assert result["regressions"][0]["name"] == "work"  # largest time increase first


def test_diff_time_uses_the_measured_rate_and_window_length():
    a = snap([rec("f", n=100)], rate=1000, effective=500.0, seconds=1.0)      # 100 x 2 ms / 1 s = 200 ms/s
    b = snap([rec("f", n=100)], rate=1000, seconds=2.0, sid="b")             # 100 x 1 ms / 2 s = 50 ms/s
    row = diff_profiles(a, b)["functions"][0]
    assert row["baseline_ms_per_s"] == pytest.approx(200) and row["current_ms_per_s"] == pytest.approx(50)
    assert diff_profiles(a, b)["regressions"] == []


def test_wall_mode_reports_wall_time():
    a = snap([rec("f", n=10)], mode="threads")
    b = snap([rec("f", n=50)], mode="threads", sid="b")
    result = diff_profiles(a, b)
    assert result["time_basis"] == "wall" and result["regressions"][0]["delta_ms_per_s"] == pytest.approx(20)
