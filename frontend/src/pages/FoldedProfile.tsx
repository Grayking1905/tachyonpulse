import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "../api/client";
import { Page, modeLabel } from "../components/common";
import { FoldedParseError, parseFolded, type FoldedProfile as Parsed } from "../components/folded";
import { StaticFlameGraph } from "../components/StaticFlameGraph";
import { useProfiling } from "../hooks/useProfiling";
import type { ProfileMeta } from "../types/profile";

const MAX_FILE_BYTES = 20 * 1024 * 1024;

export default function FoldedProfile() {
  const { session } = useProfiling();
  const [options, setOptions] = useState<ProfileMeta[]>([]);
  const [text, setText] = useState("");
  const [source, setSource] = useState("");
  const [parsed, setParsed] = useState<Parsed | null>(null);
  const [search, setSearch] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      const list = (await api.get<{ profiles: ProfileMeta[] }>("/api/profiles/saved")).profiles;
      const recent = session ? (await api.get<{ profiles: ProfileMeta[] }>(`/api/sessions/${session.id}/profiles?limit=20`)).profiles : [];
      const seen = new Set<string>();
      setOptions([...list, ...recent].filter((p) => !seen.has(p.id) && seen.add(p.id)));
    })().catch((e) => setErr(errorMessage(e)));
  }, [session]);

  const load = useCallback((body: string, from: string) => {
    setErr(null);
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
    </Page>
  );
}
