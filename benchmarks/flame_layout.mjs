// Time the pure flame-graph layout. Needs Node 23.6+ (runs the .ts file directly).
// Usage: node benchmarks/flame_layout.mjs
import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { layout } from "../frontend/src/components/flameLayout.ts";

const here = dirname(fileURLToPath(import.meta.url));
const out = resolve(here, process.argv[2] ?? "results/flame_layout.json");

function tree(nodes) {
  const root = { label: "all", name: "all", location: null, value: 0, children: [] };
  const queue = [root];
  let made = 1;
  while (made < nodes) {
    const parent = queue.shift();
    for (let i = 0; i < 4 && made < nodes; i++, made++) {
      const child = { label: `f${made}`, name: `f${made}`, location: null, value: 0, children: [] };
      parent.children.push(child);
      queue.push(child);
    }
  }
  const weigh = (n) => (n.value = n.children.length ? n.children.reduce((s, c) => s + weigh(c), 0) : 10);
  weigh(root);
  return root;
}

const results = [];
for (const nodes of [100, 1000, 4000, 20000]) {
  const root = tree(nodes);
  const times = [];
  let rects = 0;
  for (let run = 0; run < 55; run++) {
    const start = performance.now();
    rects = layout(root, 1600).length;
    if (run >= 5) times.push(performance.now() - start); // first 5 are warm-up
  }
  times.sort((a, b) => a - b);
  results.push({ nodes, rects_drawn: rects, runs: times.length, median_ms: times[25], p95_ms: times[47] });
}
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, JSON.stringify({ node: process.version, width_px: 1600, results }, null, 2));
console.table(results);
