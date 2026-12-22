import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { Empty, Kpi, fmtBytes, modeLabel } from "../components/common";
import { Icon } from "../components/Icon";
import { MetricsChart } from "../components/MetricsChart";
import { isRunning, useProfiling } from "../hooks/useProfiling";
import type { SnapshotData } from "../types/profile";

interface Capture {
  id: string; label: string | null; pid: number | null; mode: string; synthetic: number;
  profile_id: string; captured_at: string; total_samples: number; alert_count: number;
  latency_p99_ms: number | null; throughput_rps: number | null; requests: number | null;
}
const colors = ["#3469ed","#13b99e","#9b7aeb","#ec9952","#62b8e9","#a8b6cc"];
const ms = (n?: number | null) => n == null ? "—" : n.toFixed(1);
const service = (r: Capture) => r.label || (r.synthetic ? "Synthetic demo" : "PID " + r.pid);

function Breakdown({snap}: {snap: SnapshotData}) {
  const byName = new Map<string, number>();
  for (const h of snap.hotspots) {
    if (h.self) byName.set(h.name, (byName.get(h.name) ?? 0) + h.self);
  }
  const rows = Array.from(byName, ([name, count]) => ({label:name, name, count}))
    .sort((a,b) => b.count - a.count).slice(0, 5);
  const rest = snap.total_samples - rows.reduce((sum, h) => sum + h.count, 0);
  if (rest > 0) rows.push({label:"Other functions", name:"Other", count:rest});
  let offset = 0;
  return <section className="card">
    <div className="row between"><h3>Sample distribution</h3><Link to="/live">Flame graph →</Link></div>
    {!rows.length ? <Empty title="No samples in this window" /> :
    <div className="distribution">
      <svg viewBox="0 0 160 160" role="img" aria-label="Self samples by function">
        {rows.map((r,i) => {
          const pct = 100*r.count/snap.total_samples;
          const start = offset;
          offset += pct;
          return <circle key={r.label} cx={80} cy={80} r={67} pathLength="100" transform="rotate(-90 80 80)"
            fill="none" strokeWidth={19} stroke={colors[i]} strokeDasharray={Math.max(.04,pct-Math.min(pct/4,.35)) + " 100"}
            strokeDashoffset={-start}><title>{r.label} · {r.count} samples</title></circle>;
        })}
        <text x="80" y="80" textAnchor="middle" fill="var(--text)" fontSize="23" fontWeight="600">{snap.total_samples.toLocaleString()}</text>
        <text x="80" y="98" textAnchor="middle" fontSize="11" fill="var(--text-muted)">samples</text>
      </svg>
      <div>{rows.map((r,i) => <div key={r.label} className="part" title={r.label}>
        <i style={{background:colors[i]}}/><code>{r.name.replaceAll(".<locals>", "")}</code><b>{(r.count*100/snap.total_samples).toFixed(1)}%</b>
      </div>)}</div>
    </div>}
  </section>;
}

