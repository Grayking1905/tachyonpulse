import { useMemo, useState } from "react";
import { AlertList } from "../components/AlertPanel";
import { Empty, Page } from "../components/common";
import { useProfiling } from "../hooks/useProfiling";

export default function Alerts() {
  const p = useProfiling();
  const [conf, setConf] = useState("all");
  const [kind, setKind] = useState("all");
  const [query, setQuery] = useState("");
  const source = p.viewing ? p.viewing.alerts : p.alerts;
  const kinds = useMemo(() => [...new Set(source.map((a) => a.kind ?? a.type))], [source]);
  const q = query.trim().toLowerCase();
  const filtered = source.filter((a) => (conf === "all" || a.confidence === conf) && (kind === "all" || (a.kind ?? a.type) === kind)
    && (!q || a.stack.some((f) => f.toLowerCase().includes(q))));
  const detection = p.shown?.blocker_detection;

  return (
    <Page title="Event Loop Blockers" sub="Call paths that look like synchronous work on the asyncio event loop. These are statistical hints: folded samples cannot prove a single uninterrupted block.">
      {detection && !detection.available && <div className="banner warn">{detection.reason}</div>}
      <div className="banner">
        Normal awaits, idle selector polling and work in worker threads are never flagged. Estimates are cumulative sample evidence at the sampler's measured rate (the requested rate when none was reported), not measured durations.
      </div>
      <div className="row">
        <input type="search" placeholder="Search call paths" aria-label="Search call paths" value={query} onChange={(e) => setQuery(e.target.value)} />
        <label>Confidence <select value={conf} onChange={(e) => setConf(e.target.value)}>
          <option value="all">All</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
        </select></label>
        <label>Kind <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="all">All</option>{kinds.map((k) => <option key={k} value={k}>{k}</option>)}
        </select></label>
        <span className="muted small">{filtered.length} of {source.length} shown{p.viewing ? " (saved profile)" : " (accumulated this session)"}</span>
      </div>
      {!p.shown ? <Empty title="No data yet">Start an async session to look for blockers.</Empty>
        : <AlertList alerts={filtered} empty="No potential blockers above the threshold." />}
    </Page>
  );
}
