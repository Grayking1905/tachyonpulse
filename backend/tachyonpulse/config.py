"""Runtime configuration, read from environment variables (prefix TACHYONPULSE_)."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _default_tachyon_python() -> str:
    """Interpreter used for `-m profiling.sampling` (must be CPython 3.15+)."""
    scripts = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    candidate = REPO_ROOT / ".venv" / scripts
    return str(candidate) if candidate.exists() else sys.executable


_INHERITED_PYTHON_VARS = ("PYTHONHOME", "PYTHONPATH", "UV_INTERNAL__PYTHONHOME", "__PYVENV_LAUNCHER__")


def interpreter_env() -> dict[str, str]:
    """Environment for starting a *different* Python (the 3.15 sampler, or a target).

    A uv-managed interpreter sets PYTHONHOME for itself, and a child process inherits it. A child of
    another Python version would then load this interpreter's standard library and fail at import.
    """
    return {k: v for k, v in os.environ.items() if k not in _INHERITED_PYTHON_VARS}


def _env_origins() -> tuple[str, ...]:
    """TACHYONPULSE_CORS_ORIGINS: comma-separated dashboard origins, e.g. a `vite preview` on another port."""
    raw = os.environ.get("TACHYONPULSE_CORS_ORIGINS", "")
    return tuple(o.strip().rstrip("/") for o in raw.split(",") if o.strip())


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(f"TACHYONPULSE_{name}")
    return int(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = field(default_factory=lambda: REPO_ROOT / "data")
    tachyon_python: str = field(default_factory=_default_tachyon_python)
    # Optional shared secret. When set, REST needs "Authorization: Bearer <token>"
    # and WebSockets need an {"type":"auth"} first message.
    token: str | None = None
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173")
    max_concurrent_captures: int = 2
    max_session_seconds: int = 3600
    max_artifact_bytes: int = 20 * 1024 * 1024
    max_dumps: int = 100
    client_queue_size: int = 8
    allow_other_users: bool = False
    # Delete stored data older than this many days, once at startup and then hourly. 0 = keep everything.
    retention_days: int = 0

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = os.environ.get("TACHYONPULSE_DATA_DIR")
        return cls(
            host=os.environ.get("TACHYONPULSE_HOST", "127.0.0.1"),
            port=_env_int("PORT", 8000),
            data_dir=Path(data_dir) if data_dir else REPO_ROOT / "data",
            tachyon_python=os.environ.get("TACHYONPULSE_TACHYON_PYTHON") or _default_tachyon_python(),
            token=os.environ.get("TACHYONPULSE_TOKEN") or None,
            max_concurrent_captures=_env_int("MAX_CONCURRENT_CAPTURES", 2),
            retention_days=max(0, _env_int("RETENTION_DAYS", 0)),
            cors_origins=_env_origins() or cls.cors_origins,
        )
