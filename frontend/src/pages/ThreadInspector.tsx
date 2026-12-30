import { useState } from "react";
import { Empty, Page, SyntheticBanner } from "../components/common";
import { FlameGraph } from "../components/FlameGraph";
import { useProfiling } from "../hooks/useProfiling";

const clean = (l: string) => l.replace(/ \(.*\)$/, "");

export default function ThreadInspector() {
  const { shown: s } = useProfiling();
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const v = s?.threads;
  const q = query.trim().toLowerCase();
  const rows = (v?.threads ?? []).filter((t) => !q || t.thread_id.includes(q)
    || t.stacks.some((st) => st.frames.some((f) => f.toLowerCase().includes(q))));
  const current = rows.find((t) => t.thread_id === selected) ?? rows[0];

  return (
    <Page title="Thread Inspector" sub="Python stacks per OS thread, using the thread IDs reported by the profiler. Wall-clock capture includes sleeping and waiting threads.">
      {s?.synthetic && <SyntheticBanner />}
      {!s || !v?.available ? (
        <Empty title="No thread data yet">Start a session. Thread tables work in every mode.</Empty>
      ) : (
        <>
          <div className="banner">{v.note}
            {s.mode === "combined" ? " Combined mode: these thread stacks come from the same ticks as the await chains in Async Inspector."
              : s.mode.startsWith("async") ? " Async modes only observe the event-loop thread; use Threads or Async + threads mode to see workers." : ""}</div>
          {s.thread_flamegraph && <section className="card">
            <h3>All threads (same ticks as the async view)</h3>
            <FlameGraph root={s.thread_flamegraph} search={query} unit="samples, every OS thread" ariaLabel="Thread flame graph" />
          </section>}
          <div className="grid cols-2">
            <section className="card">
              <div className="row between"><h3>Threads ({v.thread_count})</h3>
                <input type="search" placeholder="Search frames or thread ID" aria-label="Search threads" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Thread</th><th className="num">Samples</th><th className="num">Share</th><th>Top frame</th></tr></thead>
                  <tbody>
                    {rows.map((t) => (
                      <tr key={t.thread_id} className={t.thread_id === current?.thread_id ? "selected" : ""}
                          onClick={() => setSelected(t.thread_id)} style={{ cursor: "pointer" }}>
                        <td className="mono"><button className="btn small" onClick={() => setSelected(t.thread_id)}>{t.thread_id}</button></td>
                        <td className="num">{t.samples.toLocaleString()}</td>
                        <td className="num">{t.share_pct}%</td>
                        <td>{t.top_leaf}<div className="muted small mono">{t.top_leaf_location}</div></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section className="card">
              <h3>Top stacks · thread {current?.thread_id}</h3>
              <div className="stack">
                {current?.stacks.map((st, i) => (
                  <details key={i} open={i === 0}>
                    <summary>{st.samples.toLocaleString()} samples · {clean(st.frames.at(-1) ?? "")}</summary>
                    <pre className="dump-text" style={{ maxHeight: 220 }}>{st.frames.map((f, d) => `${"  ".repeat(Math.min(d, 30))}${f}`).join("\n")}</pre>
                  </details>
                ))}
              </div>
            </section>
          </div>
        </>
      )}
    </Page>
  );
}
