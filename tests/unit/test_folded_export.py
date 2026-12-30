"""Folded (collapsed) export of stored profiles, for d3-flame-graph and other tools."""
from tachyonpulse.analysis.normalizer import parse_folded_stacks, to_folded
from tachyonpulse.models.profile import StackRecord


def test_to_folded_round_trips_real_output(real_async_text, real_threads_text):
    for text in (real_async_text, real_threads_text):
        stacks = parse_folded_stacks(text)
        again = parse_folded_stacks(to_folded(stacks))
        key = lambda s: (s.thread_id, s.task, tuple(s.frames))  # noqa: E731
        assert sorted((key(s), s.samples) for s in again) == sorted((key(s), s.samples) for s in stacks)


def test_to_folded_keeps_plain_labels():
    stacks = [StackRecord(frames=["main", "<native>", "work"], samples=3)]
    assert to_folded(stacks) == "main;<native>;work 3\n"


def test_stored_profile_downloads_as_folded_text(client):
    import time

    sid = client.post("/api/sessions", json={"provider": "demo", "duration_seconds": 1}).json()["id"]
    end = time.monotonic() + 15
    while not (profiles := client.get(f"/api/sessions/{sid}/profiles").json()["profiles"]):
        assert time.monotonic() < end
        time.sleep(0.2)
    client.post(f"/api/sessions/{sid}/stop")
    pid = profiles[0]["id"]
    r = client.get(f"/api/profiles/{pid}/folded")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    stored = client.get(f"/api/profiles/{pid}").json()
    assert sum(s.samples for s in parse_folded_stacks(r.text)) == stored["total_samples"]
    assert client.get("/api/profiles/prof_000000000000/folded").status_code == 404