"""Verify the sampler interpreter (CPython 3.15+ with `profiling.sampling`)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from ..errors import AppError
from .process_manager import python_version_of


@dataclass
class SamplerRuntime:
    executable: str
    version: str | None
    has_profiling_sampling: bool
    supports_dump_subcommand: bool
    detail: str | None = None

    @property
    def ready(self) -> bool:
        return self.has_profiling_sampling

    def to_dict(self) -> dict:
        return self.__dict__ | {"ready": self.ready}


_cache: dict[str, SamplerRuntime] = {}


async def _run(*cmd: str, timeout: float = 10) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return 1, "timeout"
    return proc.returncode or 0, out.decode(errors="replace")


async def inspect_sampler(executable: str, refresh: bool = False) -> SamplerRuntime:
    if not refresh and executable in _cache:
        return _cache[executable]
    version = await asyncio.to_thread(python_version_of, executable)
    code, out = await _run(executable, "-m", "profiling.sampling", "--help")
    has_sampling = code == 0 and "attach" in out
    # CPython 3.15.0a6 offers run/attach/replay only; the guide's `dump` may not exist.
    supports_dump = has_sampling and " dump" in out.replace("{", " ").replace(",", " ")
    detail = None if has_sampling else "profiling.sampling is unavailable (needs CPython 3.15+)"
    runtime = SamplerRuntime(executable, version, has_sampling, supports_dump, detail)
    _cache[executable] = runtime
    return runtime


async def require_sampler(executable: str) -> SamplerRuntime:
    runtime = await inspect_sampler(executable)
    if not runtime.ready:
        raise AppError("SAMPLER_UNAVAILABLE", runtime.detail or "Sampler unavailable", 503)
    return runtime
