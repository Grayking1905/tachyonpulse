// Parse folded ("collapsed") stack profiles into the tree d3-flame-graph draws.
// Accepts Tachyon's format (tid:N;<task>:Name:0;file.py:func:12;... 42) and plain folded text (a;b;c 42).

export interface FoldedNode {
  name: string;
  value: number; // inclusive samples
  children: FoldedNode[];
}

export interface FoldedProfile {
  root: FoldedNode;
  total: number;
  stacks: number;
}

export class FoldedParseError extends Error {}

const FRAME = /^(.*):([^:]+):(\d+)$/; // file.py:func:12

/** Tachyon token -> readable frame name; null drops the token (thread markers). */
export function frameName(token: string): string | null {
  if (token.startsWith("tid:")) return null;
  if (token.startsWith("<task>:")) return "<task>";
  const m = FRAME.exec(token);
  return m && m[1].includes(".") ? `${m[2]} (${m[1]}:${m[3]})` : token;
}

export function parseFolded(text: string, maxNodes = 50_000): FoldedProfile {
  const root: FoldedNode = { name: "all", value: 0, children: [] };
  const index = new Map<FoldedNode, Map<string, FoldedNode>>();
  let nodes = 1;
  let stacks = 0;
  const lines = text.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) continue;
    const cut = line.lastIndexOf(" ");
    const count = Number(line.slice(cut + 1));
    if (cut <= 0 || !Number.isInteger(count) || count < 0) {
      throw new FoldedParseError(`Line ${i + 1}: expected "<stack> <count>"`);
    }
    const frames = line.slice(0, cut).split(";").map(frameName).filter((f): f is string => f !== null && f !== "");
    if (!frames.length) throw new FoldedParseError(`Line ${i + 1}: no frames`);
    stacks++;
    root.value += count;
    let node = root;
    for (const name of frames) {
      let kids = index.get(node);
      if (!kids) index.set(node, (kids = new Map()));
      let child = kids.get(name);
      if (!child) {
        if (++nodes > maxNodes) throw new FoldedParseError(`Profile has more than ${maxNodes.toLocaleString()} frames`);
        child = { name, value: 0, children: [] };
        kids.set(name, child);
        node.children.push(child);
      }
      child.value += count;
      node = child;
    }
  }
  if (!stacks) throw new FoldedParseError("The profile is empty");
  return { root, total: root.value, stacks };
}
