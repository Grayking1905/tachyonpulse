"""Combined mode: async await chains and every OS thread from the same ticks."""
from tachyonpulse.analysis.normalizer import parse_folded_stacks
from tachyonpulse.analysis.pipeline import analyze
from tachyonpulse.models.profile import ProfileSnapshot


def test_combined_snapshot_has_threads_from_the_same_window(real_async_text, real_threads_text):
    stacks, threads = parse_folded_stacks(real_async_text), parse_folded_stacks(real_threads_text)
    s = ProfileSnapshot(profile_id="prof_000000000000", session_id="sess_000000000000", sequence=1,
                        provider="tachyon", mode="combined", duration_seconds=2, requested_sampling_rate_hz=1000,
                        total_samples=sum(x.samples for x in stacks), captured_at="t", stacks=stacks,
                        thread_stacks=threads)
    payload, alerts = analyze(s, 20)
    assert payload["tasks"]["available"] and payload["threads"]["total_samples"] == sum(x.samples for x in threads)
    assert payload["thread_flamegraph"]["value"] == sum(x.samples for x in threads)
    assert payload["blocker_detection"]["available"] and alerts


def test_other_modes_keep_threads_from_their_own_stacks(real_threads_text):
    stacks = parse_folded_stacks(real_threads_text)
    s = ProfileSnapshot(profile_id="prof_000000000000", session_id="sess_000000000000", sequence=1,
                        provider="tachyon", mode="threads", duration_seconds=2, requested_sampling_rate_hz=1000,
                        total_samples=sum(x.samples for x in stacks), captured_at="t", stacks=stacks)
    payload, _ = analyze(s, 20)
    assert payload["thread_flamegraph"] is None and payload["threads"]["total_samples"] == s.total_samples
