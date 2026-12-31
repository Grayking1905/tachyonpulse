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


def load_env_file(path: Path | None = None) -> list[str]:
    """Copy TACHYONPULSE_* lines from a `.env` file into os.environ. Variables already set in the shell win.

    Only this app's own keys are read, so a stray PYTHONPATH or PATH line cannot change how Python starts.
    Format: KEY=VALUE per line, `#` comments, optional `export ` prefix and matching quotes. Returns keys set.
    """
    if path is None:
        raw = os.environ.get("TACHYONPULSE_ENV_FILE", "").strip()
        path = Path(raw) if raw else REPO_ROOT / ".env"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    loaded = []
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key.startswith("TACHYONPULSE_") and key.isidentifier() and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def _env_origins() -> tuple[str, ...]:
    """TACHYONPULSE_CORS_ORIGINS: comma-separated dashboard origins, e.g. a `vite preview` on another port."""
    raw = os.environ.get("TACHYONPULSE_CORS_ORIGINS", "")
    return tuple(o.strip().rstrip("/") for o in raw.split(",") if o.strip())


def _env_int(name: str, default: int, low: int | None = None, high: int | None = None) -> int:
    """Read TACHYONPULSE_<name> as a whole number. A bad value stops startup with a message naming the variable."""
    raw = os.environ.get(f"TACHYONPULSE_{name}", "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"TACHYONPULSE_{name} must be a whole number, got {raw!r}") from None
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"TACHYONPULSE_{name} must be between {low} and {high}, got {value}")
    return value


def _default_ui_dir() -> Path | None:
    """The built dashboard (`npm run build`), if present. The API serves it so no Vite server is needed."""
    raw = os.environ.get("TACHYONPULSE_UI_DIR", "").strip()
    if raw.lower() in {"off", "none", "0"}:
        return None
    path = Path(raw) if raw else REPO_ROOT / "frontend" / "dist"
    return path if (path / "index.html").is_file() else None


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
    # Built dashboard served at "/". None = API only (use the Vite dev server).
    ui_dir: Path | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        load_env_file()
        data_dir = os.environ.get("TACHYONPULSE_DATA_DIR")
        return cls(
            host=os.environ.get("TACHYONPULSE_HOST", "").strip() or "127.0.0.1",
            port=_env_int("PORT", 8000, 1, 65535),
            data_dir=Path(data_dir) if data_dir else REPO_ROOT / "data",
            tachyon_python=os.environ.get("TACHYONPULSE_TACHYON_PYTHON") or _default_tachyon_python(),
            token=os.environ.get("TACHYONPULSE_TOKEN") or None,
            max_concurrent_captures=_env_int("MAX_CONCURRENT_CAPTURES", 2, 1, 16),
            # A session request is capped at 3600 s by its own model, so a higher value would do nothing.
            max_session_seconds=_env_int("MAX_SESSION_SECONDS", 3600, 2, 3600),
            max_artifact_bytes=_env_int("MAX_ARTIFACT_MB", 20, 1, 1024) * 1024 * 1024,
            max_dumps=_env_int("MAX_DUMPS", 100, 1, 10000),
            client_queue_size=_env_int("CLIENT_QUEUE_SIZE", 8, 1, 1024),
            retention_days=_env_int("RETENTION_DAYS", 0, 0, 3650),
            cors_origins=_env_origins() or cls.cors_origins,
            ui_dir=_default_ui_dir(),
        )
