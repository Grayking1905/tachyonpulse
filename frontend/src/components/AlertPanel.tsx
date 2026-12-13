import type { TrackedAlert } from "../hooks/useProfiling";
import type { Alert } from "../types/profile";

type A = Alert & Partial<Pick<TrackedAlert, "windows" | "lastSeen">>;

const CONF_CLASS = { low: "badge", medium: "badge warn", high: "badge err" } as const;
const clean = (l: string) => l.replace(/ \(.*\)$/, "");

export function AlertCard({ a }: { a: A }) {
  return (
    <article className={`card alert-card ${a.severity}`}>
      <div className="row">
        <b>{(a.kind ?? a.type).replace("_", " ")}</b>
        <span className={CONF_CLASS[a.confidence]}>confidence: {a.confidence}</span>
        <span className="badge">{a.observed_samples} samples</span>
        {a.estimated_observed_ms != null && <span className="badge">≈ {a.estimated_observed_ms} ms cumulative</span>}
        <span className="badge">threshold {a.threshold_ms} ms</span>
        {a.windows ? <span className="badge">seen in {a.windows} window{a.windows > 1 ? "s" : ""}</span> : null}
      </div>
      <div className="path mono" title={a.stack.join(" → ")}>{a.stack.slice(-8).map(clean).join(" → ")}</div>
      <div>{a.evidence}</div>
      <div className="muted small">{a.limitations} Source: {a.source}.</div>
    </article>
  );
}

export function AlertList({ alerts, empty }: { alerts: A[]; empty: string }) {
  if (!alerts.length) return <div className="muted">{empty}</div>;
  return <div className="stack">{alerts.map((a, i) => <AlertCard key={`${a.kind}-${i}-${a.stack.at(-1)}`} a={a} />)}</div>;
}
