from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class Alert(BaseModel):
    type: Literal["potential_blocker", "hung_process"] = "potential_blocker"
    source: str = "external_sampling"
    kind: str | None = None  # e.g. sync_sleep, sync_json, sync_io, hot_leaf
    severity: Literal["info", "warning", "critical"] = "warning"
    confidence: Literal["low", "medium", "high"] = "low"
    stack: list[str]
    observed_samples: int
    threshold_ms: float
    estimated_observed_ms: float | None = None
    rate_basis: str | None = None
    contiguous_duration_proven: bool = False
    evidence: str
    limitations: str = (
        "Cumulative sample evidence within one capture window; "
        "not a measured contiguous execution span."
    )
