"""Settings read from the environment: extra dashboard origins and the clean interpreter environment."""
import os

import pytest

from tachyonpulse.config import Settings, interpreter_env, load_env_file


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """A private copy of the environment with no TACHYONPULSE_* values and no repo `.env`."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("TACHYONPULSE_")}
    env["TACHYONPULSE_ENV_FILE"] = str(tmp_path / "missing.env")
    monkeypatch.setattr(os, "environ", env)


def test_env_file_is_loaded_and_the_shell_wins(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("\ufeff# comment\nexport TACHYONPULSE_MAX_DUMPS=7\nTACHYONPULSE_TOKEN=\"s3cret # kept\"\n"
                        "TACHYONPULSE_PORT=9001  # trailing note\nTACHYONPULSE_RETENTION_DAYS=30\n"
                        "PYTHONPATH=/evil\nnot a line\n", encoding="utf-8")
    os.environ["TACHYONPULSE_ENV_FILE"] = str(env_file)
    os.environ["TACHYONPULSE_RETENTION_DAYS"] = "5"  # set in the shell
    s = Settings.from_env()
    assert (s.max_dumps, s.token, s.port, s.retention_days) == (7, "s3cret # kept", 9001, 5)
    assert "PYTHONPATH" not in os.environ or os.environ["PYTHONPATH"] != "/evil"


def test_missing_env_file_is_fine(tmp_path):
    assert load_env_file(tmp_path / "nope.env") == []
    assert load_env_file(tmp_path) == []


def test_cors_origins_from_env(monkeypatch):
    monkeypatch.setenv("TACHYONPULSE_CORS_ORIGINS", " http://127.0.0.1:4174/ , http://localhost:4174,")
    assert Settings.from_env().cors_origins == ("http://127.0.0.1:4174", "http://localhost:4174")
    monkeypatch.setenv("TACHYONPULSE_CORS_ORIGINS", "")
    assert Settings.from_env().cors_origins == Settings().cors_origins


def test_limits_from_env(monkeypatch):
    for name, value in {"MAX_SESSION_SECONDS": "600", "MAX_ARTIFACT_MB": "5", "MAX_DUMPS": "7",
                        "CLIENT_QUEUE_SIZE": "32", "MAX_CONCURRENT_CAPTURES": "4", "RETENTION_DAYS": "14",
                        "HOST": "::1", "PORT": "9000"}.items():
        monkeypatch.setenv(f"TACHYONPULSE_{name}", value)
    s = Settings.from_env()
    assert (s.max_session_seconds, s.max_artifact_bytes, s.max_dumps, s.client_queue_size) == (600, 5 << 20, 7, 32)
    assert (s.max_concurrent_captures, s.retention_days, s.host, s.port) == (4, 14, "::1", 9000)


def test_defaults_when_env_is_empty(monkeypatch):
    monkeypatch.setenv("TACHYONPULSE_MAX_DUMPS", "")
    monkeypatch.setenv("TACHYONPULSE_HOST", " ")
    s = Settings.from_env()
    assert (s.max_dumps, s.host, s.max_artifact_bytes) == (100, "127.0.0.1", 20 << 20)


@pytest.mark.parametrize("name,value,message", [
    ("MAX_DUMPS", "lots", "whole number"),
    ("PORT", "70000", "between 1 and 65535"),
    ("RETENTION_DAYS", "-1", "between 0 and 3650"),
    ("MAX_SESSION_SECONDS", "7200", "between 2 and 3600"),
])
def test_bad_env_value_names_the_variable(monkeypatch, name, value, message):
    monkeypatch.setenv(f"TACHYONPULSE_{name}", value)
    with pytest.raises(ValueError, match=f"TACHYONPULSE_{name} must be .*{message}"):
        Settings.from_env()


def test_ui_dir_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TACHYONPULSE_UI_DIR", str(tmp_path))
    assert Settings.from_env().ui_dir is None  # no index.html yet
    (tmp_path / "index.html").write_text("<html></html>")
    assert Settings.from_env().ui_dir == tmp_path
    monkeypatch.setenv("TACHYONPULSE_UI_DIR", "off")
    assert Settings.from_env().ui_dir is None


def test_interpreter_env_drops_the_parents_python_home(monkeypatch):
    monkeypatch.setenv("PYTHONHOME", "C:/py314")
    monkeypatch.setenv("UV_INTERNAL__PYTHONHOME", "C:/py314")
    monkeypatch.setenv("KEEP_ME", "1")
    env = interpreter_env()
    assert "PYTHONHOME" not in env and "UV_INTERNAL__PYTHONHOME" not in env and env["KEEP_ME"] == "1"