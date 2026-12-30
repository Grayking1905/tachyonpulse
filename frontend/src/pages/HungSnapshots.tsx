import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "../api/client";
import { Empty, Page, fmtTime } from "../components/common";
import { useProfiling } from "../hooks/useProfiling";
import { ProcessSelector } from "../components/ProcessSelector";
import type { DumpRecord, HealthTarget } from "../types/profile";

export default function HungSnapshots() {
  const p = useProfiling();
  const [dumps, setDumps] = useState<DumpRecord[]>([]);
  const [targets, setTargets] = useState<HealthTarget[]>([]);
  const [open, setOpen] = useState<DumpRecord | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [form, setForm] = useState({ url: "http://127.0.0.1:8001/health", interval_seconds: 2, timeout_ms: 500, failure_threshold: 2, cooldown_seconds: 60 });

  const load = useCallback(async () => {
    try {
      setDumps((await api.get<{ dumps: DumpRecord[] }>("/api/dumps")).dumps);
      setTargets((await api.get<{ health_targets: HealthTarget[] }>("/api/health-targets")).health_targets);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void load(); }, [load, p.dumpTick]);
  useEffect(() => { const t = setInterval(load, 5000); return () => clearInterval(t); }, [load]);

  const pid = p.config.provider === "tachyon" ? p.config.pid : null;

  const dumpNow = async () => {
    if (!pid) return;
    setBusy(true); setErr(null);
    try {
      const d = await api.post<DumpRecord>("/api/dumps", { pid, target_create_time: p.config.createTime, reason: "manual" });
      await load();
      setOpen(await api.get<DumpRecord>(`/api/dumps/${d.id}`));
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const view = async (id: string) => {
    try { setOpen(await api.get<DumpRecord>(`/api/dumps/${id}`)); } catch (e) { setErr(errorMessage(e)); }
  };
  const addTarget = async () => {
    if (!pid) return;
    setErr(null);
    try { await api.post("/api/health-targets", { pid, target_create_time: p.config.createTime, ...form }); await load(); }
    catch (e) { setErr(errorMessage(e)); }
  };
  const removeDump = async (id: string) => {
    if (!confirm("Delete this dump? This cannot be undone.")) return;
    try { await api.del(`/api/dumps/${id}`); if (open?.id === id) setOpen(null); await load(); }
    catch (e) { setErr(errorMessage(e)); }
  };
  const removeTarget = async (id: string) => { try { await api.del(`/api/health-targets/${id}`); await load(); } catch (e) { setErr(errorMessage(e)); } };

  const num = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: Number(e.target.value) });

  return (
    <Page title="Hung Snapshots" sub="One-shot dumps read with Tachyon: the full traceback of every thread, then every asyncio task with its await chain. The two reads happen milliseconds apart; the target is never paused.">
      {err && <div className="banner err" role="alert">{err}</div>}
      <div className="grid cols-2">
        <section className="card">
          <h3>Manual dump</h3>
          <p className="muted small">Target: {pid ? <b>PID {pid}</b> : "No process selected"}</p>
          <details style={{marginBottom:12}}><summary>Choose a Python process</summary><ProcessSelector /></details>
          <button className="btn primary" onClick={dumpNow} disabled={!pid || busy}>{busy ? "Capturing (~3 s)…" : "Capture dump now"}</button>
          <p className="muted small">Sampling is non-blocking: the target is never paused. If it exits or resists inspection, the dump is recorded as partial or failed.</p>
        </section>
        <section className="card">
          <h3>Health watchdog</h3>
          <p className="muted small">Probes a loopback URL from the control plane (independent of the target's event loop). A check that times out dumps at once; other failures (5xx, refused) dump after the set number in a row. The cooldown keeps one incident to one dump.</p>
          <div className="row">
            <label>URL <input value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} style={{ width: 240 }} /></label>
            <label>Every (s) <input type="number" min={0.5} step={0.5} value={form.interval_seconds} onChange={num("interval_seconds")} style={{ width: 70 }} /></label>
            <label>Timeout (ms) <input type="number" min={50} value={form.timeout_ms} onChange={num("timeout_ms")} style={{ width: 80 }} /></label>
            <label>Failures <input type="number" min={1} value={form.failure_threshold} onChange={num("failure_threshold")} style={{ width: 60 }} /></label>
            <label>Cooldown (s) <input type="number" min={5} value={form.cooldown_seconds} onChange={num("cooldown_seconds")} style={{ width: 70 }} /></label>
            <button className="btn primary" onClick={addTarget} disabled={!pid}>Add watchdog</button>
          </div>
          {targets.length > 0 && (
            <div className="table-wrap" style={{ marginTop: 8 }}><table className="data">
              <thead><tr><th>PID</th><th>URL</th><th>State</th><th /></tr></thead>
              <tbody>{targets.map((t) => (
                <tr key={t.id}><td>{t.pid}</td><td className="mono">{t.url}</td>
                  <td><span className={`badge ${t.state?.healthy === false ? "err" : t.state?.healthy ? "ok" : ""}`}>
                    {t.state?.healthy == null ? "waiting" : t.state.healthy ? "healthy" : `failing ×${t.state.consecutive_failures}`}</span></td>
                  <td><button className="btn small danger" onClick={() => removeTarget(t.id)}>Remove</button></td></tr>))}</tbody>
            </table></div>
          )}
        </section>
      </div>

      <div className="grid cols-2">
        <section className="card">
          <h3>Captured dumps</h3>
          {!dumps.length ? <Empty title="No dumps yet" /> : (
            <div className="table-wrap"><table className="data">
              <thead><tr><th>When</th><th>PID</th><th>Reason</th><th>Status</th><th /></tr></thead>
              <tbody>{dumps.map((d) => (
                <tr key={d.id} className={open?.id === d.id ? "selected" : ""}>
                  <td><button className="btn small" onClick={() => view(d.id)}>{fmtTime(d.captured_at)}</button></td>
                  <td>{d.pid}</td><td>{d.reason}</td>
                  <td><span className={`badge ${d.status === "complete" ? "ok" : d.status === "partial" ? "warn" : "err"}`} title={d.error_message ?? ""}>{d.status}</span></td>
                  <td><button className="btn small danger" onClick={() => removeDump(d.id)}>Delete</button></td>
                </tr>))}</tbody>
            </table></div>
          )}
        </section>
        <section className="card">
          <h3>Dump contents</h3>
          {open ? <pre className="dump-text mono" tabIndex={0}>{open.text ?? "(no artifact: capture failed)"}</pre> : <div className="muted">Select a dump to read it.</div>}
        </section>
      </div>
    </Page>
  );
}
