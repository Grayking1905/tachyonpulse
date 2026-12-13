"""Normalized baseline/current comparison. Compares *shares*, not raw counts,
and reports percentage points. A higher share is not necessarily an absolute
regression: another function may simply have become cheaper."""
from __future__ import annotations

import math

from ..errors import Conflict, InvalidRequest
from ..models.profile import ProfileSnapshot
from .flamegraph import build_tree
from .normalizer import aggregate_by_frames, split_label


def check_compatible(base: ProfileSnapshot, cur: ProfileSnapshot) -> None:
    if base.mode != cur.mode or base.measurement != cur.measurement:
        raise Conflict("INCOMPATIBLE_PROFILES",
                       f"Profiles differ in mode/measurement ({base.mode}/{base.measurement} vs "
                       f"{cur.mode}/{cur.measurement})")
    if base.synthetic != cur.synthetic:
        raise Conflict("INCOMPATIBLE_PROFILES", "Cannot compare synthetic and real profiles")
    if base.total_samples <= 0 or cur.total_samples <= 0:
        raise InvalidRequest("Cannot compare an empty profile")


def compare_profiles(baseline: dict[tuple, int], current: dict[tuple, int]) -> list[dict]:
    total_a, total_b = sum(baseline.values()), sum(current.values())
    if total_a <= 0 or total_b <= 0:
        raise ValueError("Cannot compare empty profiles")
    rows = []
    for stack in baseline.keys() | current.keys():
        ca, cb = baseline.get(stack, 0), current.get(stack, 0)
        a, b = ca / total_a, cb / total_b
        delta = (b - a) * 100
        if not math.isfinite(delta):
            raise ValueError("non-finite weight")
        rows.append({"stack": list(stack), "baseline_samples": ca, "current_samples": cb,
                     "baseline_pct": a * 100, "current_pct": b * 100, "delta_pp": delta,
                     "status": "added" if ca == 0 else "removed" if cb == 0 else "changed"})
    rows.sort(key=lambda r: (-abs(r["delta_pp"]), r["stack"]))
    return rows


def function_deltas(baseline: dict[tuple, int], current: dict[tuple, int], top: int = 20) -> list[dict]:
    """Per-function *self* share change (leaf frame)."""
    total_a, total_b = sum(baseline.values()), sum(current.values())
    sa: dict[str, int] = {}
    sb: dict[str, int] = {}
    for s, c in baseline.items():
        sa[s[-1]] = sa.get(s[-1], 0) + c
    for s, c in current.items():
        sb[s[-1]] = sb.get(s[-1], 0) + c
    out = []
    for label in sa.keys() | sb.keys():
        a = 100 * sa.get(label, 0) / total_a
        b = 100 * sb.get(label, 0) / total_b
        name, loc = split_label(label)
        out.append({"label": label, "name": name, "location": loc, "baseline_pct": a,
                    "current_pct": b, "delta_pp": b - a})
    out.sort(key=lambda r: (-abs(r["delta_pp"]), r["label"]))
    return out[:top]


def diff_tree(baseline: dict[tuple, int], current: dict[tuple, int], min_fraction: float = 0.001) -> dict:
    """Merged tree. Width (`value`) = max(baseline share, current share), always
    non-negative; the signed change is carried separately as `delta_pp`."""
    ta, tb = sum(baseline.values()), sum(current.values())
    ra, rb = build_tree(baseline), build_tree(current)

    def make(a: dict | None, b: dict | None, label: str) -> dict:
        pa = 100 * a["value"] / ta if a else 0.0
        pb = 100 * b["value"] / tb if b else 0.0
        name, loc = split_label(label)
        return {"label": label, "name": name, "location": loc, "value": max(pa, pb),
                "baseline_pct": pa, "current_pct": pb, "delta_pp": pb - pa, "children": []}

    root = make(ra, rb, "all")
    stack = [(ra, rb, root)]
    while stack:
        a, b, out = stack.pop()
        ka = a["children"] if a else {}
        kb = b["children"] if b else {}
        for label in sorted(ka.keys() | kb.keys()):
            child = make(ka.get(label), kb.get(label), label)
            if child["value"] < min_fraction * 100:
                continue
            out["children"].append(child)
            stack.append((ka.get(label), kb.get(label), child))
        out["children"].sort(key=lambda n: (-n["value"], n["label"]))
    return root


def diff_profiles(base: ProfileSnapshot, cur: ProfileSnapshot) -> dict:
    check_compatible(base, cur)
    a, b = aggregate_by_frames(base.stacks), aggregate_by_frames(cur.stacks)
    return {
        "baseline_profile_id": base.profile_id,
        "current_profile_id": cur.profile_id,
        "normalization": "share_of_total_samples",
        "unit": "percentage_points",
        "baseline_total": sum(a.values()),
        "current_total": sum(b.values()),
        "functions": function_deltas(a, b),
        "paths": compare_profiles(a, b)[:200],
        "tree": diff_tree(a, b),
    }
