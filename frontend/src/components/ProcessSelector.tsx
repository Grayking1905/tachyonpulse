import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "../api/client";
import { useProfiling } from "../hooks/useProfiling";
import type { ProcessInfo } from "../types/profile";

const compat = (p: ProcessInfo) =>
  p.compatible === true ? <span className="badge ok">compatible</span>
  : p.compatible === false ? <span className="badge err" title={p.note ?? ""}>{p.likely_launcher ? "launcher" : "incompatible"}</span>
  : <span className="badge warn" title="Version could not be verified">unverified</span>;

export function ProcessSelector({ onSelect, selectedPid }: { onSelect?: (p: ProcessInfo) => void; selectedPid?: number } = {}) {
  const { config, setConfig } = useProfiling();
  const [rows, setRows] = useState<ProcessInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      setRows((await api.get<{ processes: ProcessInfo[] }>("/api/processes")).processes);
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  return (
    <div>
      <div className="row" style={{ marginBottom: 8 }}>
        <button type="button" className="btn" onClick={load} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button>
        <span className="muted small">Only Python processes owned by your user are listed. Visibility is not authorization to profile.</span>
      </div>
      {err && <div className="banner err">{err}</div>}
      {!err && !rows.length && !loading && <div className="muted">No Python processes found.</div>}
      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th></th><th>PID</th><th>Python</th><th>Status</th><th>Command</th></tr></thead>
            <tbody>
              {rows.map((p) => {
                const selected = onSelect ? selectedPid === p.pid : config.pid === p.pid && config.createTime === p.create_time;
                return (
                  <tr key={`${p.pid}-${p.create_time}`} className={selected ? "selected" : ""}>
                    <td>
                      <input type="radio" name="target" aria-label={`Select PID ${p.pid}`} checked={selected}
                             disabled={p.likely_launcher || (!onSelect && p.compatible === false)}
                             onChange={() => {
                               setConfig({ provider: "tachyon", pid: p.pid, createTime: p.create_time,
                                           confirmUnverified: p.compatible === null });
                               onSelect?.(p);
                             }} />
                    </td>
                    <td className="mono">{p.pid}</td>
                    <td>{p.python_version ?? "?"}</td>
                    <td>{compat(p)}</td>
                    <td className="mono muted" title={p.cmdline}>{p.cmdline.slice(0, 80)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
