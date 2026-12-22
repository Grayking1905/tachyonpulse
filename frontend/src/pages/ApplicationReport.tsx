import { useEffect, useRef, useState } from "react";
import { api, errorMessage } from "../api/client";
import { Empty, fmtTime } from "../components/common";
import { Icon } from "../components/Icon";
import { Link } from "react-router-dom";

type Level = "Critical" | "Review" | "Normal";
interface RequestRow {
  captured_at: string; status: number; ms: number; samples: number; stack: string[];
}
interface Endpoint {
  endpoint: string; count: number; errors: number; client_errors: number; level: Level;
  p50: number; p95: number; p99: number; maximum: number; anomaly: number | null;
  probe_errors?: number;
  samples: number; sampled_ms: number; sampled_at: string; leaf: string | null;
  functions?: { frame: string; samples: number }[];
  stack: string[]; advice: string; observations: RequestRow[];
}
interface Saved { id: string; created_at: string; application: string }
interface Report extends Saved {
  endpoints: Endpoint[]; requests: number; errors: number; p95: number; average: number;
  model: string | null; discarded: number; uncovered: string[]; source: string;
}
type Sort = "endpoint" | "count" | "p95" | "errors" | "anomaly" | "level";
const time = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const levels: Level[] = ["Critical","Review","Normal"];

function Priority({level}: {level: Level}) {
  return <span className={"priority " + level}><i/>{level}</span>;
}

function Inspector({row}: {row: Endpoint}) {
  const [tab, setTab] = useState("Analysis");
  const [request, setRequest] = useState<RequestRow|null>(null);
  return <aside className="inspector sheet">
    <div className="row between"><h2><code>{row.endpoint}</code></h2><Priority level={row.level}/></div>
    <div className="inspector-tabs">
      {["Analysis", "Requests"].map(label => <button key={label} aria-pressed={tab===label}
        onClick={()=>setTab(label)}>{label}{label==="Requests" && " ("+row.count+")"}</button>)}
    </div>
    {tab === "Analysis" ? <>
      <h3>Response time</h3>
      <div className="latencies">{(["p50","p95","p99"] as const).map(k=>
        <div key={k}>{k}<b>{time(row[k])} ms</b></div>)}</div>
      {row.count < 20 && <p className="muted small">Only {row.count} request{row.count===1?"":"s"} recorded. Tail percentiles may be unstable.</p>}
      <h3>Where to look</h3>
      {row.leaf && <code className="leaf">{row.leaf}</code>}
      <p>{row.advice}</p>
      <h3>Local anomaly score</h3>
      {row.anomaly == null ? <p>At least five observed endpoints are required.</p> :
        <><div className="score"><meter min={0} max={1} value={row.anomaly}/><b>{row.anomaly.toFixed(3)}</b></div>
        <p className="small muted">Higher scores indicate more unusual behavior relative to other endpoints in this recording.</p></>}
      <h3>Most sampled request</h3>
      <p className="small muted">{fmtTime(row.sampled_at)} · {row.samples} sample{row.samples===1?"":"s"} · ~{time(row.sampled_ms)} ms active</p>
      {row.stack.length ? <ol className="call-path">{row.stack.map((f,i)=><li key={i}><code>{f}</code></li>)}</ol>
        : <p className="muted">No active Python stack captured.</p>}
      {!!row.functions?.length && <>
        <h3>Functions across requests</h3>
        <ul className="call-path">{row.functions.map(f => <li key={f.frame}>
          <code>{f.frame}</code> · {f.samples} samples
        </li>)}</ul>
      </>}
    </> : <>
      <p>{row.errors} server errors · {row.client_errors} client errors
        {!!row.probe_errors && " · " + row.probe_errors + " probes without a response"}</p>
      <div className="table-wrap"><table className="data">
        <thead><tr><th>Recorded</th><th>HTTP</th><th className="num">Time (ms)</th></tr></thead>
        <tbody>{row.observations.map((r,i)=><tr key={i} className={r===request?"selected":""}>
          <td><button className="link" onClick={()=>setRequest(r)}>{new Date(r.captured_at).toLocaleTimeString()}.{new Date(r.captured_at).getMilliseconds().toString().padStart(3,"0")}</button></td>
          <td>{r.status || "No response"}</td><td className="num">{time(r.ms)}</td>
        </tr>)}</tbody>
      </table></div>
      {request && <><h3>{request.samples} sample{request.samples===1?"":"s"}</h3>
      <pre className="request-path">{request.stack.join("\n") || "No active stack captured."}</pre></>}
    </>}
  </aside>;
}

