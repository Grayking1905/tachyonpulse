import { useEffect, useState } from "react";
import { api, errorMessage, getToken, setToken } from "../api/client";
import { Page, fmtTime } from "../components/common";
import { useProfiling } from "../hooks/useProfiling";
import { useTheme, type ThemePreference } from "../theme/ThemeProvider";

interface ServerSettings {
  max_concurrent_captures: number; max_session_seconds: number; max_artifact_bytes: number; max_dumps: number;
  rate_limits_hz: [number, number]; capture_window_seconds: [number, number]; tachyon_python: string;
  allow_other_users: boolean; auth_required: boolean; retention_days: number;
}
interface Audit { id: number; ts: string; actor: string; action: string; target: string | null; detail: string | null }

export default function Settings() {
  const { sampler, refreshHealth } = useProfiling();
  const { preference, setPreference, theme } = useTheme();
  const [s, setS] = useState<ServerSettings | null>(null);
  const [audit, setAudit] = useState<Audit[]>([]);
  const [token, setTok] = useState(getToken());
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.get<ServerSettings>("/api/settings").then(setS).catch((e) => setErr(errorMessage(e)));
    api.get<{ events: Audit[] }>("/api/audit").then((r) => setAudit(r.events.slice(0, 20))).catch(() => undefined);
  }, []);

  return (
    <Page title="Settings" sub="Appearance, access and the limits enforced by the control plane.">
      {err && <div className="banner err">{err}</div>}
      <div className="grid cols-2">
        <section className="card">
          <h3>Appearance</h3>
          <div role="radiogroup" aria-label="Theme" className="stack">
            {(["light", "dark", "system"] as ThemePreference[]).map((v) => (
              <label key={v} className="row">
                <input type="radio" name="theme" checked={preference === v} onChange={() => setPreference(v)} />
                {v === "light" ? "Light" : v === "dark" ? "Dark" : "Match system"}
              </label>
            ))}
          </div>
          <p className="muted small">Active theme: {theme}</p>
        </section>
        <section className="card">
          <h3>Access</h3>
          <p className="muted small">Optional shared secret, needed only when the backend runs with <code>TACHYONPULSE_TOKEN</code>. It is stored in this browser and sent as a Bearer header, never in a URL.</p>
          <div className="row">
            <input type="password" value={token} onChange={(e) => setTok(e.target.value)} aria-label="API token" autoComplete="off" />
            <button className="btn primary" onClick={() => { setToken(token); void refreshHealth(); location.reload(); }}>Save</button>
          </div>
          <p className="muted small">Backend auth: {s?.auth_required ? "required" : "off (localhost only)"}</p>
        </section>
      </div>
      <div className="grid cols-2">
        <section className="card">
          <h3>Sampler</h3>
          {sampler ? (
            <table className="data"><tbody>
              <tr><th>Interpreter</th><td className="mono">{sampler.executable}</td></tr>
              <tr><th>Version</th><td>{sampler.version ?? "unknown"}</td></tr>
              <tr><th>profiling.sampling</th><td>{sampler.has_profiling_sampling ? "available" : "missing"}</td></tr>
              <tr><th>dump subcommand</th><td>{sampler.supports_dump_subcommand ? "yes" : "no (short captures are used)"}</td></tr>
            </tbody></table>
          ) : <div className="muted">Unknown (backend offline).</div>}
        </section>
        <section className="card">
          <h3>Enforced limits</h3>
          {s && (
            <table className="data"><tbody>
              <tr><th>Sampling rate</th><td>{s.rate_limits_hz[0]} to {s.rate_limits_hz[1]} Hz</td></tr>
              <tr><th>Capture window</th><td>{s.capture_window_seconds[0]} to {s.capture_window_seconds[1]} s</td></tr>
              <tr><th>Max session</th><td>{s.max_session_seconds} s</td></tr>
              <tr><th>Concurrent captures</th><td>{s.max_concurrent_captures}</td></tr>
              <tr><th>Artifact cap</th><td>{(s.max_artifact_bytes / 1048576).toFixed(0)} MB</td></tr>
              <tr><th>Retained dumps</th><td>{s.max_dumps}</td></tr>
              <tr><th>Delete data older than</th>
                <td>{s.retention_days ? `${s.retention_days} days (checked hourly)` : "never (TACHYONPULSE_RETENTION_DAYS)"}</td></tr>
              <tr><th>Other users' processes</th><td>{s.allow_other_users ? "allowed" : "blocked"}</td></tr>
            </tbody></table>
          )}
        </section>
      </div>
      <section className="card">
        <h3>Audit log</h3>
        {!audit.length ? <div className="muted">No events yet.</div> : (
          <div className="table-wrap"><table className="data">
            <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead>
            <tbody>{audit.map((a) => <tr key={a.id}><td>{fmtTime(a.ts)}</td><td>{a.actor}</td><td>{a.action}</td><td className="mono">{a.target}</td><td>{a.detail}</td></tr>)}</tbody>
          </table></div>
        )}
      </section>
    </Page>
  );
}
