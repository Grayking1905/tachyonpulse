"""Application-wide reports built from completed ASGI requests."""
import asyncio
import json
import math
import random
from collections import Counter, defaultdict
from datetime import datetime
from html import escape
from statistics import mean

from pydantic import BaseModel, Field, ValidationError

from ..config import REPO_ROOT, interpreter_env
from ..errors import InvalidRequest
from ..recorder import INTERVAL_MS
from ..storage.profile_store import new_id
from ..storage.repositories import now_iso


class Observation(BaseModel):
    method: str = Field(pattern="^[A-Z]{1,16}$")
    route: str = Field(pattern=r"^/[^?#\r\n]*$", max_length=300)
    ms: float = Field(ge=0, le=86_400_000)
    status: int = Field(ge=0, le=599)
    samples: int = Field(ge=0, le=20_000_000)
    representative_samples: int = Field(default=0, ge=0, le=20_000_000)
    sampled_ms: float | None = Field(default=None, ge=0, le=86_400_000)
    captured_at: datetime
    stack: list[str] = Field(max_length=8)


class Recording(BaseModel):
    application: str = Field(min_length=1, max_length=100)
    inventory: list[str] = Field(default_factory=list, max_length=2000)
    discarded: int = Field(default=0, ge=0)
    requests: list[Observation] = Field(min_length=1, max_length=5000)


async def demo(python):
    try:
        proc = await asyncio.create_subprocess_exec(
            python, "-m", "demo_target.exercise", cwd=REPO_ROOT, env=interpreter_env(),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode == 0:
            return Recording.model_validate_json(out)
    except (OSError, TimeoutError, ValidationError):
        pass
    raise InvalidRequest("Example failed. Check the target interpreter and Starlette environment.")


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1]


def isolation_scores(points):
    """Full-sample isolation forest with reproducible random splits and leaf correction."""
    n = len(points)
    if n < 5:
        return [None] * n
    rng = random.Random(42)
    correction = [0.0] * (n + 1)
    for size in range(2, n + 1):
        correction[size] = correction[size-1] + 2 / size
    limit = math.ceil(math.log2(n))
    lengths = [0.0] * n

    def grow(ids, depth):
        if depth < limit and len(ids) > 1:
            features = list(range(len(points[0])))
            rng.shuffle(features)
            for j in features:
                values = [points[i][j] for i in ids]
                low, high = min(values), max(values)
                if low == high:
                    continue
                pivot = low + rng.random() * (high - low)
                left, right = [], []
                for i in ids:
                    (left if points[i][j] <= pivot else right).append(i)
                if left and right:
                    grow(left, depth + 1)
                    grow(right, depth + 1)
                    return
        for i in ids:
            lengths[i] += depth + correction[len(ids)]

    for _ in range(100):
        grow(range(n), 0)
    return [round(2 ** (-length / (100 * correction[n])), 3) for length in lengths]


def summarize(key, rows):
    times = [r.ms for r in rows]
    p95 = percentile(times, .95)
    errors = sum(r.status >= 500 for r in rows)
    probe_errors = sum(r.status == 0 for r in rows)
    suspect = max(rows, key=lambda r: (r.samples, r.ms))
    peak = max(rows, key=lambda r: r.ms)
    sampled_ms = min(suspect.sampled_ms if suspect.sampled_ms is not None else suspect.samples * INTERVAL_MS, suspect.ms)
    flag = sampled_ms >= 20
    level = "Critical" if errors or probe_errors or p95 >= 1000 else "Review" if flag or p95 >= 250 else "Normal"
    leaf = suspect.stack[-1] if suspect.stack else None
    functions = Counter()
    for row in rows:
        if row.stack and row.representative_samples:
            functions[row.stack[-1]] += min(row.representative_samples, row.samples)
    if probe_errors:
        advice = "The local probe timed out or the listener closed the connection. Check the service and process profile."
    elif errors:
        advice = "Check server exception logs at the failed request times. A 5xx response alone cannot identify the failing call."
    elif flag:
        advice = ("Reduce JSON payload size or move parsing off the event loop." if leaf and "decoder.py" in leaf
                  else "Inspect the sampled code for synchronous waits or CPU work. Use an async equivalent or move blocking work to a worker.")
    elif p95 >= 250:
        advice = "Check downstream latency and queue time. The recorder found little synchronous work in the request."
    else:
        advice = "No threshold crossed. Repeat under representative load before ruling out intermittent delays."
    return dict(endpoint=key, count=len(rows), p50=percentile(times, .5), p95=p95, p99=percentile(times, .99),
                maximum=peak.ms, errors=errors, client_errors=sum(400 <= r.status < 500 for r in rows),
                level=level, probe_errors=probe_errors, sampled_ms=round(sampled_ms, 2), leaf=leaf, stack=suspect.stack,
                samples=suspect.samples, sampled_at=suspect.captured_at.isoformat(), advice=advice,
                functions=[{"frame": frame, "samples": count} for frame, count in functions.most_common(8)],
                observations=[r.model_dump(mode="json") for r in rows])


