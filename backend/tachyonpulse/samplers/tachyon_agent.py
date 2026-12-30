"""PID attachment engine. Runs on CPython 3.15+ and uses the Tachyon API directly.

The control plane starts this file as a script with the sampler interpreter, so it imports only the
standard library and `profiling.sampling` (never `tachyonpulse`). It reads the target from outside
through `_remote_debugging.RemoteUnwinder`, the reader that `profiling.sampling` itself uses, and never
pauses the target.

Commands (all print JSON on stdout):

  check                         interpreter version and which Tachyon features exist
  stream PID --mode M ...       sample continuously; print one JSON line per window
  dump PID                      one read of every thread's stack and every asyncio task's await chain

Modes for `stream`:
  async      running asyncio tasks (wall clock)        same reads as `attach --async-aware`
  async_all  running and waiting tasks (wall clock)    `attach --async-aware --async-mode all`
  threads    every OS thread (wall clock)              `attach --all-threads --mode wall`
  cpu        every OS thread, on-CPU samples only      `attach --all-threads --mode cpu`
  combined   running tasks AND every thread, read in the same tick, so the await chains and the
             thread stacks describe the same moments. `attach` cannot do this in one run.

Exit codes: 0 done, 2 cannot attach (message on stderr), 3 target exited.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone

try:
    import _remote_debugging as rd
    from profiling.sampling.collector import extract_lineno
    from profiling.sampling.constants import PROFILING_MODE_CPU, PROFILING_MODE_WALL
    from profiling.sampling.sample import SampleProfiler
    from profiling.sampling.stack_collector import CollapsedStackCollector
except ImportError as exc:  # not CPython 3.15+
    if __name__ == "__main__" and sys.argv[1:2] != ["check"]:
        print(f"profiling.sampling is unavailable: {exc}", file=sys.stderr)
        sys.exit(2)
    rd = None

MODES = ("async", "async_all", "threads", "cpu", "combined")
STATUS_FLAGS = ("HAS_GIL", "ON_CPU", "GIL_REQUESTED", "HAS_EXCEPTION", "UNKNOWN")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _fail(message: str, code: int = 2) -> None:
    print(message, file=sys.stderr)
    sys.exit(code)


def _unwinder(pid: int, all_threads: bool, cpu: bool):
    """Build the reader exactly as `profiling.sampling` does (free-threaded builds included)."""
    try:
        profiler = SampleProfiler(pid, 1000, all_threads, mode=PROFILING_MODE_CPU if cpu else PROFILING_MODE_WALL,
                                  native=False, gc=True)
    except SystemExit as exc:  # SampleProfiler turns RuntimeError into SystemExit
        _fail(f"Cannot attach to {pid}: {exc}")
    except ProcessLookupError:
        _fail(f"No such process {pid}", 3)
    except (PermissionError, OSError) as exc:
        _fail(f"Permission denied attaching to {pid}: {exc}")
    return profiler.unwinder


def folded(collector: CollapsedStackCollector) -> str:
    """Same text as CollapsedStackCollector.export(), returned instead of written to a file."""
    lines = []
    for (call_tree, thread_id), count in collector.stack_counter.items():
        parts = [f"tid:{thread_id}"]
        for file, line, func in call_tree:
            parts.append(func if file == "~" and line == 0 else f"{os.path.basename(file)}:{func}:{line}")
        lines.append((";".join(parts), count))
    lines.sort(key=lambda x: (-x[1], x[0]))
    return "".join(f"{stack} {count}\n" for stack, count in lines)


def stream(pid: int, mode: str, rate: int, window: float, duration: float | None, max_bytes: int) -> None:
    unwinder = _unwinder(pid, all_threads=mode in ("threads", "cpu", "combined"), cpu=mode == "cpu")
    if mode == "async_all":
        reads = [unwinder.get_all_awaited_by]
    elif mode in ("async", "combined"):
        reads = [unwinder.get_async_stack_trace]
    else:
        reads = [unwinder.get_stack_trace]
    if mode == "combined":
        reads.append(unwinder.get_stack_trace)
    _emit({"type": "started", "pid": pid, "mode": mode, "rate_hz": rate, "python": sys.version.split()[0]})

    interval = 1.0 / rate
    collectors = [CollapsedStackCollector(int(interval * 1e6)) for _ in reads]
    seq = ticks = failed = 0
    start = next_time = window_start = time.perf_counter()
    started_at = _now()

    def flush(now: float) -> None:
        nonlocal seq, ticks, failed, window_start, started_at, collectors
        seq += 1
        elapsed = now - window_start
        texts = [folded(c) for c in collectors]
        msg = {"type": "window", "seq": seq, "started_at": started_at, "ended_at": _now(),
               "elapsed": round(elapsed, 4), "ticks": ticks, "failed": failed,
               "expected": int(elapsed * rate)}
        if sum(len(t) for t in texts) > max_bytes:
            msg["oversized"] = True
        else:
            msg["stacks"] = texts[0]
            msg["thread_stacks"] = texts[1] if len(texts) > 1 else None
        _emit(msg)
        collectors = [CollapsedStackCollector(int(interval * 1e6)) for _ in reads]
        ticks = failed = 0
        window_start, started_at = now, _now()

    # Same pacing as SampleProfiler.sample: sleep most of the gap, then read.
    while True:
        now = time.perf_counter()
        if duration is not None and now - start >= duration:
            flush(now)
            _emit({"type": "end", "reason": "duration"})
            return
        if now - window_start >= window:
            flush(now)
        if next_time > now:
            gap = (next_time - now) * 0.9
            if gap > 0.0001:
                time.sleep(gap)
            continue
        try:
            results = [read() for read in reads]  # one tick: all reads back to back
            for collector, frames in zip(collectors, results):
                collector.collect(frames)
            ticks += 1
        except ProcessLookupError:
            flush(time.perf_counter())
            _emit({"type": "end", "reason": "exited"})
            sys.exit(3)
        except (RuntimeError, UnicodeDecodeError, MemoryError, OSError):
            failed += 1
        next_time += interval


def _frame(f) -> dict:
    return {"func": f.funcname, "file": f.filename, "line": extract_lineno(f.location)}


def _flags(status: int) -> list[str]:
    return [name for name in STATUS_FLAGS if status & getattr(rd, f"THREAD_STATUS_{name}", 0)]


def dump(pid: int) -> dict:
    unwinder = _unwinder(pid, all_threads=True, cpu=False)
    result = {"pid": pid, "captured_at": _now(), "python": sys.version.split()[0], "threads": [], "tasks": [],
              "errors": []}
    try:
        for interp in unwinder.get_stack_trace():
            for thread in interp.threads:
                result["threads"].append({"interpreter_id": interp.interpreter_id, "thread_id": thread.thread_id,
                                          "status": _flags(thread.status),
                                          "frames": [_frame(f) for f in thread.frame_info]})  # leaf first
    except ProcessLookupError:
        _fail(f"Process {pid} exited", 3)
    except (RuntimeError, OSError) as exc:
        result["errors"].append(f"threads: {type(exc).__name__}: {exc}")
    try:
        for awaited in unwinder.get_all_awaited_by():
            for task in awaited.awaited_by:
                result["tasks"].append({
                    "thread_id": awaited.thread_id, "task_id": task.task_id, "name": str(task.task_name),
                    "coroutine_stack": [[_frame(f) for f in coro.call_stack] for coro in task.coroutine_stack],
                    "awaited_by": [{"task_id": coro.task_name, "frames": [_frame(f) for f in coro.call_stack]}
                                   for coro in task.awaited_by]})
    except ProcessLookupError:
        _fail(f"Process {pid} exited", 3)
    except (RuntimeError, OSError) as exc:  # e.g. asyncio never imported in the target
        result["errors"].append(f"tasks: {type(exc).__name__}: {exc}")
    return result


def check() -> dict:
    info = {"python": sys.version.split()[0], "remote_debugging": rd is not None, "modes": list(MODES)}
    if rd is not None:
        from profiling.sampling import cli  # 3.15.0a6 has run/attach/replay; 3.15.0 adds dump
        with open(cli.__file__, encoding="utf-8") as fh:
            source = fh.read()
        info["dump_subcommand"] = '"dump"' in source or "'dump'" in source
    return info


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    s = sub.add_parser("stream")
    s.add_argument("pid", type=int)
    s.add_argument("--mode", choices=MODES, default="async")
    s.add_argument("--rate", type=int, default=1000)
    s.add_argument("--window", type=float, default=2.0)
    s.add_argument("--duration", type=float, default=None, help="Stop after N seconds (default: until killed)")
    s.add_argument("--max-bytes", type=int, default=20 * 1024 * 1024)
    d = sub.add_parser("dump")
    d.add_argument("pid", type=int)
    args = parser.parse_args(argv)
    if args.command == "check":
        _emit(check())
    elif args.command == "dump":
        _emit(dump(args.pid))
    else:
        if not 1 <= args.rate <= 20_000 or args.window <= 0:
            parser.error("rate must be 1-20000 Hz and window > 0")
        stream(args.pid, args.mode, args.rate, args.window, args.duration, args.max_bytes)


if __name__ == "__main__":
    main()
