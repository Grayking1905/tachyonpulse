"""Deterministic SYNTHETIC sampler. Never used as a fallback for real attach failures.

Emits stacks shaped like real Tachyon output from the demo target so the UI,
differential view and blocker detector can be demonstrated without a target.
"""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timezone

from ..models.profile import StackRecord
from .base import CaptureConfig, CaptureResult, measurement_for

_ASGI = ["run_asgi (h11_impl.py:415)", "__call__ (proxy_headers.py:63)", "__call__ (applications.py:96)",
         "__call__ (errors.py:164)", "__call__ (exceptions.py:63)", "app (routing.py:704)",
         "handle (routing.py:289)", "app (routing.py:65)"]
_APP = "app (routing.py:62)"
_LOOP = ["<frozen runpy>:_run_module_as_main", "main (main.py:468)", "run (server.py:86)",
         "run_until_complete (base_events.py:706)", "run_forever (base_events.py:677)",
         "_run_once (base_events.py:2060)"]
_JSON = ["json_endpoint (app.py:50)", "process_request (app.py:46)", "parse_payload (app.py:42)",
         "loads (__init__.py:351)", "decode (decoder.py:345)", "raw_decode (decoder.py:361)"]


def _task(n: int, *tail: str) -> tuple[str, ...]:
    return ("<task>", *_ASGI, _APP, *tail)


# (frames builder, base weight per request-mix) per scenario and mode
def _async_templates(scenario: str) -> list[tuple[tuple[str, ...], float]]:
    regressed = scenario == "regressed"
    return [
        (_task(0, "block (app.py:32)"), 24 if regressed else 0),
        (_task(0, *_JSON), 46 if regressed else 22),
        (_task(0, "fast (app.py:26)", "sleep (tasks.py:702)"), 4),
        (_task(0, "cpu (app.py:37)", "<genexpr> (app.py:38)"), 8 if regressed else 10),
        (_task(0, "emit (__init__.py:1151)"), 5),
        (_task(0, "health (app.py:21)"), 2),
    ]


def _thread_templates(scenario: str, mode: str) -> list[tuple[str, tuple[str, ...], float]]:
    regressed = scenario == "regressed"
    main_idle = ("<frozen runpy>:_run_module_as_main", "run_forever (base_events.py:677)",
                 "_run_once (base_events.py:2060)", "select (selectors.py:314)")
    main_json = (*_LOOP, "run_asgi (h11_impl.py:415)", *_JSON)
    worker = ("_bootstrap (threading.py:1014)", "run (threading.py:995)", "_worker (thread.py:93)",
              "sleep (time.py:0)")
    idle_weight = 0 if mode == "cpu" else 50
    return [
        ("100", main_idle, idle_weight),
        ("100", main_json, 40 if regressed else 18),
        ("100", (*_LOOP, "block (app.py:32)"), 20 if regressed else 0),
        ("200", worker, 0 if mode == "cpu" else 30),
        ("100", (*_LOOP, "cpu (app.py:37)", "<genexpr> (app.py:38)"), 10),
    ]


class DemoSampler:
    name = "demo"

    def __init__(self, *, simulate_wait: bool = True):
        self.simulate_wait = simulate_wait

    async def capture(self, config: CaptureConfig) -> CaptureResult:
        started = datetime.now(timezone.utc)
        if self.simulate_wait:
            await asyncio.sleep(config.duration_seconds)
        rng = random.Random(f"{config.scenario}:{config.sequence}")
        budget = config.duration_seconds * config.rate_hz
        stacks: list[StackRecord] = []
        if config.mode in ("async", "async_all"):
            templates = [(None, f, w) for f, w in _async_templates(config.scenario)]
        else:
            templates = [(t, f, w) for t, f, w in _thread_templates(config.scenario, config.mode)]
        weights = [max(w, 0) for _, _, w in templates]
        total_w = sum(weights) or 1
        task_n = 0
        for (tid, frames, _), w in zip(templates, weights):
            if w == 0:
                continue
            samples = max(1, int(budget * 0.75 * w / total_w * rng.uniform(0.9, 1.1)))
            task = None
            if tid is None:
                task_n += 1
                task, tid = f"Task-{rng.randint(10, 99)}", "100"
            stacks.append(StackRecord(frames=list(frames), samples=samples, thread_id=tid, task=task))
        return CaptureResult(
            provider=self.name, stacks=stacks, started_at=started.isoformat(),
            ended_at=datetime.now(timezone.utc).isoformat(), elapsed_seconds=float(config.duration_seconds),
            measurement=measurement_for(config.mode), runtime="synthetic", synthetic=True,
            diagnostics=["SYNTHETIC DATA: generated locally, not captured from a process."])
