import * as d3 from "d3";
import { useEffect, useMemo, useRef, useState } from "react";
import { diffClass, findByPath, hashIndex, layout, matches, maxDepth, type LNode, type Rect } from "./flameLayout";

const ROW = 20;

interface Props {
  root: LNode | null;
  /** "flame" colours by function/heat; "diff" colours by signed percentage-point change. */
  variant?: "flame" | "diff";
  search?: string;
  unit?: string; // e.g. "samples (wall-clock)"
  ariaLabel?: string;
  onMatchCount?: (n: number) => void;
}

interface Tip { x: number; y: number; rect: Rect }

const fmt = (n: number) => (Number.isInteger(n) ? n.toLocaleString() : n.toFixed(2));

/**
 * D3-rendered flame graph. D3 owns the SVG subtree; React owns the container, state
 * (zoom focus, tooltip) and cleanup. The chart is created once per mount and re-joined on data change.
 */
export function FlameGraph({ root, variant = "flame", search = "", unit = "samples", ariaLabel, onMatchCount }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(900);
  const [focus, setFocus] = useState<string[]>([]);
  const [tip, setTip] = useState<Tip | null>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      const w = Math.floor(entries[0].contentRect.width);
      if (w > 50) setWidth(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Keep the zoom focus across live refreshes while the path still exists; otherwise reset.
  const focusNode = useMemo(() => (root ? findByPath(root, focus) : null), [root, focus]);
  useEffect(() => {
    if (root && focus.length && !focusNode) setFocus([]);
  }, [root, focus, focusNode]);

  const rects = useMemo(() => (root && focusNode ? layout(focusNode, width, focus) : []), [root, focusNode, width, focus]);
  const depthMax = useMemo(() => maxDepth(rects), [rects]);
  const total = focusNode?.value ?? 0;
  const rootTotal = root?.value ?? 0;
  const height = (depthMax + 1) * ROW + 2;

  const matchIds = useMemo(() => {
    const s = new Set<string>();
    if (search) for (const r of rects) if (matches(r.node, search)) s.add(r.id);
    return s;
  }, [rects, search]);
  useEffect(() => onMatchCount?.(matchIds.size), [matchIds, onMatchCount]);

  useEffect(() => {
    const svg = d3.select(svgRef.current);
    if (!svgRef.current) return;
    svg.attr("width", width).attr("height", height);
    const classFor = (r: Rect): string => {
      const n = r.node;
      let c = "fg-rect ";
      if (n.hidden) c += "fg-hidden";
      else if (variant === "diff") c += diffClass(n.delta_pp ?? 0);
      else if (rootTotal > 0 && (n.self ?? 0) / rootTotal >= 0.05) c += "fg-hot";
      else c += `fg-${hashIndex(n.name)}`;
      if (search) c += matchIds.has(r.id) ? " fg-match" : " fg-dim";
      return c;
    };
    const textFor = (r: Rect): string => {
      const cap = Math.floor((r.w - 8) / 6.3);
      if (cap < 3) return "";
      const t = r.node.name;
      return t.length > cap ? t.slice(0, Math.max(1, cap - 1)) + "…" : t;
    };
    const textClass = (r: Rect) => {
      let c = "fg-text";
      if (variant === "diff") c += ` diff${Math.abs(r.node.delta_pp ?? 0) >= 3 ? " strong" : ""}`;
      if (search && matchIds.has(r.id)) c += " match";
      return c;
    };

    svg
      .selectAll<SVGGElement, Rect>("g.node")
      .data(rects, (d) => d.id)
      .join(
        (enter) => {
          const g = enter.append("g").attr("class", "node");
          g.append("rect").attr("height", ROW - 1);
          g.append("text").attr("y", ROW - 6).attr("x", 4);
          return g;
        },
        (update) => update,
        (exit) => exit.remove(),
      )
      .attr("transform", (d) => `translate(${d.x},${d.depth * ROW})`)
      .each(function (d) {
        const g = d3.select(this);
        g.select("rect")
          .attr("width", Math.max(0, d.w - 1))
          .attr("class", classFor(d));
        g.select("text").attr("class", textClass(d)).text(textFor(d));
      })
      .on("mousemove", (ev: MouseEvent, d) => setTip({ x: ev.clientX, y: ev.clientY, rect: d }))
      .on("mouseleave", () => setTip(null))
      .on("click", (_ev, d) => {
        if (d.node.hidden || !d.node.children.length) return;
        setFocus(d.path);
        setTip(null);
      });
  }, [rects, width, height, variant, search, matchIds, rootTotal]);

  useEffect(() => () => { d3.select(svgRef.current).selectAll("*").remove(); }, []);

  if (!root || root.value <= 0) {
    return <div className="empty"><h3>No samples to display</h3>Start a session or open a saved profile.</div>;
  }

  const crumbs = ["all", ...focus.map((l, i) => findByPath(root, focus.slice(0, i + 1))?.name ?? l)];

  return (
    <div>
      <div className="breadcrumb" aria-label="Zoom path">
        {crumbs.map((c, i) => (
          <span key={i}>
            <button className="btn small" onClick={() => setFocus(focus.slice(0, i))} disabled={i === crumbs.length - 1}>
              {c.length > 34 ? c.slice(0, 33) + "…" : c}
            </button>{" "}
            {i < crumbs.length - 1 && <span className="muted">›</span>}
          </span>
        ))}
        {focus.length > 0 && <button className="btn small" onClick={() => setFocus([])}>Reset zoom</button>}
        {search && <span className="muted">{matchIds.size} match{matchIds.size === 1 ? "" : "es"}</span>}
      </div>
      <div className="flame-wrap" ref={wrapRef}>
        <svg ref={svgRef} role="img" aria-label={ariaLabel ?? "Flame graph"} />
      </div>
      <p className="muted small" style={{ margin: "6px 0 0" }}>
        Width = sampled weight ({unit}), not chronological time. Click a frame to zoom.
        {root.pruned_nodes ? ` ${root.pruned_nodes} tiny frames hidden; totals are unchanged.` : ""}
      </p>
      <ul className="sr-only">
        {rects.slice(0, 15).map((r) => (
          <li key={r.id}>{r.node.name}: {fmt(r.node.value)} {unit}</li>
        ))}
      </ul>
      {tip && (
        <div className="tooltip" style={{ left: Math.max(6, Math.min(tip.x + 14, window.innerWidth - 540)), top: Math.min(tip.y + 16, window.innerHeight - 160) }}>
          <b>{tip.rect.node.name}</b>
          {tip.rect.node.location && <span className="muted"> · {tip.rect.node.location}</span>}
          <div>
            {variant === "diff" ? (
              <>
                baseline {fmt(tip.rect.node.baseline_pct ?? 0)}% → current {fmt(tip.rect.node.current_pct ?? 0)}%{" "}
                (<b>{(tip.rect.node.delta_pp ?? 0) > 0 ? "+" : ""}{fmt(tip.rect.node.delta_pp ?? 0)} pp</b>)
              </>
            ) : (
              <>
                inclusive {fmt(tip.rect.node.value)} ({((100 * tip.rect.node.value) / (rootTotal || 1)).toFixed(1)}%)
                {" · "}self {fmt(tip.rect.node.self ?? 0)} · {((100 * tip.rect.node.value) / (total || 1)).toFixed(1)}% of view
              </>
            )}
          </div>
          <div className="path">{tip.rect.path.map((l) => l.replace(/ \(.*\)$/, "")).join(" › ") || "all"}</div>
        </div>
      )}
    </div>
  );
}
