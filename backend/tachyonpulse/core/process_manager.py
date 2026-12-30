"""Process discovery, identity and authorization checks (psutil)."""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
from dataclasses import asdict, dataclass

import psutil

from ..config import Settings, interpreter_env
from ..errors import AppError

_PY_NAME = re.compile(r"^(python|pypy)[\d.]*(w)?(\.exe)?$", re.IGNORECASE)
_VERSION = re.compile(r"Python (\d+)\.(\d+)\.(\d+)")
_version_cache: dict[str, str | None] = {}


@dataclass
class TargetInfo:
    pid: int
    create_time: float
    name: str
    exe: str | None
    cmdline: str
    username: str | None
    python_version: str | None = None
    compatible: bool | None = None  # None = could not be established
    likely_launcher: bool = False
    note: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def identity(self) -> str:
        return f"{self.pid}:{self.create_time:.3f}"


def _is_python(proc: psutil.Process) -> bool:
    try:
        return bool(_PY_NAME.match(proc.name()))
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def _snapshot(proc: psutil.Process) -> TargetInfo:
    with proc.oneshot():
        try:
            cmd = " ".join(proc.cmdline())
        except (psutil.AccessDenied, psutil.ZombieProcess):
            cmd = ""
        try:
            exe = proc.exe() or None
        except (psutil.AccessDenied, psutil.ZombieProcess):
            exe = None
        try:
            user = proc.username()
        except (psutil.AccessDenied, KeyError):
            user = None
        return TargetInfo(pid=proc.pid, create_time=proc.create_time(), name=proc.name(), exe=exe,
                          cmdline=cmd[:160], username=user)


def _current_user() -> str | None:
    try:
        return psutil.Process().username()
    except (psutil.AccessDenied, KeyError):
        return None


def _is_launcher(proc: psutil.Process) -> bool:
    """Windows venv redirectors spawn a child interpreter with the same command line."""
    try:
        cmd = proc.cmdline()
        return any(_is_python(c) and c.cmdline() == cmd for c in proc.children())
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def python_version_of(exe: str | None) -> str | None:
    if not exe:
        return None
    if exe in _version_cache:
        return _version_cache[exe]
    version = None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5,
                             env=interpreter_env())
        m = _VERSION.search(out.stdout + out.stderr)
        version = ".".join(m.groups()) if m else None
    except (OSError, subprocess.TimeoutExpired):
        version = None
    _version_cache[exe] = version
    return version


def _minor(version: str | None) -> tuple[int, int] | None:
    if not version:
        return None
    major, minor, *_ = version.split(".")
    return int(major), int(minor)


def authorize(info: TargetInfo, settings: Settings) -> None:
    if info.pid == os.getpid():
        raise AppError("INVALID_REQUEST", "Refusing to profile the control plane itself", 422)
    me = _current_user()
    if not settings.allow_other_users and (info.username is None or info.username != me):
        raise AppError("ATTACH_DENIED", "Target is not owned by the current user", 403)


def describe(proc: psutil.Process, settings: Settings, tachyon_version: str | None) -> TargetInfo:
    info = _snapshot(proc)
    info.python_version = python_version_of(info.exe)
    info.likely_launcher = _is_launcher(proc)
    mine, theirs = _minor(tachyon_version), _minor(info.python_version)
    if mine and theirs:
        info.compatible = mine == theirs
        if not info.compatible:
            info.note = f"Runtime {info.python_version} does not match sampler {tachyon_version}"
    if info.likely_launcher:
        info.note = "Launcher process; attach to its child interpreter instead"
        info.compatible = False
    return info


def _list_sync(settings: Settings, tachyon_version: str | None) -> list[dict]:
    me = _current_user()
    out: list[dict] = []
    for proc in psutil.process_iter():
        try:
            if proc.pid == os.getpid() or not _is_python(proc):
                continue
            info = describe(proc, settings, tachyon_version)
            if not settings.allow_other_users and info.username != me:
                continue  # not authorized: do not list
            out.append(info.to_dict())
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    out.sort(key=lambda d: d["pid"])
    return out


async def list_python_processes(settings: Settings, tachyon_version: str | None) -> list[dict]:
    return await asyncio.to_thread(_list_sync, settings, tachyon_version)


def _resolve_sync(pid: int, create_time: float | None, settings: Settings,
                  tachyon_version: str | None) -> TargetInfo:
    try:
        proc = psutil.Process(pid)
        info = describe(proc, settings, tachyon_version)
    except psutil.NoSuchProcess:
        raise AppError("TARGET_NOT_FOUND", f"No process with PID {pid}", 404) from None
    except psutil.AccessDenied:
        raise AppError("ATTACH_DENIED", "Process inspection permission denied", 403) from None
    if create_time is not None and abs(info.create_time - create_time) > 0.01:
        raise AppError("TARGET_IDENTITY_CHANGED", "PID now belongs to a different process", 409)
    authorize(info, settings)
    if not _PY_NAME.match(info.name):
        raise AppError("INCOMPATIBLE_RUNTIME", "Target does not look like a CPython process", 422)
    return info


async def resolve_target(pid: int, create_time: float | None, settings: Settings,
                         tachyon_version: str | None) -> TargetInfo:
    return await asyncio.to_thread(_resolve_sync, pid, create_time, settings, tachyon_version)


def still_same_process(info: TargetInfo) -> bool:
    try:
        return abs(psutil.Process(info.pid).create_time() - info.create_time) < 0.01
    except psutil.NoSuchProcess:
        return False
