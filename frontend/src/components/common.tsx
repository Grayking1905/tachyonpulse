import type { ReactNode } from "react";
import type { Hotspot } from "../types/profile";

export const fmtBytes = (n: number | null | undefined) =>
  n == null ? "n/a" : n >= 1 << 30 ? `${(n / (1 << 30)).toFixed(2)} GB` : `${(n / (1 << 20)).toFixed(1)} MB`;

export const fmtTime = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "n/a");

export function Page({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <div className="stack">
      <div>
        <h1 className="page-title">{title}</h1>
        {sub && <p className="page-sub">{sub}</p>}
      </div>
      {children}
    </div>
  );
}

export function Kpi({ label, value, unit, hint }: { label: string; value: ReactNode; unit?: string; hint?: string }) {
  return (
    <div className="card kpi" title={hint}>
      <div className="label">{label}</div>
      <div className="value">{value}{unit && <span className="unit">{unit}</span>}</div>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><h3>{title}</h3>{children}</div>;
}

export function SyntheticBanner() {
  return (
    <div className="banner synthetic" role="note">
      <b>Synthetic data.</b> This profile was generated locally for demonstration and was not captured from a process.
    </div>
  );
}

export function HotspotTable({ rows }: { rows: Hotspot[] }) {
  if (!rows.length) return <div className="muted">No hotspots yet.</div>;
  return (
    <div className="table-wrap">
      <table className="data">
        <thead>
          <tr><th>Function</th><th className="num">Self</th><th className="num">Self %</th><th className="num">Inclusive %</th></tr>
        </thead>
        <tbody>
          {rows.map((h) => (
            <tr key={h.label}>
              <td>{h.name}<div className="muted small mono">{h.location}</div></td>
              <td className="num">{h.self.toLocaleString()}</td>
              <td className="num">{h.self_pct}%</td>
              <td className="num">{h.inclusive_pct}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const modeLabel: Record<string, string> = {
  async: "Async: running tasks", async_all: "Async: all tasks", threads: "Threads: wall clock", cpu: "Threads: CPU",
  combined: "Async + threads (same ticks)",
};
export const unitText = (mode: string, measurement: string) => `samples, ${measurement === "cpu" ? "CPU" : "wall-clock"} · ${modeLabel[mode] ?? mode}`;
