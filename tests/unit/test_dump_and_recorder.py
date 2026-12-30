"""Raw dump rendering from the PID attachment engine, and the recorder's route inventory."""
from fastapi import FastAPI

from tachyonpulse.monitoring.dump_manager import render_dump
from tachyonpulse.recorder import RouteRecorder

DUMP = {"pid": 1, "captured_at": "t", "python": "3.15.3",
        "threads": [{"interpreter_id": 0, "thread_id": 9, "status": [],
                     "frames": [{"func": "sleep", "file": "time.py", "line": 0},
                                {"func": "hang", "file": "app.py", "line": 140}]}],
        "tasks": [], "errors": ["tasks: RuntimeError: asyncio not imported"]}


def test_render_dump_is_traceback_shaped_and_notes_partial_capture():
    text = render_dump(DUMP, reason="watchdog")
    assert text.index('line 140, in hang') < text.index("in sleep")
    assert "(no asyncio tasks found)" in text and "== Partial capture ==" in text and "reason=watchdog" in text


def test_recorder_skips_hidden_routes_in_its_inventory():
    app = FastAPI()

    @app.get("/visible")
    async def visible():
        return {}

    @app.post("/control", include_in_schema=False)
    async def control():
        return {}

    assert RouteRecorder(app).snapshot()["inventory"] == ["GET /visible"]  # no /docs, /openapi.json, /control
