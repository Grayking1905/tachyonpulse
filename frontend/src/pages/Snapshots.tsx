import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { Empty, Page, fmtTime, modeLabel } from "../components/common";
import { isRunning, useProfiling } from "../hooks/useProfiling";
import type { ProfileMeta, SessionInfo } from "../types/profile";

export default function Snapshots() {
  const p = useProfiling();
  const nav = useNavigate();
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [saved, setSaved] = useState<ProfileMeta[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<ProfileMeta[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setSessions((await api.get<{ sessions: SessionInfo[] }>("/api/sessions?limit=50")).sessions);
      setSaved((await api.get<{ profiles: ProfileMeta[] }>("/api/profiles/saved")).profiles);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void load(); }, [load, p.session?.status]);

  useEffect(() => {
    if (!selected) return;
    api.get<{ profiles: ProfileMeta[] }>(`/api/sessions/${selected}/profiles?limit=100`)
      .then((r) => setProfiles(r.profiles)).catch((e) => setErr(errorMessage(e)));
  }, [selected]);

  const open = async (id: string) => { await p.openProfile(id); nav("/live"); };
  const removeSession = async (s: SessionInfo) => {
    if (!confirm(`Delete this session and its ${s.sequence} stored window(s)? This cannot be undone.`)) return;
    try {
      await api.del(`/api/sessions/${s.id}`);
      if (selected === s.id) setSelected(null);
      await load();
    } catch (e) { setErr(errorMessage(e)); }
  };
  const removeProfile = async (id: string) => {
    if (!confirm("Delete this window? This cannot be undone.")) return;
    try {
      await api.del(`/api/profiles/${id}`);
      setProfiles((x) => x.filter((r) => r.id !== id));
      await load();
    } catch (e) { setErr(errorMessage(e)); }
  };
  const [merging, setMerging] = useState(false);
  const mergeSession = async (sessionId: string) => {
    setMerging(true); setErr(null);
    try {
      const r = await api.post<{ profile_id: string }>(`/api/sessions/${sessionId}/merge`);
      await load();
      await open(r.profile_id);
    } catch (e) { setErr(errorMessage(e)); } finally { setMerging(false); }
  };
  const save = async (id: string) => {
    try { await api.post(`/api/profiles/${id}/save`, { name: null }); await load(); setProfiles((x) => x.map((r) => (r.id === id ? { ...r, pinned: 1 } : r))); }
    catch (e) { setErr(errorMessage(e)); }
  };

  return (
    <Page title="Snapshots" sub="Session history and saved profiles. Opening a profile shows it on the Live Profiler without interrupting a running session.">
      {err && <div className="banner err">{err}</div>}
      <div className="grid cols-2">
        <section className="card">
          <h3>Sessions</h3>
          {!sessions.length ? <Empty title="No sessions yet" /> : (
            <div className="table-wrap"><table className="data">
              <thead><tr><th>Started</th><th>Source</th><th>Mode</th><th>Status</th><th className="num">Windows</th><th /></tr></thead>
              <tbody>{sessions.map((s) => (
                <tr key={s.id} className={s.id === selected ? "selected" : ""} onClick={() => setSelected(s.id)} style={{ cursor: "pointer" }}>
                  <td><button className="btn small" onClick={() => setSelected(s.id)}>{fmtTime(s.started_at ?? s.created_at)}</button></td>
                  <td>{s.synthetic ? <span className="badge synthetic">synthetic</span> : s.pid ? `PID ${s.pid}` : s.provider}
                    {s.provider === "merge" && <> <span className="badge">whole session</span></>}</td>
                  <td>{modeLabel[s.mode]}</td>
                  <td><span className={`badge ${s.status === "failed" ? "err" : s.status === "running" ? "ok" : ""}`} title={s.failure_reason ?? ""}>{s.failure_code ?? s.status}</span></td>
                  <td className="num">{s.sequence}</td>
                  <td><button className="btn small danger" disabled={isRunning(s)} aria-label={`Delete session ${s.id}`}
                    title={isRunning(s) ? "Stop the session first" : "Delete session"}
                    onClick={(e) => { e.stopPropagation(); void removeSession(s); }}>Delete</button></td>
                </tr>))}</tbody>
            </table></div>
          )}
        </section>
        <section className="card">
          <h3>{selected ? "Captured windows" : "Saved profiles"}</h3>
          {selected && !!profiles.length && <div className="row" style={{ marginBottom: 8 }}>
            <button className="btn primary small" disabled={merging} onClick={() => mergeSession(selected)}>
              {merging ? "Merging…" : "Whole session flame graph"}</button>
            <span className="muted small">Adds up every stored window into one saved profile you can open, compare and export.</span>
          </div>}
          {selected ? (
            !profiles.length ? <div className="muted">No windows stored for this session. Old unsaved windows are pruned.</div> : (
              <div className="table-wrap"><table className="data">
                <thead><tr><th>#</th><th>Captured</th><th className="num">Samples</th><th /></tr></thead>
                <tbody>{profiles.map((r) => (
                  <tr key={r.id}>
                    <td>{r.sequence}{r.pinned ? " ★" : ""}</td><td>{fmtTime(r.captured_at)}</td>
                    <td className="num">{r.total_samples.toLocaleString()}</td>
                    <td className="row"><button className="btn small" onClick={() => open(r.id)}>Open</button>
                      <button className="btn small" disabled={!!r.pinned} onClick={() => save(r.id)}>Save</button>
                      <button className="btn small danger" onClick={() => removeProfile(r.id)}>Delete</button></td>
                  </tr>))}</tbody>
              </table></div>
            )
          ) : !saved.length ? <div className="muted">Nothing saved yet. Use “Save snapshot” on the Live Profiler.</div> : (
            <div className="table-wrap"><table className="data">
              <thead><tr><th>Name</th><th>Captured</th><th className="num">Samples</th><th /></tr></thead>
              <tbody>{saved.map((r) => (
                <tr key={r.id}><td>{r.name ?? `#${r.sequence}`}{r.synthetic ? <> <span className="badge synthetic">synthetic</span></> : null}</td>
                  <td>{fmtTime(r.captured_at)}</td><td className="num">{r.total_samples.toLocaleString()}</td>
                  <td className="row"><button className="btn small" onClick={() => open(r.id)}>Open</button>
                    <button className="btn small danger" onClick={() => removeProfile(r.id)}>Delete</button></td></tr>))}</tbody>
            </table></div>
          )}
          {selected && <button className="btn small" style={{ marginTop: 8 }} onClick={() => setSelected(null)}>Show saved profiles</button>}
        </section>
      </div>
    </Page>
  );
}
