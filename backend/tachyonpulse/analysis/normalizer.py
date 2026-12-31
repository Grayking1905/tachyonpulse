"""Parse Tachyon `--collapsed` output into canonical root-to-leaf stack records.

Verified against CPython 3.15.0a6 output. A line looks like:

    tid:2492;<task>:Task-60:0;app.py:block:32;... 51

* `tid:N`            thread marker (stored in StackRecord.thread_id, not a frame)
* `<task>:Name:N`    async task marker (stored in StackRecord.task, frame label `<task>`)
* `file.py:func:N`   Python frame, canonical label `func (file.py:N)`
* `<native>`, `<GC>` artificial frames, kept as-is

Malformed rows raise ParseError with a line number; nothing is silently dropped.
"""
from __future__ import annotations

import re
from collections import defaultdict

from ..models.profile import StackRecord

MAX_INPUT_BYTES = 20 * 1024 * 1024
MAX_LINE_CHARS = 200_000
MAX_DEPTH = 2000
MAX_COUNT = 10**12
TASK_LABEL = "<task>"

_LABEL_RE = re.compile(r"^(?P<name>.*) \((?P<loc>[^()]*)\)$")


class ParseError(ValueError):
    pass


def split_label(label: str) -> tuple[str, str | None]:
    """Split 'func (file.py:12)' into ('func', 'file.py:12')."""
    m = _LABEL_RE.match(label)
    return (m.group("name"), m.group("loc")) if m else (label, None)


def _frame_label(token: str) -> str:
    if token.startswith("<") and ":" not in token:
        return token  # <native>, <GC>
    head, sep, line = token.rpartition(":")
    if sep and line.isdigit() and ":" in head:
        filename, _, func = head.partition(":")
        return f"{func} ({filename}:{line})"
    return token


def parse_folded_stacks(text: str) -> list[StackRecord]:
    if len(text.encode("utf-8", errors="ignore")) > MAX_INPUT_BYTES:
        raise ParseError("profile exceeds maximum input size")

    merged: dict[tuple, int] = defaultdict(int)
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if len(line) > MAX_LINE_CHARS:
            raise ParseError(f"line {number}: exceeds maximum length")
        path, _, count_text = line.rpartition(" ")
        # isascii(): str.isdigit() also accepts superscripts such as "²", which int() rejects.
        if not path or not (count_text.isascii() and count_text.isdigit()):
            raise ParseError(f"line {number}: expected '<stack> <count>'")
        count = int(count_text)
        if count > MAX_COUNT:
            raise ParseError(f"line {number}: count out of range")

        thread_id: str | None = None
        task: str | None = None
        frames: list[str] = []
        for token in path.split(";"):
            if not token:
                raise ParseError(f"line {number}: empty frame")
            if token.startswith("tid:"):
                thread_id = token[4:] or None
            elif token.startswith("<task>:"):
                if task is None:
                    parts = token.split(":")
                    task = parts[1] if len(parts) > 1 else None
                frames.append(TASK_LABEL)
            else:
                frames.append(_frame_label(token))
        if not frames:
            raise ParseError(f"line {number}: no frames")
        if len(frames) > MAX_DEPTH:
            raise ParseError(f"line {number}: stack deeper than {MAX_DEPTH}")
        merged[(thread_id, task, tuple(frames))] += count

    return [
        StackRecord(frames=list(frames), samples=samples, thread_id=thread_id, task=task)
        for (thread_id, task, frames), samples in merged.items()
    ]


def to_folded(stacks: list[StackRecord]) -> str:
    """Write stacks back in Tachyon's collapsed format; parse_folded_stacks(to_folded(s)) == s."""
    lines = []
    for rec in sorted(stacks, key=lambda r: -r.samples):
        parts = [f"tid:{rec.thread_id}"] if rec.thread_id else []
        task_written = False
        for label in rec.frames:
            if label == TASK_LABEL:
                parts.append(f"<task>:{rec.task if rec.task and not task_written else 'task'}:0")
                task_written = True
                continue
            name, loc = split_label(label)
            if loc and ":" in loc:
                filename, _, line = loc.rpartition(":")
                parts.append(f"{filename}:{name}:{line}" if line.isdigit() else label)
            else:
                parts.append(label)
        lines.append(f"{';'.join(parts)} {rec.samples}")
    return "\n".join(lines) + ("\n" if lines else "")


def aggregate_by_frames(stacks: list[StackRecord]) -> dict[tuple[str, ...], int]:
    """Merge records that share a call path, ignoring thread and task identity."""
    out: dict[tuple[str, ...], int] = defaultdict(int)
    for s in stacks:
        out[tuple(s.frames)] += s.samples
    return dict(out)


def total_samples(stacks: list[StackRecord]) -> int:
    return sum(s.samples for s in stacks)
