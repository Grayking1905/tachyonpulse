import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { Empty, Page } from "../components/common";
import { FlameGraph } from "../components/FlameGraph";
import { useProfiling } from "../hooks/useProfiling";
import type { DiffResult, ProfileMeta } from "../types/profile";

const label = (p: ProfileMeta) =>
  `${p.name ?? `#${p.sequence}`} · ${p.mode} · ${p.total_samples.toLocaleString()} samples${p.synthetic ? " · synthetic" : ""}${p.scenario ? ` · ${p.scenario}` : ""}`;

export default function Differential() {
  const { session } = useProfiling();
  const [options, setOptions] = useState<ProfileMeta[]>([]);
  const [params] = useSearchParams();
  const [base, setBase] = useState(params.get("base") ?? "");
  const [cur, setCur] = useState(params.get("current") ?? "");
  const [result, setResult] = useState<DiffResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");

  const load = useCallback(async () => {
    try {
      const saved = (await api.get<{ profiles: ProfileMeta[] }>("/api/profiles/saved")).profiles;
      const recent = session ? (await api.get<{ profiles: ProfileMeta[] }>(`/api/sessions/${session.id}/profiles?limit=20`)).profiles : [];
      const seen = new Set<string>();
      setOptions([...saved, ...recent].filter((p) => !seen.has(p.id) && seen.add(p.id)));
    } catch (e) {
      setErr(errorMessage(e));
    }
  }, [session]);
  useEffect(() => { void load(); }, [load]);

  const run = async () => {
    setBusy(true); setErr(null); setResult(null);
    try {
      setResult(await api.post<DiffResult>("/api/diff", { baseline_profile_id: base, current_profile_id: cur }));
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => { setResult(null); setErr(null); }, [base, cur]);
  const same = base && base === cur;

  return (
    <Page title="Differential" sub="Compares each call path's share of total samples, in percentage points. Red grew, green shrank. A larger share is not automatically a regression: another function may simply have become cheaper.">
      <section className="card">
        <div className="row">
          <label>Baseline <select value={base} onChange={(e) => setBase(e.target.value)} style={{ minWidth: 260 }}>
            <option value="">Select…</option>{options.map((o) => <option key={o.id} value={o.id}>{label(o)}</option>)}
          </select></label>
          <label>Current <select value={cur} onChange={(e) => setCur(e.target.value)} style={{ minWidth: 260 }}>
            <option value="">Select…</option>{options.map((o) => <option key={o.id} value={o.id}>{label(o)}</option>)}
          </select></label>
          <button className="btn primary" onClick={run} disabled={!base || !cur || !!same || busy}>{busy ? "Comparing…" : "Compare"}</button>
          <button className="btn" onClick={load}>Refresh list</button>
        </div>
        {same && <div className="muted small">Pick two different profiles.</div>}
        {!options.length && <div className="muted small" style={{ marginTop: 8 }}>
          No profiles yet. Run a session, use “Save snapshot” on the Live Profiler, then run another (for the demo: baseline scenario, then regressed).</div>}
        <div className="muted small" style={{ marginTop: 8 }}>
          Comparing two builds? Save a capture of each (name them, for example, "Commit A" and "Commit B"), or import folded files on <Link to="/folded">Folded Profile</Link>.</div>
      </section>
      {err && <div className="banner err" role="alert">{err}</div>}

      {!result ? <Empty title="No comparison yet">Choose a baseline and a current profile with the same mode and measurement.</Empty> : (
        <>
          <div className="legend">
            <span><span className="swatch" style={{ background: "var(--diff-up-3)" }} />grew ≥ 10 pp</span>
            <span><span className="swatch" style={{ background: "var(--diff-up-1)" }} />grew &lt; 3 pp</span>
            <span><span className="swatch" style={{ background: "var(--diff-flat)" }} />unchanged (±0.5 pp)</span>
            <span><span className="swatch" style={{ background: "var(--diff-down-1)" }} />shrank</span>
            <span><span className="swatch" style={{ background: "var(--diff-down-3)" }} />shrank ≥ 10 pp</span>
            <span>Normalized by total samples ({result.baseline_total.toLocaleString()} → {result.current_total.toLocaleString()}). Width = larger of the two shares.</span>
          </div>
          <section className="card">
            <div className="row" style={{ marginBottom: 8 }}>
              <input type="search" placeholder="Search functions" aria-label="Search differential" value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <FlameGraph root={result.tree} variant="diff" search={search} unit="% of samples" ariaLabel="Differential flame graph" />
          </section>
          <section className="card">
            <h3>Regressed functions ({result.time_basis === "cpu" ? "CPU time" : "observed wall time"})</h3>
            <p className="muted small">
              Self time per second of capture: samples × sampling interval ÷ window length, using the sampler's measured rate.
              Listed when it grew by at least {result.regression_threshold_ms_per_s} ms/s.
              {result.time_basis !== "cpu" && " Capture both profiles in Threads: CPU mode to compare CPU time."}
            </p>
            {!result.regressions.length ? <div className="muted">No function got slower by that much.</div> : (
              <div className="table-wrap"><table className="data">
                <thead><tr><th>Function</th><th className="num">Baseline ms/s</th><th className="num">Current ms/s</th><th className="num">Change</th><th className="num">Samples</th></tr></thead>
                <tbody>{result.regressions.map((f) => (
                  <tr key={f.label}>
                    <td>{f.name}<div className="muted small mono">{f.location}</div></td>
                    <td className="num">{f.baseline_ms_per_s.toFixed(1)}</td><td className="num">{f.current_ms_per_s.toFixed(1)}</td>
                    <td className="num" style={{ color: "var(--danger)", fontWeight: 600 }}>+{f.delta_ms_per_s.toFixed(1)} ms/s</td>
                    <td className="num">{f.baseline_samples.toLocaleString()} → {f.current_samples.toLocaleString()}</td>
                  </tr>))}</tbody>
              </table></div>
            )}
          </section>
          <div className="grid cols-2">
            <section className="card">
              <h3>Functions by self-share change</h3>
              <div className="table-wrap"><table className="data">
                <thead><tr><th>Function</th><th className="num">Baseline</th><th className="num">Current</th><th className="num">Change</th></tr></thead>
                <tbody>{result.functions.map((f) => (
                  <tr key={f.label}>
                    <td>{f.name}<div className="muted small mono">{f.location}</div></td>
                    <td className="num">{f.baseline_pct.toFixed(1)}%</td><td className="num">{f.current_pct.toFixed(1)}%</td>
                    <td className="num" style={{ color: f.delta_pp > 0.5 ? "var(--danger)" : f.delta_pp < -0.5 ? "var(--success)" : undefined, fontWeight: 600 }}>
                      {f.delta_pp > 0 ? "+" : ""}{f.delta_pp.toFixed(2)} pp</td>
                  </tr>))}</tbody>
              </table></div>
            </section>
            <section className="card">
              <h3>Paths added or removed</h3>
              <div className="table-wrap"><table className="data">
                <thead><tr><th>Status</th><th>Leaf</th><th className="num">Change</th></tr></thead>
                <tbody>{result.paths.filter((r) => r.status !== "changed").slice(0, 40).map((r, i) => (
                  <tr key={i}>
                    <td><span className={`badge ${r.status === "added" ? "err" : "ok"}`}>{r.status}</span></td>
                    <td title={r.stack.join(" → ")}>{r.stack.at(-1)?.replace(/ \(.*\)$/, "")}</td>
                    <td className="num">{r.delta_pp > 0 ? "+" : ""}{r.delta_pp.toFixed(2)} pp</td>
                  </tr>))}
                  {!result.paths.some((r) => r.status !== "changed") && <tr><td colSpan={3} className="muted">None.</td></tr>}
                </tbody>
              </table></div>
            </section>
          </div>
        </>
      )}
    </Page>
  );
}