export default function Overview() {
  const p = useProfiling();
  const s = p.shown;
  const running = isRunning(p.session);
  const [rows, setRows] = useState<Capture[]>([]);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    try {
      setRows((await api.get<{sessions: Capture[]}>("/api/history")).sessions);
      setErr("");
    } catch (e) { setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void load(); }, [load, p.session?.status, s?.profile_id]);
  const selected = rows.find(r => r.id === s?.session_id);
  const pair = rows.filter(r => r.mode === "async" && r.pid === selected?.pid &&
    (r.label === "Blocking service" || r.label === "Non-blocking service"));
  const base = pair.find(r => r.label === "Non-blocking service");
  const current = pair.find(r => r.label === "Blocking service");
  return <div className="stack overview">
    <div className="row between">
      <div><h1 className="page-title">Overview</h1>
        <div className="muted">{s ? [p.viewing ? "History" : running ? "Live" : "Completed", selected ? service(selected) : (s.synthetic ? "Synthetic demo" : "PID " + s.pid),
          modeLabel[s.mode], s.requested_sampling_rate_hz + " Hz", new Date(s.captured_at).toLocaleString()].join("   ·   ")
          : running ? "Waiting for the first capture window…" : "Local Python profiler"}</div>
      </div>
      <div className="row">
        {p.viewing && p.session && <button className="btn" onClick={p.closeViewing}>Back to session</button>}
        {s && <button className="btn" onClick={() => p.exportReport("html")}><Icon name="report"/>Export HTML</button>}
      </div>
    </div>
    {err && <div className="banner err">{err}</div>}
    {s ? <>
      <div className="grid cols-4">
        <Kpi label="CPU usage" value={s.metrics?.cpu_percent ?? "—"} unit="%" hint={s.metrics?.cpu_basis} />
        <Kpi label="Memory (RSS)" value={s.metrics?.rss_bytes ? fmtBytes(s.metrics.rss_bytes) : "—"} />
        <Kpi label="p99 latency" value={ms(selected?.latency_p99_ms)} unit="ms" hint="External load test across the session" />
        <Kpi label="Throughput" value={selected?.throughput_rps ?? "—"} unit="req/s" hint="External load test across the session" />
      </div>
      <div className="grid panels">
        <Breakdown snap={s} />
        <section className="card">
          <div className="row between"><h3>Potential blockers</h3><Link to="/alerts">Inspect →</Link></div>
          {s.alerts.length ? <>
            {s.alerts.slice(0,3).map((a,i) =>
              <div className="finding" key={i}>
                <Icon name="alert" size={18}/>
                <div><code>{a.stack.at(-1)?.split(" (")[0]}</code>
                  <div className="small muted">{a.stack.at(-1)?.split(" (")[1]?.replace(/\)$/, "")} · {a.confidence} confidence</div>
                </div>
                <b>{a.observed_samples.toLocaleString()} <span className="muted small">samples</span></b>
              </div>)}
            <div className="muted small">Estimates use a {s.blocker_detection.threshold_ms} ms threshold. Samples may span multiple calls.</div>
          </> : <Empty title={s.blocker_detection.available ? "No blockers above threshold" : "Detection unavailable"}>{s.blocker_detection.reason}</Empty>}
        </section>
      </div>
      {!p.viewing && p.history.length > 1 && s.metrics?.available && <section className="card">
        <h3>Resource trend</h3>
        <MetricsChart points={p.history} field="cpu" label="CPU %" format={v => v.toFixed(1)+"%"}/>
        <MetricsChart points={p.history} field="rss" label="RSS" format={fmtBytes}/>
      </section>}
    </> : !running && !rows.length && <Empty title="Start your first capture">
      Choose New session to attach to a Python 3.15 process or run a synthetic workload.
    </Empty>}
    <section className="card recent">
      <div className="row between">
        <h3>Recent sessions</h3>
        <div className="row">
          {base && current && <Link className="btn" to={`/diff?base=${base.profile_id}&current=${current.profile_id}`}><Icon name="diff"/>Compare example</Link>}
          <button className="btn" aria-label="Refresh history" onClick={load}><Icon name="reset"/></button>
        </div>
      </div>
      <div className="table-wrap"><table className="data">
        <thead><tr><th>Session</th><th>Mode</th><th>Last capture</th><th className="num">Samples</th><th className="num">p99 (ms)</th><th className="num">Req/s</th><th className="num">Alerts</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.id} className={r.id === selected?.id ? "selected" : ""}>
          <td><button className="link" onClick={() => p.openProfile(r.profile_id)}>{service(r)}</button></td>
          <td>{modeLabel[r.mode]}</td><td>{new Date(r.captured_at).toLocaleTimeString()}</td>
          <td className="num">{r.total_samples.toLocaleString()}</td><td className="num">{ms(r.latency_p99_ms)}</td>
          <td className="num">{r.throughput_rps ?? "—"}</td><td className="num">{r.alert_count || "—"}</td>
        </tr>)}</tbody>
      </table></div>
      <div className="muted small">Samples reflect the latest window. Latency and throughput come from external session load tests when available.</div>
    </section>
  </div>;
}
