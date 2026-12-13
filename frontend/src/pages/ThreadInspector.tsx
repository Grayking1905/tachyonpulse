import { useState } from "react";
import { Empty, Page, SyntheticBanner } from "../components/common";
import { useProfiling } from "../hooks/useProfiling";

const clean = (l: string) => l.replace(/ \(.*\)$/, "");

export default function ThreadInspector() {
  const { shown: s } = useProfiling();
  const [selected, setSelected] = useState<string | null>(null);
  const v = s?.threads;
  const current = v?.threads.find((t) => t.thread_id === selected) ?? v?.threads[0];

  return (
    <Page title="Thread Inspector" sub="Python stacks per OS thread, using the thread IDs reported by the profiler. Wall-clock capture includes sleeping and waiting threads.">
      {s?.synthetic && <SyntheticBanner />}
      {!s || !v?.available ? (
        <Empty title="No thread data yet">Start a session. Thread tables work in every mode.</Empty>
      ) : (
        <>
          <div className="banner">{v.note}{s.mode.startsWith("async") ? " Async modes only observe the event-loop thread; use Threads mode to see workers." : ""}</div>
          <div className="grid cols-2">
            <section className="card">
              <h3>Threads ({v.thread_count})</h3>
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Thread</th><th className="num">Samples</th><th className="num">Share</th><th>Top frame</th></tr></thead>
                  <tbody>
                    {v.threads.map((t) => (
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
