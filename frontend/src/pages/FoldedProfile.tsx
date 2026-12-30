import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { Page, modeLabel } from "../components/common";
import { FoldedParseError, parseFolded, type FoldedProfile as Parsed } from "../components/folded";
import { StaticFlameGraph } from "../components/StaticFlameGraph";
import { useProfiling } from "../hooks/useProfiling";
import type { CaptureMode, ProfileMeta } from "../types/profile";

const MAX_FILE_BYTES = 20 * 1024 * 1024;

export default function FoldedProfile() {
  const { session } = useProfiling();
  const [options, setOptions] = useState<ProfileMeta[]>([]);
  const [text, setText] = useState("");
  const [source, setSource] = useState("");
  const [parsed, setParsed] = useState<Parsed | null>(null);
  const [search, setSearch] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", mode: "cpu" as CaptureMode, rate_hz: 1000, duration_seconds: 10 });

  useEffect(() => {
    (async () => {
      const list = (await api.get<{ profiles: ProfileMeta[] }>("/api/profiles/saved")).profiles;
      const recent = session ? (await api.get<{ profiles: ProfileMeta[] }>(`/api/sessions/${session.id}/profiles?limit=20`)).profiles : [];
      const seen = new Set<string>();
      setOptions([...list, ...recent].filter((p) => !seen.has(p.id) && seen.add(p.id)));
    })().catch((e) => setErr(errorMessage(e)));
  }, [session]);

  const load = useCallback((body: string, from: string) => {
    setErr(null); setSaved(null);
    try {
      setParsed(parseFolded(body));
      setText(body);
      setSource(from);
    } catch (e) {
      setParsed(null);
      setErr(e instanceof FoldedParseError ? e.message : String(e));
    }
  }, []);

  const openStored = async (id: string) => {
    if (!id) return;
    try { load(await api.text(`/api/profiles/${id}/folded`), `stored profile ${id}`); }
    catch (e) { setErr(errorMessage(e)); }
  };
  const openFile = async (file?: File) => {
    if (!file) return;
    if (file.size > MAX_FILE_BYTES) { setErr("File is larger than 20 MB."); return; }
    load(await file.text(), file.name);
    setForm((f) => ({ ...f, name: f.name || file.name.replace(/\.[^.]+$/, "").slice(0, 80) }));
  };
  const store = async () => {
    try {
      const r = await api.post<{ profile_id: string }>("/api/profiles/import", { ...form, folded: text });
      setSaved(r.profile_id);
    } catch (e) { setErr(errorMessage(e)); }
  };

  return (
    <Page title="Folded Profile" sub="Static folded-stack profiles drawn with d3-flame-graph. Open a stored profile, or a .collapsed / .folded file from Tachyon (attach --collapsed), py-spy or perf.">
      <section className="card">
        <div className="row">
          <label>Stored profile <select defaultValue="" onChange={(e) => void openStored(e.target.value)} style={{ minWidth: 240 }}>
            <option value="">Select.</option>
            {options.map((o) => <option key={o.id} value={o.id}>{o.name ?? `#${o.sequence}`} · {modeLabel[o.mode] ?? o.mode}</option>)}
          </select></label>
          <label>Folded file <input type="file" accept=".collapsed,.folded,.txt,text/plain" aria-label="Open folded file"
            onChange={(e) => void openFile(e.target.files?.[0])} /></label>
          <input type="search" placeholder="Search frames" aria-label="Search frames" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <details style={{ marginTop: 8 }}>
          <summary>Paste folded text</summary>
          <textarea aria-label="Folded text" rows={5} style={{ width: "100%", marginTop: 6 }} placeholder="main;handler;work 42"
            onChange={(e) => setText(e.target.value)} value={text} />
          <button className="btn small" disabled={!text.trim()} onClick={() => load(text, "pasted text")}>Draw</button>
        </details>
      </section>
      {err && <div className="banner err" role="alert">{err}</div>}
      {parsed && <div className="muted small">{source}: {parsed.total.toLocaleString()} samples in {parsed.stacks.toLocaleString()} stacks</div>}
      <section className="card"><StaticFlameGraph root={parsed?.root ?? null} search={search} ariaLabel="Static flame graph" /></section>
      {parsed && !source.startsWith("stored") && (
        <section className="card">
          <h3>Save for comparison</h3>
          <p className="muted small">Store this profile (for example as "Commit A") to compare it with another one in Differential.</p>
          <div className="row">
            <label>Name <input value={form.name} maxLength={80} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label>Mode <select value={form.mode} onChange={(e) => setForm({ ...form, mode: e.target.value as CaptureMode })}>
              {Object.entries(modeLabel).map(([m, l]) => <option key={m} value={m}>{l}</option>)}</select></label>
            <label>Rate (Hz) <input type="number" min={1} max={20000} value={form.rate_hz} onChange={(e) => setForm({ ...form, rate_hz: Number(e.target.value) })} style={{ width: 90 }} /></label>
            <label>Duration (s) <input type="number" min={0.1} step={0.1} value={form.duration_seconds} onChange={(e) => setForm({ ...form, duration_seconds: Number(e.target.value) })} style={{ width: 90 }} /></label>
            <button className="btn primary" disabled={!form.name.trim()} onClick={store}>Save profile</button>
          </div>
          {saved && <div className="banner">Saved. <Link to={`/diff?current=${saved}`}>Compare it in Differential</Link></div>}
        </section>
      )}
    </Page>
  );
}
