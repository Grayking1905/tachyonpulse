"""Settings read from the environment: extra dashboard origins and the clean interpreter environment."""
from tachyonpulse.config import Settings, interpreter_env


def test_cors_origins_from_env(monkeypatch):
    monkeypatch.setenv("TACHYONPULSE_CORS_ORIGINS", " http://127.0.0.1:4174/ , http://localhost:4174,")
    assert Settings.from_env().cors_origins == ("http://127.0.0.1:4174", "http://localhost:4174")
    monkeypatch.setenv("TACHYONPULSE_CORS_ORIGINS", "")
    assert Settings.from_env().cors_origins == Settings().cors_origins


def test_interpreter_env_drops_the_parents_python_home(monkeypatch):
    monkeypatch.setenv("PYTHONHOME", "C:/py314")
    monkeypatch.setenv("UV_INTERNAL__PYTHONHOME", "C:/py314")
    monkeypatch.setenv("KEEP_ME", "1")
    env = interpreter_env()
    assert "PYTHONHOME" not in env and "UV_INTERNAL__PYTHONHOME" not in env and env["KEEP_ME"] == "1"