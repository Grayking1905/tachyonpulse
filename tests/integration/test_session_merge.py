"""POST /api/sessions/{id}/merge turns every stored window of a session into one saved profile."""
from .test_api_demo import _start, _wait_for


def test_merge_demo_session_into_one_profile(client):
    s = _start(client)
    sid = s["id"]
    rows = _wait_for(lambda: (r := client.get(f"/api/sessions/{sid}/profiles").json()["profiles"]) and len(r) >= 2 and r)
    client.post(f"/api/sessions/{sid}/stop")
    _wait_for(lambda: client.get(f"/api/sessions/{sid}").json()["status"] == "completed")
    rows = client.get(f"/api/sessions/{sid}/profiles").json()["profiles"]

    r = client.post(f"/api/sessions/{sid}/merge")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["windows"] == len(rows)
    assert body["total_samples"] == sum(p["total_samples"] for p in rows)
    assert body["name"].startswith("Whole session")

    analysis = client.get(f"/api/profiles/{body['profile_id']}/analysis").json()
    assert analysis["flamegraph"]["value"] == body["total_samples"]
    assert analysis["synthetic"] is True and analysis["mode"] == "async"
    assert any(f"{len(rows)} window(s)" in d for d in analysis["diagnostics"])

    merged_session = client.get(f"/api/sessions/{body['session_id']}").json()
    assert merged_session["provider"] == "merge" and merged_session["status"] == "completed"
    assert body["profile_id"] in [p["id"] for p in client.get("/api/profiles/saved").json()["profiles"]]

    # The merged profile works with the rest of the tool: diff against one window, folded export.
    window = rows[0]["id"]
    assert client.post("/api/diff", json={"baseline_profile_id": window,
                                          "current_profile_id": body["profile_id"]}).status_code == 200
    assert client.get(f"/api/profiles/{body['profile_id']}/folded").text.strip()
    assert any(e["action"] == "session_merge" for e in client.get("/api/audit").json()["events"])


def test_merge_errors(client):
    assert client.post("/api/sessions/sess_000000000000/merge").status_code == 404
    assert client.post("/api/sessions/..%2f/merge").status_code == 404
    imported = client.post("/api/profiles/import", json={"name": "A", "folded": "a.py:f:1 3\n"}).json()
    # A one-window session merges fine (it just copies), and the result is its own new session.
    r = client.post(f"/api/sessions/{imported['session_id']}/merge")
    assert r.status_code == 201 and r.json()["session_id"] != imported["session_id"]
