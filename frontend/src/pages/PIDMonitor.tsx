import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { Empty, Page, fmtTime } from "../components/common";
import { ProcessSelector } from "../components/ProcessSelector";
import { TrafficPanel } from "../components/TrafficPanel";
import { isRunning, useProfiling } from "../hooks/useProfiling";
import type { ProcessInfo } from "../types/profile";

interface Catalog {
  application: string;
  port: number;
  ports: number[];
  omitted: number;
  routes: { method: string; path: string; eligible: boolean }[];
}

interface Snapshot {
  id: string;
  created_at: string;
  endpoints: { endpoint: string; observations: { status: number; ms: number }[] }[];
}

export default function PIDMonitor() {
  const [target, setTarget] = useState<ProcessInfo>();
  const [catalog, setCatalog] = useState<Catalog>();
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [schema, setSchema] = useState("/openapi.json");
  const [port, setPort] = useState("");
  const discoveryId = useRef(0);
  const cancel = useRef(false);
  const profiling = useProfiling();
  const nav = useNavigate();
  useEffect(() => () => { cancel.current = true; }, []);

  async function discover(process: ProcessInfo, overridePort: string) {
    const id = ++discoveryId.current;
    setTarget(process);
    setBusy(true);
    setError("");
    setCatalog(undefined);
    setSelected([]);
    setSnapshots([]);
    try {
      const result = await api.post<Catalog>("/api/processes/" + process.pid + "/routes", {
        creation_time: process.create_time, schema_path: schema,
        port: overridePort ? Number(overridePort) : null,
      });
      if (id === discoveryId.current) setCatalog(result);
    } catch (e) {
      if (id === discoveryId.current) setError(errorMessage(e));
    } finally {
      if (id === discoveryId.current) setBusy(false);
    }
  }

  async function monitor() {
    if (!target || !catalog || running || !selected.length) return;
    cancel.current = false;
    setRunning(true);
    setError("");
    try {
      for (let i = 0; i < 12 && !cancel.current; i++) {
        const result = await api.post<Snapshot>("/api/processes/" + target.pid + "/probe", {
          creation_time: target.create_time, schema_path: schema, port: catalog.port, paths: selected,
        });
        setSnapshots(prev => [result, ...prev].slice(0, 12));
        if (!cancel.current && i < 11) await new Promise(resolve => setTimeout(resolve, 5000));
      }
    } catch (e) { setError(errorMessage(e)); }
    finally { setRunning(false); setStopping(false); }
  }

  const latest = snapshots[0];
  return <Page title="Monitor by PID" sub="Select a running worker to record incoming requests, sample Python functions, and save performance snapshots.">
    <details className="card" open={!catalog}>
      <summary>Python process {target && <strong>· PID {target.pid}</strong>}</summary>
      <fieldset disabled={running || busy} style={{border:0,padding:0,margin:"8px 0"}}>
        <ProcessSelector selectedPid={target?.pid} onSelect={p => { setPort(""); void discover(p, ""); }} />
      </fieldset>
    </details>
    <TrafficPanel key={target ? target.pid + ":" + target.create_time : "active"} target={target}/>
    <details className="card">
      <summary>OpenAPI inventory and optional test requests</summary>
      <p className="muted">Use the published catalog to inspect routes and configure synthetic GET checks.</p>
      {error && <div className="banner warn" role="status">{error}</div>}
      {busy && <div role="status">Finding OpenAPI for PID {target?.pid}…</div>}
      <fieldset disabled={running || busy} style={{border:0,padding:0,margin:"8px 0"}}>
        <form className="row" style={{marginTop:10}} onSubmit={e => {e.preventDefault(); if (target) void discover(target, port);}}>
          <label>OpenAPI path <input value={schema} onChange={e => {setSchema(e.target.value);setCatalog(undefined);}} required /></label>
          <label>Port <input type="number" min={1} max={65535} placeholder="Automatic" value={port}
            onChange={e => {setPort(e.target.value);setCatalog(undefined);}} /></label>
          <button className="btn" disabled={busy || !target}>Discover routes</button>
        </form>
      </fieldset>
    </details>
    {target && target.compatible !== false && <section className="card row">
      {isRunning(profiling.session) ? <Link className="btn" to="/live">Open live profiler</Link> :
        <button className="btn" disabled={profiling.busy || !profiling.sampler?.ready ||
          profiling.config.pid !== target.pid || profiling.config.provider !== "tachyon"} onClick={() => {
            void profiling.start();
            nav("/live");
          }}>Profile PID {target.pid}</button>}
      <span className="muted">Tachyon records process-wide stacks, CPU and memory. HTTP probe snapshots measure route response time separately.</span>
    </section>}
    {catalog && <section className="sheet">
      <div className="row between sheet-head">
        <h2>{catalog.application} · port {catalog.port}</h2>
        {running ? <button className="btn danger" disabled={stopping} onClick={() => {
          cancel.current = true;
          setStopping(true);
        }}>{stopping ? "Stopping…" : "Stop monitoring"}</button> :
          <button className="btn primary" disabled={!selected.length} onClick={monitor}>Start monitoring</button>}
      </div>
      <div className="sheet-foot">
        Select up to eight GET routes that are safe to call repeatedly. This view saves up to 12 snapshots with a five-second pause between checks.
        {catalog.omitted > 0 && " " + catalog.omitted + " more operations exceeded the inventory limit."}
      </div>
      {running && <div className="sheet-foot" role="status">Monitoring selected routes…</div>}
      <div className="table-wrap"><table className="data">
        <thead><tr><th>Method</th><th>Route</th><th>Probe</th><th>Last result</th><th className="num">Headers (ms)</th></tr></thead>
        <tbody>{catalog.routes.map(row => {
          const operation = row.method + " " + row.path;
          const result = latest?.endpoints.find(e => e.endpoint === operation)?.observations[0];
          const checked = selected.includes(row.path);
          return <tr key={operation}><td>{row.method}</td><td><code>{row.path}</code></td><td>
            {row.eligible ? <input type="checkbox" aria-label={"Monitor " + operation} checked={checked}
              disabled={running || (selected.length >= 8 && !checked)} onChange={() => setSelected(prev =>
                checked ? prev.filter(path => path !== row.path) : [...prev, row.path])}/> : <span className="muted">Inventory only</span>}
            </td><td>{result ? result.status || "No response" : "—"}</td>
            <td className="num">{result ? result.ms.toFixed(1) : "—"}</td></tr>;
        })}</tbody>
      </table></div>
      {!catalog.routes.length && <Empty title="No operations published"/>}
      <div className="sheet-foot">{catalog.routes.length} documented operations</div>
    </section>}
    {!!snapshots.length && <section className="card">
      <h3>Saved probe snapshots</h3>
      <div className="row">{snapshots.map(s => <Link className="btn" key={s.id}
        to={"/?report=" + s.id}>{fmtTime(s.created_at)}</Link>)}</div>
    </section>}
  </Page>;
}
