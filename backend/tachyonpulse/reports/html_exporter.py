"""Standalone, offline HTML report. Every untrusted string is escaped; no CDN or scripts."""
from __future__ import annotations

from html import escape

_CSS = """
:root{--bg:#fff;--fg:#201f1e;--mut:#605e5c;--line:#e1dfdd;--acc:#185abd;--warn:#c43e1c;--card:#faf9f8}
@media (prefers-color-scheme:dark){:root{--bg:#1b1a19;--fg:#f3f2f1;--mut:#a19f9d;--line:#3b3a39;--acc:#5ea0ef;--warn:#ff8a65;--card:#252423}}
body{font:14px/1.5 "Segoe UI",system-ui,sans-serif;background:var(--bg);color:var(--fg);margin:0;padding:24px;max-width:1100px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px;color:var(--acc)}
table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{color:var(--mut);font-weight:600}.mut{color:var(--mut)}.banner{background:var(--warn);color:#fff;padding:6px 10px;border-radius:2px;margin:8px 0}
.card{background:var(--card);border:1px solid var(--line);padding:10px 12px;margin:8px 0}
details{margin-left:14px}summary{cursor:pointer}code{font-family:Consolas,monospace;font-size:12px}
.bar{display:inline-block;height:8px;background:var(--acc);vertical-align:middle;margin-right:6px}
"""


def _tree(node: dict, total: int, depth: int = 0, budget: list[int] | None = None) -> str:
    budget = budget if budget is not None else [1500]
    if budget[0] <= 0:
        return ""
    budget[0] -= 1
    value = node.get("value", 0)
    pct = 100 * value / total if total else 0
    label = escape(node.get("name") or node.get("label") or "?")
    loc = node.get("location")
    text = (f"<span class='bar' style='width:{max(2, min(200, pct * 2)):.0f}px'></span>"
            f"{label} <span class='mut'>{value} ({pct:.1f}%)" + (f" · <code>{escape(loc)}</code>" if loc else "") + "</span>")
    kids = node.get("children") or []
    if not kids:
        return f"<div style='margin-left:14px'>{text}</div>"
    inner = "".join(_tree(k, total, depth + 1, budget) for k in kids)
    return f"<details {'open' if depth < 2 else ''}><summary>{text}</summary>{inner}</details>"


def render_html(payload: dict, session: dict | None = None) -> str:
    total = payload.get("total_samples") or 0
    rows = "".join(
        f"<tr><td>{escape(h['name'])}<br><code class='mut'>{escape(h.get('location') or '')}</code></td>"
        f"<td>{h['self']}</td><td>{h['self_pct']}%</td><td>{h['inclusive']}</td><td>{h['inclusive_pct']}%</td></tr>"
        for h in payload.get("hotspots", []))
    alerts = "".join(
        f"<div class='card'><b>{escape(a.get('kind') or a['type'])}</b> · confidence {escape(a['confidence'])} · "
        f"{a['observed_samples']} samples"
        + (f" (~{a['estimated_observed_ms']} ms cumulative)" if a.get("estimated_observed_ms") else "")
        + f"<br>{escape(a['evidence'])}<br><code>{escape(' → '.join(a['stack'][-6:]))}</code>"
        f"<br><span class='mut'>{escape(a['limitations'])}</span></div>"
        for a in payload.get("alerts", [])) or "<p class='mut'>No potential blockers flagged.</p>"
    detection = payload.get("blocker_detection") or {}
    note = f"<p class='mut'>{escape(detection['reason'])}</p>" if detection.get("reason") else ""
    meta = [("Profile", payload.get("profile_id")), ("Session", payload.get("session_id")),
            ("Provider", payload.get("provider")), ("PID", payload.get("pid")), ("Mode", payload.get("mode")),
            ("Measurement", payload.get("measurement")), ("Captured at", payload.get("captured_at")),
            ("Window (s)", payload.get("duration_seconds")),
            ("Requested rate (Hz)", payload.get("requested_sampling_rate_hz")),
            ("Measured rate (Hz)", payload.get("effective_sampling_rate_hz") or "not reported"),
            ("Total samples", total), ("Runtime", payload.get("runtime"))]
    meta_html = "".join(f"<tr><th>{escape(str(k))}</th><td>{escape(str(v))}</td></tr>" for k, v in meta)
    banner = "<div class='banner'>SYNTHETIC DATA: not captured from a real process.</div>" if payload.get("synthetic") else ""
    tree = payload.get("flamegraph")
    tree_html = _tree(tree, total) if tree else "<p class='mut'>Empty profile.</p>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>TachyonPulse report</title>
<style>{_CSS}</style></head><body>
<h1>TachyonPulse profile report</h1><div class="mut">Width reflects sample counts, not chronological time.</div>{banner}
<h2>Capture metadata</h2><table>{meta_html}</table>
<h2>Potential blockers</h2>{note}{alerts}
<h2>Hotspots</h2><table><tr><th>Function</th><th>Self</th><th>Self %</th><th>Inclusive</th><th>Incl. %</th></tr>{rows}</table>
<h2>Call tree</h2>{tree_html}
</body></html>"""
