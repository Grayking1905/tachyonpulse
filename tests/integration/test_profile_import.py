"""Import folded profiles (for example Commit A and Commit B), diff them, and read them back."""
from fastapi.testclient import TestClient

from tachyonpulse.api import create_app
from tachyonpulse.config import Settings

COMMIT_A = "tid:1;app.py:main:1;app.py:handler:10;app.py:serialize:20 300\ntid:1;app.py:main:1;app.py:idle:30 700\n"
COMMIT_B = "tid:1;app.py:main:1;app.py:handler:10;app.py:serialize:20 900\ntid:1;app.py:main:1;app.py:idle:30 700\n"


def _import(client, name, folded, **extra):
    body = {"name": name, "folded": folded, "mode": "cpu", "rate_hz": 1000, "duration_seconds": 10} | extra
    return client.post("/api/profiles/import", json=body)


def test_commit_a_vs_commit_b(client):
    a = _import(client, "Commit A", COMMIT_A)
    b = _import(client, "Commit B", COMMIT_B)
    assert a.status_code == b.status_code == 201, a.text
    assert [p["name"] for p in client.get("/api/profiles/saved").json()["profiles"]] == ["Commit B", "Commit A"]

    diff = client.post("/api/diff", json={"baseline_profile_id": a.json()["profile_id"],
                                          "current_profile_id": b.json()["profile_id"]}).json()
    top = diff["regressions"][0]
    assert diff["time_basis"] == "cpu" and top["name"] == "serialize"
    assert top["baseline_ms_per_s"] == 30.0 and top["current_ms_per_s"] == 90.0  # 300 / 10 s -> 900 / 10 s
    assert [r["name"] for r in diff["regressions"]] == ["serialize"]

    folded = client.get(f"/api/profiles/{a.json()['profile_id']}/folded")
    assert folded.status_code == 200 and folded.headers["content-type"].startswith("text/plain")
    assert folded.text.splitlines()[0] == "tid:1;app.py:main:1;app.py:idle:30 700"


def test_plain_folded_text_from_other_tools(client):
    r = _import(client, "perf", "main;work;hot 5\nmain;other 2\n", mode="threads")
    assert r.status_code == 201 and r.json()["total_samples"] == 7
    analysis = client.get(f"/api/profiles/{r.json()['profile_id']}/analysis").json()
    assert analysis["provider"] == "import" and analysis["hotspots"][0]["name"] == "hot"


def test_import_validation(client):
    assert _import(client, "x", "not a stack").json()["error"]["message"].startswith("Not a folded-stack profile")
    assert _import(client, "", COMMIT_A).status_code == 422
    assert _import(client, "x", COMMIT_A, mode="gil").status_code == 422
    assert _import(client, "x", COMMIT_A, rate_hz=0).status_code == 422


def test_import_size_limit_and_auth(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, max_artifact_bytes=50, token="t"))) as c:
        assert _import(c, "x", COMMIT_A).status_code == 401
        c.headers["Authorization"] = "Bearer t"
        assert "size limit" in _import(c, "x", COMMIT_A).json()["error"]["message"]
