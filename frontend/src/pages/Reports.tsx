import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { Empty, Page, fmtTime } from "../components/common";
import { useProfiling } from "../hooks/useProfiling";

interface Report { id: string; profile_id: string; format: "html" | "json"; created_at: string }

export default function Reports() {
  const p = useProfiling();
  const [reports, setReports] = useState<Report[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setReports((await api.get<{ reports: Report[] }>("/api/reports")).reports); } catch (e) { setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const create = async (format: "html" | "json") => { await p.exportReport(format); await load(); };
  const download = async (r: Report) => {
    try { await api.download(`/api/reports/${r.id}`, `tachyonpulse-${r.id}.${r.format}`); } catch (e) { setErr(errorMessage(e)); }
  };
  const remove = async (r: Report) => {
    if (!confirm("Delete this export? This cannot be undone.")) return;
    try { await api.del(`/api/reports/${r.id}`); await load(); } catch (e) { setErr(errorMessage(e)); }
  };

  return (
    <Page title="Profile reports" sub="Export a single profiling window or reopen a previous export.">
      <Link to="/">View application reports by endpoint →</Link>
      {err && <div className="banner err">{err}</div>}
      <section className="card">
        <h3>Export the profile on screen</h3>
        {p.shown ? (
          <div className="row">
            <span className="muted">Snapshot #{p.shown.sequence}, {p.shown.total_samples.toLocaleString()} samples{p.shown.synthetic ? " (synthetic)" : ""}</span>
            <button className="btn primary" onClick={() => create("html")}>Download HTML</button>
            <button className="btn" onClick={() => create("json")}>Download JSON</button>
          </div>
        ) : <div className="muted">Capture or open a profile first.</div>}
      </section>
      <section className="card">
        <h3>Previous exports</h3>
        {!reports.length ? <Empty title="No reports yet" /> : (
          <div className="table-wrap"><table className="data">
            <thead><tr><th>Created</th><th>Format</th><th>Profile</th><th /></tr></thead>
            <tbody>{reports.map((r) => (
              <tr key={r.id}><td>{fmtTime(r.created_at)}</td><td><span className="badge">{r.format}</span></td>
                <td className="mono">{r.profile_id}</td>
                <td className="row"><button className="btn small" onClick={() => download(r)}>Download</button>
                  <button className="btn small danger" onClick={() => remove(r)}>Delete</button></td></tr>))}</tbody>
          </table></div>
        )}
      </section>
    </Page>
  );
}