export default function ApplicationReport() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [report, setReport] = useState<Report|null>(null);
  const [saved, setSaved] = useState<Saved[]>([]);
  const [selected, setSelected] = useState("");
  const [term, setTerm] = useState("");
  const [filter, setFilter] = useState("All");
  const [sort, setSort] = useState<Sort>("level");
  const [asc, setAsc] = useState(true);
  const [busy, setBusy] = useState("Loading reports…");
  const [error, setError] = useState("");
  const [file, setFile] = useState<File|null>(null);
  const [example, setExample] = useState(true);
  const [detail, setDetail] = useState(false);
  const show = (r: Report) => {
    setReport(r); setTerm(""); setFilter("All"); setSelected(r.endpoints[0].endpoint);
    setSort("level"); setAsc(true); setDetail(false);
  };
  useEffect(()=>{
    let active=true;
    async function load() {
      try {
        const rows=(await api.get<{reports:Saved[]}>("/api/reports?kind=applications")).reports;
        if (!active) return;
        setSaved(rows);
        const requested = new URLSearchParams(location.search).get("report");
        const id = requested && /^app_[0-9a-f]{12}$/.test(requested) ? requested : rows[0]?.id;
        if (id) {
          const r=await api.get<Report>("/api/reports/"+id);
          if(active) show(r);
        }
      } catch(e) { if(active) setError(errorMessage(e)); }
      finally { if(active) setBusy(""); }
    }
    void load();
    return ()=>{active=false;};
  },[]);
  const open = async (id:string) => {
    setBusy("Opening report…");setError("");
    try { show(await api.get<Report>("/api/reports/"+id)); }
    catch(e) { setError(errorMessage(e)); }
    finally { setBusy(""); }
  };
  const generate = async () => {
    dialog.current?.close();
    setError(""); setBusy(example ? "Recording nine local routes, including a five-second hang…" : "Analyzing recording…");
    try {
      if(!example && (!file || file.size>10*1024*1024)) throw new Error("Select a recording up to 10 MB.");
      const body = example ? {source:"example"} : {source:"import",recording:JSON.parse(await file!.text())};
      const r=await api.post<Report>("/api/reports",body);
      setSaved(old=>[{id:r.id,application:r.application,created_at:r.created_at},...old]);
      show(r);
    } catch(e) { setError(e instanceof SyntaxError ? "The selected file is not valid JSON." :
      !example && errorMessage(e).includes("INVALID_REQUEST") ? "Choose a RouteRecorder file with at least one completed request." : errorMessage(e)); }
    finally { setBusy(""); }
  };
  const download = async (format:"json"|"html") => {
    if(!report) return;
    try { await api.download("/api/reports/"+report.id+"?export="+format,report.id+"."+format); }
    catch(e) { setError(errorMessage(e)); }
  };
  const items=report?.endpoints ?? [];
  const first = items.find(r=>r.level!=="Normal");
  const visible=items.filter(r=>(filter==="All" || r.level===filter) && r.endpoint.toLowerCase().includes(term.toLowerCase()))
    .sort((a,b)=>{
      const delta=sort==="level" ? levels.indexOf(a.level)-levels.indexOf(b.level)
        : sort==="endpoint" ? a.endpoint.localeCompare(b.endpoint) : (a[sort]??0)-(b[sort]??0);
      return asc ? delta : -delta;
    });
  const focus=visible.find(r=>r.endpoint===selected) ?? visible[0];
  const max=Math.max(1,...items.map(r=>r.p95));
  const header=(key:Sort,label:string)=> <th aria-sort={sort===key ? (asc?"ascending":"descending"):"none"}>
    <button onClick={()=>{setSort(key);setAsc(sort===key?!asc:key==="endpoint"||key==="level");}}>
      {label}{key===sort && (asc?" ↑":" ↓")}
    </button></th>;
  return <div className="stack application-report">
    <div className="row between">
      <h1 className="page-title">API performance</h1>
      <div className="row">
        <Link className="btn" to="/monitor"><Icon name="pulse"/>Monitor by PID</Link>
        <button className="btn" disabled={!report} onClick={()=>download("json")}><Icon name="json"/>JSON</button>
        <button className="btn" disabled={!report} onClick={()=>download("html")}><Icon name="down"/>HTML</button>
        <button className="btn primary" disabled={!!busy} onClick={()=>dialog.current?.showModal()}><Icon name="report"/>Generate report</button>
      </div>
    </div>
    <dialog className="capture" ref={dialog} aria-labelledby="generate-title">
      <form className="stack" onSubmit={e=>{e.preventDefault(); void generate();}}>
        <h1 id="generate-title" className="page-title">Generate application report</h1>
        <div className="row">
          <button type="button" className={"btn "+(example?"selected":"")} onClick={()=>setExample(true)}>Run local example</button>
          <button type="button" className={"btn "+(!example?"selected":"")} onClick={()=>setExample(false)}>Import recording</button>
        </div>
        {example ? <p>Start an isolated Python service, exercise nine HTTP routes and save the results. The test includes a deliberate five-second hang and takes about 15 seconds.</p> : <>
          <label>RouteRecorder JSON · 10 MB maximum<input type="file" accept=".json" required onChange={e=>setFile(e.target.files?.[0]??null)}/></label>
          <details><summary>Record your own ASGI app</summary>
            <p>Wrap the app after registering its routes. Use a single worker. Stop it gracefully after exercising the endpoints, then import the output file.</p>
            <pre className="request-path">{'from tachyonpulse.recorder import RouteRecorder\napp = RouteRecorder(app, name="My service", output="routes.json")'}</pre>
          </details>
        </>}
        <div className="muted">Analysis runs locally. No AI provider or key is configured.</div>
        <div className="row"><button className="btn primary" disabled={!!busy}>{example?"Run example":"Analyze recording"}</button>
        <button type="button" className="btn" onClick={()=>dialog.current?.close()}>Cancel</button></div>
      </form>
    </dialog>
    {busy && <div role="status" className="row work"><progress/>{busy}</div>}
    {error && <div role="alert" className="banner err">{error}</div>}
    {!report && !busy && <Empty title="No application report yet">Use Generate report to run the local service or import a RouteRecorder file.</Empty>}
    {report && <>
      <div className="row source-row">
        <label>Recording <select aria-label="Recording" value={report.id} disabled={!!busy} onChange={e=>open(e.target.value)}>
          {saved.map(s=><option key={s.id} value={s.id}>{s.application} · {fmtTime(s.created_at)}</option>)}
        </select></label>
        <span className="muted">{report.source==="pid_traffic"?"Live PID traffic":report.source==="pid_probe"?
          "PID probe · time to response headers":report.source==="example"?"Local example":"Imported recording"}</span>
        <span className="muted">{report.model ?? "Insufficient routes for scoring"}</span>
      </div>
      {(report.discarded>0 || report.uncovered.length>0) && <div className="banner warn">
        {report.discarded>0 && report.discarded+" earlier requests omitted. "}
        {report.uncovered.length>0 && "No traffic recorded for "+report.uncovered.join(", ")}
      </div>}
      <div className="summary-strip">
        <div>Endpoints<strong>{items.length}</strong></div>
        <div>Requests<strong>{report.requests.toLocaleString()}</strong></div>
        <div>p95 latency<strong>{time(report.p95)} <small>ms</small></strong></div>
        <div>Server errors<strong>{report.errors}</strong></div>
        <div>Needs review<strong className="attention">{items.filter(r=>r.level!=="Normal").length} <small>of {items.length}</small></strong></div>
      </div>
      {first && <div className="first-finding">
        <strong>Investigate first</strong>
        <button className="link" onClick={()=>{setTerm("");setFilter("All");setSelected(first.endpoint);setDetail(true);}}>{first.endpoint}</button>
        <span>{first.probe_errors ? "Probe did not receive an HTTP response" :
          first.errors ? first.errors+" server error"+(first.errors===1?"":"s") : "p95 of "+time(first.p95)+" ms"}
          {first.leaf && first.samples>0 && <> · Sampled in <code>{first.leaf}</code></>}</span>
      </div>}
      <div className="analysis-layout">
        <section className="sheet endpoint-sheet">
          <div className="row sheet-head">
            <h2>Endpoints</h2>
            <input type="search" placeholder="Filter endpoints" aria-label="Filter endpoints" value={term} onChange={e=>setTerm(e.target.value)}/>
            <select aria-label="Filter priority" value={filter} onChange={e=>setFilter(e.target.value)}>
              {["All",...levels].map(v=><option key={v} value={v}>{v==="All"?"All priorities":v}</option>)}
            </select>
          </div>
          <div className="table-wrap"><table className="data route-grid">
            <thead><tr>{header("endpoint","Endpoint")}{header("level","Priority")}{header("count","Calls")}
              {header("p95","p95 (ms)")}{header("errors","5xx")}{header("anomaly","Outlier")}</tr></thead>
            <tbody>{visible.map(r=><tr key={r.endpoint} className={r===focus?"selected":""} onClick={()=>{setSelected(r.endpoint);setDetail(true);}}>
              <td><button className="route-name" title={r.endpoint}><span>{r.endpoint.split(" ")[0]}</span>{r.endpoint.slice(r.endpoint.indexOf(" ")+1)}</button></td>
              <td><Priority level={r.level}/></td><td className="num">{r.count}</td>
              <td><div className="bar-cell"><span className="bar-track"><i style={{width:(100*r.p95/max)+"%"}}/></span>{time(r.p95)}</div></td>
              <td className="num">{r.errors}</td><td className="num">{r.anomaly?.toFixed(3)??"—"}</td>
            </tr>)}</tbody>
          </table></div>
          {!focus && <Empty title="No endpoints match the filter"/>}
          <div className="row between sheet-foot"><span>{visible.length} of {items.length} endpoints</span>
            {focus && <button className="link details-link" onClick={()=>setDetail(!detail)}>{detail?"Close details":"View details"}</button>}
          </div>
        </section>
        {focus && <div className={detail?"details-wrap opened":"details-wrap"}>
          <button className="btn close-inspector" onClick={()=>setDetail(false)}>Back to endpoints</button>
          <Inspector key={report.id+focus.endpoint} row={focus}/>
        </div>}
      </div>
      <details className="method"><summary>How priorities and scores are calculated</summary>
        <p>Critical means a 5xx response, a failed probe, or p95 of at least 1 second. Review means p95 of at least 250 ms or estimated active work of at least 20 ms in the most sampled request.</p>
        <p>The local Isolation Forest compares p95, estimated active time and server error rate across five or more endpoints. Scores are relative, not probabilities. Sampled stacks suggest possible causes. Waiting, background work and short calls may be missed.</p>
      </details>
    </>}
  </div>;
}
