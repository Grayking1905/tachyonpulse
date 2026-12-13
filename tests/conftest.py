from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tachyonpulse.api import create_app
from tachyonpulse.config import REPO_ROOT, Settings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def real_async_text() -> str:
    return (FIXTURES / "real_async.collapsed.txt").read_text(encoding="utf-8")


@pytest.fixture
def real_threads_text() -> str:
    return (FIXTURES / "real_threads.collapsed.txt").read_text(encoding="utf-8")


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    with TestClient(create_app(settings)) as c:
        yield c


def tachyon_python() -> str | None:
    for rel in ("Scripts/python.exe", "bin/python"):
        p = REPO_ROOT / ".venv" / rel
        if p.exists():
            return str(p)
    return None
