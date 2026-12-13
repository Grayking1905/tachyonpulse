"""Prefix-tree compiler. Inclusive `value` accumulates on every visited node;
`self` only on the terminal node, so sum(leaf self) == total weight."""
from __future__ import annotations

from collections import defaultdict

from .normalizer import split_label

MAX_NODES_DEFAULT = 4000


def _new(label: str) -> dict:
    return {"label": label, "value": 0, "self": 0, "children": {}}


def build_tree(stacks: dict[tuple[str, ...], int]) -> dict:
    root = _new("all")
    for frames, count in stacks.items():
        if count < 0 or not frames:
            raise ValueError("invalid stack")
        node = root
        node["value"] += count
        for frame in frames:
            node = node["children"].setdefault(frame, _new(frame))
            node["value"] += count
        node["self"] += count
    return root


def _serialize(root: dict, min_value: int, max_nodes: int) -> tuple[dict, int]:
    """Iterative serialization (no recursion limit). Children under `min_value`
    are folded into one '(N hidden)' node so inclusive totals stay exact."""
    pruned = 0
    emitted = 0
    out_root: dict = {}
    stack: list[tuple[dict, dict]] = [(root, out_root)]
    while stack:
        src, dst = stack.pop()
        name, loc = split_label(src["label"])
        dst.update({"label": src["label"], "name": name, "location": loc,
                    "value": src["value"], "self": src["self"], "children": []})
        emitted += 1
        kids = sorted(src["children"].values(), key=lambda n: (-n["value"], n["label"]))
        hidden_value = hidden_count = 0
        for kid in kids:
            if kid["value"] < min_value or emitted + len(stack) >= max_nodes:
                hidden_value += kid["value"]
                hidden_count += 1
                continue
            child_out: dict = {}
            dst["children"].append(child_out)
            stack.append((kid, child_out))
        if hidden_count:
            pruned += hidden_count
            dst["children"].append({"label": f"({hidden_count} hidden)", "name": f"({hidden_count} hidden)",
                                    "location": None, "value": hidden_value, "self": hidden_value,
                                    "children": [], "hidden": True})
    return out_root, pruned


def build_flamegraph(stacks: dict[tuple[str, ...], int], *, min_fraction: float = 0.0005,
                     max_nodes: int = MAX_NODES_DEFAULT) -> dict:
    root = build_tree(stacks)
    min_value = int(root["value"] * min_fraction)
    tree, pruned = _serialize(root, min_value, max_nodes)
    tree["pruned_nodes"] = pruned
    tree["total"] = root["value"]
    return tree


def hotspots(stacks: dict[tuple[str, ...], int], top: int = 15) -> list[dict]:
    """Rank functions by self and inclusive samples (recursion counted once per stack)."""
    self_counts: dict[str, int] = defaultdict(int)
    incl_counts: dict[str, int] = defaultdict(int)
    total = 0
    for frames, count in stacks.items():
        total += count
        self_counts[frames[-1]] += count
        for label in set(frames):
            incl_counts[label] += count
    rows = [{"label": l, "name": split_label(l)[0], "location": split_label(l)[1],
             "self": self_counts.get(l, 0), "inclusive": incl_counts[l],
             "self_pct": round(100 * self_counts.get(l, 0) / total, 2) if total else 0.0,
             "inclusive_pct": round(100 * incl_counts[l] / total, 2) if total else 0.0}
            for l in incl_counts if l != "<task>"]
    rows.sort(key=lambda r: (-r["self"], -r["inclusive"], r["label"]))
    return rows[:top]
