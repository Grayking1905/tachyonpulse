import { Link } from "react-router-dom";
import { Empty, Kpi, Page, fmtBytes, modeLabel } from "../components/common";
import { MetricsChart } from "../components/MetricsChart";
import { ProcessSelector } from "../components/ProcessSelector";
import { isRunning, useProfiling } from "../hooks/useProfiling";

export default function Overview() {
  const p = useProfiling();
  const running = isRunning(p.session);
  const m = p.shown?.metrics;

  return (
    <Page title="Overview" sub="Select a running Python 3.15 process or start a synthetic demo session. Sampling is external: the target is never restarted or modified.">
      {p.sampler && !p.sampler.ready && (
        <div className="banner warn" role="alert">
          <div>
            <b>Real attach is unavailable.</b> {p.sampler.detail} Sampler interpreter: <code>{p.sampler.executable}</code>.
            Demo sessions still work.
          </div>
        </div>
      )}

      <div className="grid cols-4">
        <Kpi label="CPU" value={m?.cpu_percent ?? "n/a"} unit={m?.cpu_percent != null ? "% of one core" : undefined} hint={m?.cpu_basis} />
        <Kpi label="Memory (RSS)" value={fmtBytes(m?.rss_bytes)} />
        <Kpi label="Threads" value={m?.num_threads ?? "n/a"} />
        <Kpi label="Samples (last window)" value={p.shown ? p.shown.total_samples.toLocaleString() : "n/a"} />
        <Kpi label="p99 latency" value={m?.latency_p99_ms ?? "n/a"}
             hint={m?.latency_note ?? "Needs an external load generator or app metrics; not derivable from stack samples."} />
      </div>
      <p className="muted small" style={{ marginTop: -4 }}>
        Latency and throughput come only from an external source. Stack samples cannot produce them.
      </p>

      <div className="grid cols-2">
        <section className="card">
          <h3>Session</h3>
          {p.session ? (
            <div className="stack">
              <div className="row">
                <span className={`badge ${p.session.status === "running" ? "ok" : p.session.status === "failed" ? "err" : ""}`}>{p.session.status}</span>
                {p.session.synthetic && <span className="badge synthetic">SYNTHETIC</span>}
                <span className="muted">{modeLabel[p.session.mode]} · {p.session.sampling_rate_hz} Hz · {p.session.duration_seconds}s windows</span>
              </div>
              {p.session.failure_reason && <div className="banner err">{p.session.failure_code}: {p.session.failure_reason}</div>}
              <div className="row">
                {running
                  ? <button className="btn danger" onClick={p.stop} disabled={p.busy}>Stop session</button>
                  : <button className="btn primary" onClick={p.start} disabled={p.busy || (p.config.provider === "tachyon" && !p.config.pid)}>Start new session</button>}
                <Link className="btn primary" to="/live" style={{ textDecoration: "none" }}>Open Live Profiler</Link>
              </div>
            </div>
          ) : (
            <Empty title="No active session">
              <div className="row" style={{ justifyContent: "center", marginTop: 8 }}>
                <button className="btn primary" onClick={() => { p.setConfig({ provider: "demo" }); setTimeout(p.start, 0); }} disabled={p.busy || p.backendUp === false}>
                  Start demo session
                </button>
                <button className="btn" onClick={p.start} disabled={p.busy || p.config.provider !== "tachyon" || !p.config.pid}>
                  Profile PID {p.config.pid ?? "…"}
                </button>
              </div>
            </Empty>
          )}
        </section>

        <section className="card">
          <h3>Resource trend</h3>
          {p.history.length < 2 ? <div className="muted">Appears once a real process is being sampled. Demo sessions have no process metrics.</div> : (
            <div className="stack">
              <MetricsChart points={p.history} field="cpu" label="CPU %" format={(v) => `${v.toFixed(1)}%`} />
              <MetricsChart points={p.history} field="rss" label="RSS" format={(v) => fmtBytes(v)} />
            </div>
          )}
        </section>
      </div>

      <section className="card">
        <h3>Target process</h3>
        <ProcessSelector />
      </section>
    </Page>
  );
}
