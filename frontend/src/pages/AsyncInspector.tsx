import { Empty, Page, SyntheticBanner } from "../components/common";
import { FlameGraph } from "../components/FlameGraph";
import { useProfiling } from "../hooks/useProfiling";

export default function AsyncInspector() {
  const { shown: s } = useProfiling();
  const t = s?.tasks;

  return (
    <Page title="Async Inspector" sub="Logical call paths below each asyncio task, as reported by the profiler's async-aware mode. Task identity is preserved as given; nothing is inferred.">
      {s?.synthetic && <SyntheticBanner />}
      {!s && <Empty title="No data yet">Start a session in an async mode.</Empty>}
      {s && !t?.available && (
        <Empty title="No task markers in this capture">
          {t?.note} Current mode: <b>{s.mode}</b>. Choose “Async: running tasks” or “Async: all tasks” on the Capture tab.
        </Empty>
      )}
      {s && t?.available && (
        <>
          <div className="banner">{t.note}</div>
          <div className="grid cols-2">
            <section className="card">
              <h3>Tasks ({t.task_count})</h3>
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Task</th><th className="num">Samples</th><th className="num">Share</th><th>Top frame</th></tr></thead>
                  <tbody>
                    {t.tasks.map((r) => (
                      <tr key={r.name}>
                        <td className="mono">{r.name}</td>
                        <td className="num">{r.samples.toLocaleString()}</td>
                        <td className="num">{r.share_pct}%</td>
                        <td>{r.top_leaf}<div className="muted small mono">{r.top_leaf_location}</div></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted small">Task names are per-request and unstable across runs, so comparisons ignore them.</p>
            </section>
            <section className="card">
              <h3>Await chain (logical stack)</h3>
              <FlameGraph root={t.tree} unit="samples, async logical stacks" ariaLabel="Async logical call tree" />
            </section>
          </div>
        </>
      )}
    </Page>
  );
}
