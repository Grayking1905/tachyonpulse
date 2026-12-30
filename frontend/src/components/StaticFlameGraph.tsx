import { select } from "d3";
import flamegraph, { tooltip, type FlameGraph } from "d3-flame-graph";
import { useEffect, useRef } from "react";
import type { FoldedNode } from "./folded";

interface Props {
  root: FoldedNode | null;
  search?: string;
  ariaLabel?: string;
}

/** A static folded-stack profile drawn with d3-flame-graph (spiermar/d3-flame-graph). */
export function StaticFlameGraph({ root, search = "", ariaLabel = "Flame graph" }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<FlameGraph | null>(null);

  useEffect(() => {
    const el = host.current;
    if (!el || !root) return;
    const total = root.value || 1;
    const c = flamegraph()
      .width(Math.max(320, Math.floor(el.clientWidth || 900)))
      .cellHeight(18)
      .minFrameSize(1)
      .transitionDuration(250)
      .sort(true)
      .selfValue(false)
      .title("")
      .setSearchMatch((d, term) => d.data.name.toLowerCase().includes(term.toLowerCase()))
      .tooltip(tooltip.defaultFlamegraphTooltip().text((d) => `${d.data.name}: ${d.value.toLocaleString()} samples `
        + `(${((100 * d.value) / total).toFixed(1)}%)`));
    select(el).selectAll("*").remove();
    select(el).datum(root).call(c);
    chart.current = c;
    return () => {
      c.destroy();
      select(el).selectAll("*").remove();
      chart.current = null;
    };
  }, [root]);

  useEffect(() => {
    if (!chart.current) return;
    if (search) chart.current.search(search);
    else chart.current.clear();
  }, [search, root]);

  if (!root) return <div className="empty"><h3>No profile loaded</h3>Open a folded file or pick a stored profile.</div>;
  return (
    <div>
      <div className="row" style={{ marginBottom: 6 }}>
        <button className="btn small" onClick={() => chart.current?.resetZoom()}>Reset zoom</button>
        <span className="muted small">Click a frame to zoom. Width = samples, not time order.</span>
      </div>
      <div ref={host} className="static-flame" role="img" aria-label={ariaLabel} />
    </div>
  );
}
