"""Live traffic polling survives Windows file locks while the worker replaces its files."""
from pathlib import Path

from tachyonpulse.monitoring import traffic


def test_status_being_replaced_reads_as_not_ready(tmp_path, monkeypatch):
    status = tmp_path / "status.json"
    status.write_text('{"state": "running"}')
    assert traffic._read_status(status) == {"state": "running"}
    assert traffic._read_status(tmp_path / "missing.json") == {}

    def locked(self):
        raise PermissionError("in use by another process")

    monkeypatch.setattr(Path, "read_bytes", locked)
    assert traffic._read_status(status) == {}


def test_remove_ignores_a_locked_file(tmp_path, monkeypatch):
    window = tmp_path / "window-0001.json"
    window.write_text("{}")

    def locked(self, missing_ok=False):
        raise PermissionError("in use by another process")

    monkeypatch.setattr(Path, "unlink", locked)
    traffic._remove(window)  # no exception
    assert window.exists()