"""Bounded artifact files under data/. Generated IDs only; no caller-supplied paths."""
from __future__ import annotations

import gzip
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from ..models.profile import ProfileSnapshot

_ID_RE = re.compile(r"^[a-z]+_[0-9a-f]{12}$")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def valid_id(value: str) -> bool:
    return bool(_ID_RE.match(value))


class ProfileStore:
    def __init__(self, root: Path, max_bytes: int):
        self.root = root
        self.max_bytes = max_bytes
        for sub in ("profiles", "dumps", "reports"):
            (root / sub).mkdir(parents=True, exist_ok=True)

    def _path(self, kind: str, ident: str, suffix: str) -> Path:
        if not valid_id(ident):
            raise ValueError("invalid artifact id")
        return self.root / kind / f"{ident}{suffix}"

    def _atomic_write(self, path: Path, data: bytes) -> None:
        if len(data) > self.max_bytes:
            raise ValueError("artifact exceeds size cap")
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def save_profile(self, snap: ProfileSnapshot) -> str:
        path = self._path("profiles", snap.profile_id, ".json.gz")
        self._atomic_write(path, gzip.compress(snap.model_dump_json().encode()))
        return f"profiles/{path.name}"

    def load_profile(self, profile_id: str) -> ProfileSnapshot | None:
        path = self._path("profiles", profile_id, ".json.gz")
        if not path.exists():
            return None
        return ProfileSnapshot.model_validate(json.loads(gzip.decompress(path.read_bytes())))

    def delete_profile(self, profile_id: str) -> None:
        self._path("profiles", profile_id, ".json.gz").unlink(missing_ok=True)

    def save_dump(self, dump_id: str, text: str) -> str:
        path = self._path("dumps", dump_id, ".txt")
        self._atomic_write(path, text.encode())
        return f"dumps/{path.name}"

    def load_dump(self, dump_id: str) -> str | None:
        path = self._path("dumps", dump_id, ".txt")
        return path.read_text(encoding="utf-8") if path.exists() else None

    def delete_dump(self, dump_id: str) -> None:
        self._path("dumps", dump_id, ".txt").unlink(missing_ok=True)

    def save_report(self, report_id: str, data: bytes, suffix: str) -> str:
        path = self._path("reports", report_id, suffix)
        self._atomic_write(path, data)
        return f"reports/{path.name}"

    def report_path(self, report_id: str, suffix: str) -> Path:
        return self._path("reports", report_id, suffix)

    def delete_report(self, report_id: str) -> None:
        for suffix in (".html", ".json"):
            self._path("reports", report_id, suffix).unlink(missing_ok=True)
