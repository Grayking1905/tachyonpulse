import pytest

from tachyonpulse.analysis.normalizer import (
    ParseError, aggregate_by_frames, parse_folded_stacks, split_label, total_samples)


def test_parses_real_tachyon_async_output(real_async_text):
    stacks = parse_folded_stacks(real_async_text)
    assert stacks and total_samples(stacks) > 0
    rec = stacks[0]
    assert rec.thread_id and rec.task and rec.task.startswith("Task-")
    assert "<task>" in rec.frames          # marker kept as a generic frame
    assert not any(f.startswith("tid:") for f in rec.frames)
    assert any("block (app.py:" in f for r in stacks for f in r.frames)


def test_task_names_do_not_affect_path_identity(real_async_text):
    stacks = parse_folded_stacks(real_async_text)
    merged = aggregate_by_frames(stacks)
    assert len(merged) < len(stacks)       # per-task records collapse into shared paths
    assert sum(merged.values()) == total_samples(stacks)


def test_duplicate_paths_merge():
    stacks = parse_folded_stacks("tid:1;a.py:f:1;a.py:g:2 3\ntid:1;a.py:f:1;a.py:g:2 4\n")
    assert len(stacks) == 1 and stacks[0].samples == 7
    assert stacks[0].frames == ["f (a.py:1)", "g (a.py:2)"]


@pytest.mark.parametrize("bad", ["a.py:f:1", "a.py:f:1 x", "a.py:f:1 -3", ";;; 3", "a.py:f:1;;b.py:g:2 4", " 4"])
def test_malformed_rows_raise_not_skip(bad):
    with pytest.raises(ParseError):
        parse_folded_stacks(bad)


def test_limits():
    with pytest.raises(ParseError):
        parse_folded_stacks(";".join(f"a.py:f{i}:1" for i in range(2500)) + " 1")
    with pytest.raises(ParseError):
        parse_folded_stacks("a.py:f:1 " + "9" * 20)


def test_split_label():
    assert split_label("loads (__init__.py:351)") == ("loads", "__init__.py:351")
    assert split_label("<native>") == ("<native>", None)
    assert split_label("<lambda> (a.py:3)") == ("<lambda>", "a.py:3")
