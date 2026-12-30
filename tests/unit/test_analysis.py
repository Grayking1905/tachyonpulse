import pytest

from tachyonpulse.analysis.blocker_detector import detect_blockers
from tachyonpulse.analysis.differential import compare_profiles, diff_tree, function_deltas
from tachyonpulse.analysis.flamegraph import build_flamegraph, build_tree, hotspots
from tachyonpulse.analysis.normalizer import aggregate_by_frames, parse_folded_stacks
from tachyonpulse.analysis.async_analyzer import summarize_tasks
from tachyonpulse.analysis.thread_analyzer import summarize_threads
from tachyonpulse.models.profile import StackRecord


def _leaf_self_sum(node):
    return node["self"] + sum(_leaf_self_sum(c) for c in node["children"])


def test_flamegraph_totals_and_merge():
    stacks = {("a", "b"): 3, ("a", "c"): 2, ("a",): 1}
    tree = build_flamegraph(stacks)
    assert tree["value"] == 6 == _leaf_self_sum(tree)
    a = tree["children"][0]
    assert a["value"] == 6 and a["self"] == 1


def test_flamegraph_pruning_keeps_totals(real_async_text):
    folded = aggregate_by_frames(parse_folded_stacks(real_async_text))
    tree = build_flamegraph(folded, min_fraction=0.05)
    assert tree["value"] == sum(folded.values()) == _leaf_self_sum(tree)
    assert tree["pruned_nodes"] > 0


def test_hotspots_rank_by_self():
    rows = hotspots({("main (m.py:1)", "slow (m.py:2)"): 9, ("main (m.py:1)", "fast (m.py:3)"): 1})
    assert rows[0]["name"] == "slow" and rows[0]["self_pct"] == 90.0
    assert next(r for r in rows if r["name"] == "main")["inclusive_pct"] == 100.0


def test_diff_normalizes_unequal_totals():
    base = {("a", "x"): 50, ("a", "y"): 50}            # 100 samples
    cur = {("a", "x"): 100, ("a", "y"): 100, ("a", "z"): 200}   # 400 samples
    rows = {tuple(r["stack"]): r for r in compare_profiles(base, cur)}
    assert rows[("a", "x")]["delta_pp"] == pytest.approx(-25.0)
    assert rows[("a", "z")]["delta_pp"] == pytest.approx(50.0) and rows[("a", "z")]["status"] == "added"
    assert sum(r["delta_pp"] for r in rows.values()) == pytest.approx(0.0)


def test_diff_tree_widths_non_negative_and_signed_delta():
    tree = diff_tree({("a", "x"): 80, ("a", "y"): 20}, {("a", "x"): 20, ("a", "y"): 80}, min_fraction=0)

    def walk(n):
        assert n["value"] >= 0
        for c in n["children"]:
            walk(c)

    walk(tree)
    kids = {c["label"]: c for c in tree["children"][0]["children"]}
    assert kids["x"]["delta_pp"] == pytest.approx(-60) and kids["y"]["delta_pp"] == pytest.approx(60)
    assert function_deltas({("a", "x"): 1}, {("a", "y"): 1})[0]["delta_pp"] in (-100, 100)


def test_empty_diff_rejected():
    with pytest.raises(ValueError):
        compare_profiles({}, {("a",): 1})


def _detect(text, **kw):
    stacks = parse_folded_stacks(text)
    defaults = dict(mode="async", measurement="wall", rate_hz=1000, threshold_ms=20)
    return detect_blockers(stacks, **(defaults | kw))


def test_detects_blockers_in_real_capture(real_async_text):
    res = _detect(real_async_text)
    assert res.available
    leaves = {a.stack[-1] for a in res.alerts}
    assert any("block (app.py" in l for l in leaves)          # hidden time.sleep in async def
    json_alert = next(a for a in res.alerts if a.kind == "sync_json")
    assert any("process_request" in f for f in json_alert.stack)
    for a in res.alerts:
        assert a.contiguous_duration_proven is False
        assert a.estimated_observed_ms == pytest.approx(a.observed_samples)  # 1 kHz


def test_detector_unavailable_for_non_async_modes(real_threads_text):
    res = _detect(real_threads_text, mode="threads")
    assert not res.available and res.alerts == [] and "async" in res.reason.lower()


def test_negative_controls_not_flagged():
    fix = "tid:1;<task>:T:0;h.py:run_asgi:1;app.py:fix:60;tasks.py:sleep:702 500\n"
    idle = "tid:1;<task>:T:0;h.py:run_asgi:1;base_events.py:_run_once:2060;selectors.py:select:314 500\n"
    assert _detect(fix).alerts == []
    assert _detect(idle).alerts == []


def test_event_loop_transport_calls_not_flagged():
    # Seen on CPython 3.15.3 / Windows: the proactor's overlapped send is asyncio machinery, not a blocker.
    send = "tid:1;<task>:T:0;h.py:run_asgi:1;windows_events.py:IocpProactor.send:543 500\n"
    recv = "tid:1;<task>:T:0;h.py:run_asgi:1;selector_events.py:_SelectorSocketTransport.write:1100 500\n"
    assert _detect(send).alerts == [] and _detect(recv).alerts == []


def test_below_threshold_not_flagged():
    text = "tid:1;<task>:T:0;h.py:run_asgi:1;app.py:block:32 10\n"
    assert _detect(text, threshold_ms=20).alerts == []
    assert len(_detect(text, threshold_ms=5).alerts) == 1


@pytest.mark.parametrize("measured, basis, ms", [(500.0, "measured_rate", 60.0), (None, "requested_rate", 30.0),
                                                 (0.0, "requested_rate", 30.0)])
def test_analysis_estimates_time_from_the_measured_rate(measured, basis, ms):
    from tachyonpulse.analysis.pipeline import analyze
    from tachyonpulse.models.profile import ProfileSnapshot

    stacks = parse_folded_stacks("tid:1;<task>:T:0;h.py:run_asgi:1;app.py:block:32 30\n")
    snap = ProfileSnapshot(profile_id="prof_000000000000", session_id="sess_000000000000", sequence=1,
                           provider="tachyon", mode="async", duration_seconds=1, requested_sampling_rate_hz=1000,
                           effective_sampling_rate_hz=measured, total_samples=30, captured_at="t", stacks=stacks)
    payload, alerts = analyze(snap, 20)
    assert [(a.rate_basis, a.estimated_observed_ms) for a in alerts] == [(basis, ms)]
    assert payload["effective_sampling_rate_hz"] == measured


def test_async_and_thread_summaries(real_async_text, real_threads_text):
    tasks = summarize_tasks(parse_folded_stacks(real_async_text))
    assert tasks["available"] and tasks["tasks"] and tasks["tree"]["value"] == tasks["total_samples"]
    threads = summarize_threads(parse_folded_stacks(real_threads_text))
    assert threads["thread_count"] >= 1
    assert summarize_tasks([StackRecord(frames=["a"], samples=1)])["available"] is False
