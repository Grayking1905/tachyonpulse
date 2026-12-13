// Pure layout for flame/diff graphs. Width reflects sampled weight, never chronological time.

export interface LNode {
  label: string;
  name: string;
  location: string | null;
  value: number;
  children: LNode[];
  self?: number;
  hidden?: boolean;
  pruned_nodes?: number;
  delta_pp?: number;
  baseline_pct?: number;
  current_pct?: number;
}

export interface Rect {
  id: string; // stable: label path joined with U+001F
  node: LNode;
  depth: number;
  x: number;
  w: number;
  path: string[];
}

const SEP = "\u001f";
export const pathId = (path: string[]) => path.join(SEP);

/** Walk a label path from the root; returns the node or null if it no longer exists. */
export function findByPath(root: LNode, path: string[]): LNode | null {
  let node = root;
  for (const label of path) {
    const next = node.children.find((c) => c.label === label);
    if (!next) return null;
    node = next;
  }
  return node;
}

/**
 * Lay out `root` across `width` px. Children are scaled by max(parent.value, sum(children)) so a
 * diff tree (where child widths are max(base, cur) and may exceed the parent) never overflows.
 * Rects narrower than `minPx` are skipped together with their subtree; `maxRects` bounds DOM size.
 */
export function layout(root: LNode, width: number, basePath: string[] = [], minPx = 1.2, maxRects = 5000): Rect[] {
  const out: Rect[] = [];
  if (width <= 0 || root.value <= 0) return out;
  const stack: Rect[] = [{ id: pathId(basePath), node: root, depth: 0, x: 0, w: width, path: basePath }];
  while (stack.length && out.length < maxRects) {
    const r = stack.pop()!;
    out.push(r);
    const kids = r.node.children;
    if (!kids.length) continue;
    const sum = kids.reduce((s, c) => s + c.value, 0);
    const scale = r.w / Math.max(r.node.value, sum, 1e-12);
    let x = r.x;
    const next: Rect[] = [];
    for (const c of kids) {
      const w = c.value * scale;
      if (w >= minPx) {
        const path = [...r.path, c.label];
        next.push({ id: pathId(path), node: c, depth: r.depth + 1, x, w, path });
      }
      x += w;
    }
    for (let i = next.length - 1; i >= 0; i--) stack.push(next[i]);
  }
  return out;
}

export function maxDepth(rects: Rect[]): number {
  return rects.reduce((m, r) => Math.max(m, r.depth), 0);
}

export function matches(node: LNode, query: string): boolean {
  if (!query) return false;
  const q = query.toLowerCase();
  return node.name.toLowerCase().includes(q) || (node.location ?? "").toLowerCase().includes(q);
}

/** Deterministic palette index from a function name. */
export function hashIndex(s: string, mod = 6): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return Math.abs(h) % mod;
}

/** Diff colour bucket from signed percentage-point change. */
export function diffClass(delta: number): string {
  const a = Math.abs(delta);
  if (a < 0.5) return "fg-flat";
  const level = a >= 10 ? 3 : a >= 3 ? 2 : 1;
  return `${delta > 0 ? "fg-up" : "fg-down"}-${level}`;
}
