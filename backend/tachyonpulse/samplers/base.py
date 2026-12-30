from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from ..models.profile import CaptureMode, StackRecord


@dataclass
class CaptureConfig:
    pid: int | None
    mode: CaptureMode
    duration_seconds: int
    rate_hz: int
    scenario: str = "baseline"  # demo provider only
    sequence: int = 0


@dataclass
class CaptureResult:
    provider: str
    stacks: list[StackRecord]
    started_at: str
    ended_at: str
    elapsed_seconds: float
    measurement: Literal["wall", "cpu"] = "wall"
    runtime: str | None = None
    synthetic: bool = False
    status: Literal["complete", "partial", "empty"] = "complete"
    diagnostics: list[str] = field(default_factory=list)
    effective_rate_hz: float | None = None  # measured by the sampler; None when it did not report one
    thread_stacks: list[StackRecord] | None = None  # `combined` mode: every thread, same ticks as `stacks`


class Sampler(Protocol):
    name: str

    async def capture(self, config: CaptureConfig) -> CaptureResult: ...


def measurement_for(mode: CaptureMode) -> Literal["wall", "cpu"]:
    return "cpu" if mode == "cpu" else "wall"
