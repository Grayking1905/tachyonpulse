from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .profile import CaptureMode

_RATE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(hz|khz|k)?\s*$", re.IGNORECASE)
MIN_RATE_HZ = 100
MAX_RATE_HZ = 5000


def parse_rate(value: int | str) -> int:
    """Normalize '1khz', '500hz', '2k' or 1000 into integer Hz."""
    if isinstance(value, int):
        hz = value
    else:
        match = _RATE_RE.match(value)
        if not match:
            raise ValueError("sampling_rate must look like 1000, 500hz or 1khz")
        number, unit = float(match.group(1)), (match.group(2) or "hz").lower()
        hz = int(round(number * (1000 if unit in ("khz", "k") else 1)))
    if not MIN_RATE_HZ <= hz <= MAX_RATE_HZ:
        raise ValueError(f"sampling_rate must be between {MIN_RATE_HZ} and {MAX_RATE_HZ} Hz")
    return hz


class SessionCreate(BaseModel):
    pid: int | None = Field(default=None, gt=0)
    target_create_time: float | None = None
    provider: Literal["tachyon", "demo"] = "tachyon"
    mode: CaptureMode = "async"
    duration_seconds: int = Field(default=2, ge=1, le=60)
    sampling_rate: int | str = "1khz"
    blocker_threshold_ms: float = Field(default=20, ge=1, le=5000)
    max_session_seconds: int = Field(default=300, ge=2, le=3600)
    scenario: Literal["baseline", "regressed"] = "baseline"  # demo provider only
    label: str | None = Field(default=None, max_length=80)
    # Required when the target's Python version cannot be established.
    confirm_unverified: bool = False

    @field_validator("sampling_rate")
    @classmethod
    def _rate(cls, v):
        parse_rate(v)
        return v

    @property
    def rate_hz(self) -> int:
        return parse_rate(self.sampling_rate)


class SessionInfo(BaseModel):
    id: str
    provider: str
    synthetic: bool
    pid: int | None
    mode: CaptureMode
    duration_seconds: int
    sampling_rate_hz: int
    blocker_threshold_ms: float
    max_session_seconds: int
    status: Literal["created", "validating", "running", "stopping", "completed", "failed"]
    failure_code: str | None = None
    failure_reason: str | None = None
    created_at: str
    started_at: str | None = None
    ended_at: str | None = None
    label: str | None = None
    scenario: str | None = None
    sequence: int = 0