def analyze_recording(recording, source):
    groups = defaultdict(list)
    for request in recording.requests:
        groups[f"{request.method} {request.route}"].append(request)
    endpoints = [summarize(k, v) for k, v in groups.items()]
    points = [(r["p95"], r["sampled_ms"], (r["errors"] + r["probe_errors"])/r["count"]) for r in endpoints]
    for row, score in zip(endpoints, isolation_scores(points)):
        row["anomaly"] = score
    endpoints.sort(key=lambda r: (["Critical","Review","Normal"].index(r["level"]),
                                  -(r["errors"] + r["probe_errors"])/r["count"], -r["p95"]))
    times = [r.ms for r in recording.requests]
    return dict(id=new_id("app"), created_at=now_iso(), application=recording.application, source=source,
                requests=len(times), p95=percentile(times, .95), average=round(mean(times), 2),
                errors=sum(r["errors"] for r in endpoints), discarded=recording.discarded,
                uncovered=sorted(set(recording.inventory) - groups.keys()), endpoints=endpoints,
                model="Isolation Forest · 100 trees" if len(groups) >= 5 else None)


def save_recording(repo, recording, source):
    report = analyze_recording(recording, source)
    rid = report["id"]
    data = json.dumps(report, allow_nan=False).encode()
    if len(data) > repo.store.max_bytes:
        raise InvalidRequest("Report too large. Import a smaller recording.")
    path = repo.store.save_report(rid, data, ".json")
    statements = [("INSERT INTO reports (id,format,artifact_path,created_at) VALUES (?,?,?,?)",
                   (rid, "json", path, report["created_at"]))]
    for row in report["endpoints"]:
        statements.append(("INSERT INTO endpoint_snapshots (report_id,application,endpoint,requests,p95_ms,"
                           "server_errors,severity,anomaly) VALUES (?,?,?,?,?,?,?,?)",
                           (rid, report["application"], row["endpoint"], row["count"], row["p95"],
                            row["errors"], row["level"], row["anomaly"])))
    try:
        repo.db.transaction(statements)
    except Exception:
        repo.store.report_path(rid, ".json").unlink(missing_ok=True)
        raise
    repo.audit("local", "application_report", rid, source)
    return report


def render_application(report):
    rows = []
    details = []
    for i, r in enumerate(report["endpoints"]):
        name = escape(r["endpoint"])
        rows.append(f'<tr><th><a href="#e{i}">{name}</a></th>' +
                    "".join(f"<td>{escape(str(r[k] if r[k] is not None else '—'))}</td>"
                            for k in ("level","count","p50","p95","maximum","errors","samples","anomaly")) + "</tr>")
        stack = escape("\n".join(r["stack"]) or "No active stack captured")
        details.append(f"<h3 id='e{i}'>{name}</h3><p>{escape(r['advice'])}</p><pre>{stack}</pre>"
                       f"<p>Most sampled request · {escape(r['sampled_at'])} · {r['samples']} observations</p>")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Application performance</title>
<style>body{{font:15px/1.5 Segoe UI,Arial;margin:32px;color:#242424}}h1,h3,a{{color:#145498}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;border-bottom:1px solid #ccc;padding:8px}}
pre{{background:#f4f5f6;padding:12px;white-space:pre-wrap}}h3{{break-after:avoid}}</style>
<h1>{escape(report['application'])} · Application performance</h1>
<p>{escape(report['created_at'])} · {escape(report['source'])} · {report['requests']} requests ·
p95 {report['p95']} ms · {report['errors']} server errors · {report['discarded']} older requests discarded</p>
<table><tr><th>Endpoint</th><th>Priority</th><th>Calls</th><th>p50 ms</th><th>p95 ms</th>
<th>Max ms</th><th>5xx</th><th>Peak samples</th><th>Outlier</th></tr>{''.join(rows)}</table>
<p>Unobserved routes: {escape(', '.join(report['uncovered']) or 'None listed')}.</p>
<p>Critical means any 5xx or p95 ≥ 1 s. Review means p95 ≥ 250 ms or at least 20 ms of estimated sampled work.
Peak samples are cumulative within one request at a nominal 5 ms interval. They suggest where to investigate, without proving causation.
Local Isolation Forest scores compare endpoints for unusual timing, sampled work and error rate when five or more are observed.
Higher scores mean more unusual. Small samples can be misleading.</p>{''.join(details)}</html>"""
