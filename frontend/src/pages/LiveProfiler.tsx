import { useState } from "react";
import { AlertList } from "../components/AlertPanel";
import { Empty, HotspotTable, Page, SyntheticBanner, modeLabel, unitText } from "../components/common";
import { FlameGraph } from "../components/FlameGraph";
import { Icon } from "../components/Icon";
import { useProfiling } from "../hooks/useProfiling";

export default function LiveProfiler() {
  const p = useProfiling();
  const [search, setSearch] = useState("");
  const [matches, setMatches] = useState(0);
  const s = p.shown;

  return (
    <Page title="Live Profiler" sub="Flame graph of the latest capture window. Widths show how often a call path was observed, not how long it ran.">
      {p.viewing && (
        <div className="banner">
          <div style={{ flex: 1 }}>Viewing window <b>#{p.viewing.sequence}</b> captured {new Date(p.viewing.captured_at).toLocaleString()}.</div>
          {p.session && <button className="btn small" onClick={p.closeViewing}>Back to session</button>}
        </div>
      )}
      {s?.synthetic && <SyntheticBanner />}
      {s?.status === "empty" && (
        <div className="banner warn">The last window contained no samples. The target may be idle, or the selected mode saw nothing running.</div>
      )}
      {s?.diagnostics?.filter((d) => !d.startsWith("SYNTHETIC")).map((d) => <div key={d} className="banner">{d}</div>)}

      {!s ? (
        <Empty title="Nothing captured yet">
          Choose New session to start profiling. The first snapshot arrives after one capture window.
        </Empty>
      ) : (
        <>
          <div className="row">
            <div className="row" style={{ position: "relative" }}>
              <Icon name="search" />
              <input type="search" placeholder="Search functions or files" aria-label="Search functions" value={search}
                     onChange={(e) => setSearch(e.target.value)} style={{ width: 260 }} />
            </div>
            {search && <span className="muted small">{matches} matching frame{matches === 1 ? "" : "s"} in view</span>}
            <span className="spacer" style={{ flex: 1 }} />
            <span className="badge">{modeLabel[s.mode]}</span>
            <span className="badge">{s.requested_sampling_rate_hz} Hz requested</span>
            {s.effective_sampling_rate_hz != null &&
              <span className="badge" title="Rate the sampler achieved; blocker time estimates use it">
                {Math.round(s.effective_sampling_rate_hz)} Hz measured</span>}
            <span className="badge">{s.duration_seconds}s window</span>
            <span className="badge">{s.total_samples.toLocaleString()} samples</span>
            <button className="btn small" onClick={() => void p.saveSnapshot()}>Save snapshot</button>
          </div>

          <section className="card">
            <FlameGraph root={s.flamegraph} search={search} unit={unitText(s.mode, s.measurement)} onMatchCount={setMatches}
                        ariaLabel={`Flame graph, ${s.total_samples} samples`} />
          </section>

          <div className="grid cols-2">
            <section className="card"><h3>Hotspots</h3><HotspotTable rows={s.hotspots} /></section>
            <section className="card">
              <h3>Potential blockers</h3>
              {!s.blocker_detection.available && <div className="muted small">{s.blocker_detection.reason}</div>}
              {s.blocker_detection.available && <AlertList alerts={s.alerts.slice(0, 3)} empty="No synchronous work above the threshold in this window." />}
            </section>
          </div>
        </>
      )}
    </Page>
  );
}
