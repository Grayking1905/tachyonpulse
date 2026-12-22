import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import type { ProcessInfo } from "../types/profile";
import { fmtTime } from "./common";

interface Endpoint {
  endpoint: string;
  count: number;
  p95: number;
  errors: number;
  level: string;
  leaf: string | null;
  samples: number;
}

interface Window {
  id: string;
  created_at: string;
  endpoint_count: number;
  requests: number;
  endpoints?: Endpoint[];
}

interface Traffic {
  id: string;
  pid: number;
  creation_time: number;
  state: "attaching" | "running" | "stopping" | "completed" | "failed";
  detail?: string | null;
  reports?: Window[];
}

const active = (traffic?: Traffic) => traffic && ["attaching", "running", "stopping"].includes(traffic.state);

const labels = {
  attaching: "Waiting for the worker to reach a debugger safe point…",
  running: "Recording incoming requests",
  stopping: "Detaching and saving the final window…",
  completed: "Recording complete",
  failed: "Recording ended with an error",
};

export function TrafficPanel({ target }: { target?: ProcessInfo }) {
  const [traffic, setTraffic] = useState<Traffic>();
  const [seconds, setSeconds] = useState("60");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [requestedId, setRequestedId] = useState<string>();
  const pid = target?.pid;
  const creation = target?.create_time;

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    let id = requestedId;
    async function refresh() {
      try {
        if (!id) {
          const { recordings } = await api.get<{ recordings: Traffic[] }>("/api/traffic");
          id = recordings.find(r => pid ? r.pid === pid && r.creation_time === creation : active(r))?.id;
        }
        if (!id) {
          if (!cancelled) setTraffic(undefined);
          return;
        }
        const state = await api.get<Traffic>("/api/traffic/" + id);
        if (!cancelled) {
          setTraffic(state);
          if (active(state)) timer = setTimeout(refresh, 1300);
        }
      } catch (e) {
        if (!cancelled) {
          setError(errorMessage(e));
          if (id) timer = setTimeout(refresh, 4000);
        }
      }
    }
    void refresh();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [pid, creation, requestedId]);

  async function start() {
    if (!target || busy) return;
    setBusy(true);
    setError("");
    try {
      const state = await api.post<Traffic>("/api/processes/" + target.pid + "/traffic",
        { creation_time: target.create_time, duration_seconds: Number(seconds) });
      setTraffic(state);
      setRequestedId(state.id);
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }

  async function stop() {
    if (!traffic) return;
    setBusy(true);
    try {
      setTraffic(await api.post<Traffic>("/api/traffic/" + traffic.id + "/stop"));
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }

  const latest = traffic?.reports?.[0];
  return <section className="sheet">
    <div className="row between sheet-head">
      <h2>Live API traffic</h2>
      {active(traffic) ? <button className="btn danger" disabled={busy || traffic?.state === "stopping"}
        onClick={stop}>Stop recording</button> :
        <div className="row">
          <label>Duration <select value={seconds} onChange={e => setSeconds(e.target.value)}>
            <option value="30">30 seconds</option><option value="60">1 minute</option>
            <option value="180">3 minutes</option>
          </select></label>
          <button className="btn primary" disabled={!target || busy} onClick={start}>Record live traffic</button>
        </div>}
    </div>
    <div className="sheet-foot">
      Select a local Uvicorn worker running FastAPI or Starlette. Recording temporarily attaches an observer
      inside the running worker and saves windows of completed requests about every three seconds.
    </div>
    {error && <div className="banner err" role="alert">{error}</div>}
    {traffic && <div role="status" className="sheet-foot">
      PID {traffic.pid} · {labels[traffic.state]}{traffic.detail && " · " + traffic.detail}
      {traffic.state === "running" && !latest && " · Waiting for requests to complete"}
    </div>}
    {latest && <>
      <div className="row between sheet-foot"><strong>Latest snapshot · {latest.requests} requests · {fmtTime(latest.created_at)}</strong>
        <Link to={"/?report=" + latest.id}>Open report</Link></div>
      <div className="table-wrap"><table className="data">
        <thead><tr><th>Endpoint</th><th className="num">Calls</th><th className="num">p95 (ms)</th>
          <th className="num">5xx</th><th>Sampled function</th></tr></thead>
        <tbody>{latest.endpoints?.map(row => <tr key={row.endpoint}>
          <td><code>{row.endpoint}</code></td><td className="num">{row.count}</td>
          <td className="num">{row.p95.toFixed(1)}</td><td className="num">{row.errors}</td>
          <td>{row.samples && row.leaf ? <code>{row.leaf}</code> : <span className="muted">No stack evidence</span>}</td>
        </tr>)}</tbody>
      </table></div>
      {latest.endpoint_count > 200 && <div className="sheet-foot">Open the full report to view the remaining endpoints.</div>}
      <div className="row sheet-foot">
        <strong>Saved windows</strong>
        {traffic?.reports?.map(report => <Link className="btn small" key={report.id}
          to={"/?report=" + report.id}>{fmtTime(report.created_at)}</Link>)}
      </div>
    </>}
  </section>;
}
