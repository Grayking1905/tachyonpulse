from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# combined = async running tasks and all OS threads, sampled in the same ticks.
CaptureMode = Literal["async", "async_all", "threads", "cpu", "combined"]
Provider = Literal["tachyon", "demo", "import"]


class StackRecord(BaseModel):
    """One root-to-leaf call path with an observation count (not a duration)."""

    frames: list[str]
    samples: int = Field(ge=0)
    thread_id: str | None = None
    task: str | None = None


class ProfileSnapshot(BaseModel):
    schema_version: Literal[1] = 1
    profile_id: str
    session_id: str
    sequence: int
    provider: str
    synthetic: bool = False
    pid: int | None = None
    mode: CaptureMode
    measurement: Literal["wall", "cpu"] = "wall"
    duration_seconds: float
    elapsed_seconds: float | None = None
    requested_sampling_rate_hz: int
    effective_sampling_rate_hz: float | None = None
    total_samples: int
    captured_at: str
    runtime: str | None = None
    output_format: str = "collapsed"
    count_unit: str = "samples"
    status: Literal["complete", "partial", "empty"] = "complete"
    stacks: list[StackRecord]
    # `combined` mode only: every OS thread, read in the same ticks as the async `stacks`.
    thread_stacks: list[StackRecord] | None = None
    metrics: dict | None = None
    diagnostics: list[str] = Field(default_factory=list)
    refresh_gap_seconds: float | None = None
