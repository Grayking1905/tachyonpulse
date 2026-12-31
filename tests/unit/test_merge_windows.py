"""Whole-session merge: counts add up per call path, identity and rate are kept honestly."""
import pytest

from tachyonpulse.analysis.merge import merge_windows
from tachyonpulse.errors import Conflict, InvalidRequest
from tachyonpulse.models.profile import ProfileSnapshot, StackRecord


def _snap(seq, stacks, *, mode="async", rate=None, elapsed=2.0, threads=None, status="complete", synthetic=False):
    return ProfileSnapshot(profile_id=f"prof_{seq:012x}", session_id="sess_1", sequence=seq, provider="tachyon",
                           synthetic=synthetic, mode=mode, duration_seconds=2, elapsed_seconds=elapsed,
                           requested_sampling_rate_hz=1000, effective_sampling_rate_hz=rate,
                           total_samples=sum(s.samples for s in stacks), captured_at="t", stacks=stacks,
                           thread_stacks=threads, status=status)


def _rec(frames, n, thread=None, task=None):
    return StackRecord(frames=frames.split(";"), samples=n, thread_id=thread, task=task)


def test_counts_add_up_per_path_and_keep_thread_and_task():
    a = _snap(1, [_rec("main;work", 5, "1", "T1"), _rec("main;idle", 3, "1")])
    b = _snap(2, [_rec("main;work", 7, "1", "T1"), _rec("main;work", 2, "2", "T2")])
    m = merge_windows([b, a])
    got = {(tuple(s.frames), s.thread_id, s.task): s.samples for s in m.stacks}
    assert got == {(("main", "work"), "1", "T1"): 12, (("main", "idle"), "1", None): 3,
                   (("main", "work"), "2", "T2"): 2}
    assert sum(s.samples for s in m.stacks) == 17
    assert (m.windows, m.first_sequence, m.last_sequence) == (2, 1, 2)
    assert (m.duration_seconds, m.elapsed_seconds, m.status) == (4, 4.0, "complete")
    assert m.stacks[0].samples == 12  # biggest first


def test_measured_rate_is_time_weighted_and_unknown_if_any_window_lacks_it():
    fast, slow = _snap(1, [_rec("a", 1)], rate=1000, elapsed=3), _snap(2, [_rec("a", 1)], rate=500, elapsed=1)
    assert merge_windows([fast, slow]).effective_sampling_rate_hz == 875
    assert merge_windows([fast, _snap(3, [_rec("a", 1)])]).effective_sampling_rate_hz is None


def test_thread_stacks_merge_only_when_present_and_status_carries_partial():
    t = [_rec("thread;x", 4, "9")]
    m = merge_windows([_snap(1, [_rec("a", 1)], threads=t, mode="combined"),
                       _snap(2, [_rec("a", 1)], threads=t, mode="combined", status="partial")])
    assert [s.samples for s in m.thread_stacks] == [8] and m.status == "partial"
    assert merge_windows([_snap(1, [_rec("a", 1)])]).thread_stacks is None
    assert merge_windows([_snap(1, [], status="empty")]).status == "empty"


def test_refuses_empty_and_mixed_windows():
    with pytest.raises(InvalidRequest):
        merge_windows([])
    with pytest.raises(Conflict):
        merge_windows([_snap(1, [_rec("a", 1)]), _snap(2, [_rec("a", 1)], mode="threads")])
    with pytest.raises(Conflict):
        merge_windows([_snap(1, [_rec("a", 1)]), _snap(2, [_rec("a", 1)], synthetic=True)])
