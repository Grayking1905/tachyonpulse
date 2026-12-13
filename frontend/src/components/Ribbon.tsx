import { useState, type ReactNode } from "react";
import { useTheme, type ThemePreference } from "../theme/ThemeProvider";
import { isRunning, useProfiling } from "../hooks/useProfiling";
import { Icon } from "./Icon";
import type { CaptureMode } from "../types/profile";

type Tab = "home" | "capture" | "view";

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rgroup" role="group" aria-label={title}>
      <div className="rgroup-body">{children}</div>
      <div className="rgroup-title">{title}</div>
    </div>
  );
}

function Btn(props: { icon: string; label: string; onClick?: () => void; disabled?: boolean; kind?: string; pressed?: boolean; title?: string }) {
  return (
    <button className={`rbtn ${props.kind ?? ""}`} onClick={props.onClick} disabled={props.disabled}
            aria-pressed={props.pressed} title={props.title ?? props.label}>
      <Icon name={props.icon} size={22} />
      <span>{props.label}</span>
    </button>
  );
}

export function Ribbon() {
  const [tab, setTab] = useState<Tab>("home");
  const p = useProfiling();
  const { preference, setPreference } = useTheme();
  const running = isRunning(p.session);
  const target = p.shown;
  const needsPid = p.config.provider === "tachyon" && !p.config.pid;
  const themeBtn = (v: ThemePreference, icon: string, label: string) => (
    <Btn key={v} icon={icon} label={label} pressed={preference === v} onClick={() => setPreference(v)} />
  );

  return (
    <>
      <div className="tabs" role="tablist" aria-label="Ribbon tabs">
        {(["home", "capture", "view"] as Tab[]).map((t) => (
          <button key={t} className="tab" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
            {t[0].toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>
      <div className="ribbon" role="tabpanel">
        {tab === "home" && (
          <>
            <Group title="Session">
              <Btn icon="play" label="Start" kind="primary" onClick={p.start} disabled={running || p.busy || needsPid}
                   title={needsPid ? "Pick a target process on the Capture tab first" : "Start profiling"} />
              <Btn icon="stop" label="Stop" kind="danger" onClick={p.stop} disabled={!running || p.busy} />
            </Group>
            <Group title="Profile">
              <Btn icon="save" label="Save" onClick={() => void p.saveSnapshot()} disabled={!target} />
              <Btn icon="html" label="Export HTML" onClick={() => void p.exportReport("html")} disabled={!target} />
              <Btn icon="json" label="Export JSON" onClick={() => void p.exportReport("json")} disabled={!target} />
            </Group>
            <Group title="Theme">
              {themeBtn("light", "sun", "Light")}
              {themeBtn("dark", "moon", "Dark")}
              {themeBtn("system", "auto", "System")}
            </Group>
          </>
        )}
        {tab === "capture" && (
          <>
            <Group title="Target">
              <label className="rfield">Source
                <select value={p.config.provider} disabled={running}
                        onChange={(e) => p.setConfig({ provider: e.target.value as "demo" | "tachyon" })}>
                  <option value="demo">Demo (synthetic)</option>
                  <option value="tachyon">Real process (Tachyon)</option>
                </select>
              </label>
              {p.config.provider === "demo" ? (
                <label className="rfield">Scenario
                  <select value={p.config.scenario} disabled={running}
                          onChange={(e) => p.setConfig({ scenario: e.target.value as "baseline" | "regressed" })}>
                    <option value="baseline">Baseline</option>
                    <option value="regressed">Regressed</option>
                  </select>
                </label>
              ) : (
                <div className="rfield">PID<b style={{ color: "var(--text)", fontSize: 14 }}>{p.config.pid ?? "none selected"}</b>
                  <span>choose on Overview</span></div>
              )}
            </Group>
            <Group title="Sampling">
              <label className="rfield">Mode
                <select value={p.config.mode} disabled={running}
                        onChange={(e) => p.setConfig({ mode: e.target.value as CaptureMode })}>
                  <option value="async">Async: running tasks</option>
                  <option value="async_all">Async: all tasks</option>
                  <option value="threads">Threads: wall clock</option>
                  <option value="cpu">Threads: CPU</option>
                </select>
              </label>
              <label className="rfield">Rate
                <select value={p.config.rate} disabled={running} onChange={(e) => p.setConfig({ rate: e.target.value })}>
                  {["500hz", "1khz", "2khz"].map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
              </label>
              <label className="rfield">Window (s)
                <input type="number" min={1} max={60} value={p.config.windowSeconds} disabled={running} style={{ width: 70 }}
                       onChange={(e) => p.setConfig({ windowSeconds: Math.min(60, Math.max(1, Number(e.target.value) || 2)) })} />
              </label>
            </Group>
            <Group title="Detection">
              <label className="rfield">Blocker threshold (ms)
                <input type="number" min={1} max={5000} value={p.config.thresholdMs} disabled={running} style={{ width: 90 }}
                       onChange={(e) => p.setConfig({ thresholdMs: Math.max(1, Number(e.target.value) || 20) })} />
              </label>
            </Group>
          </>
        )}
        {tab === "view" && (
          <>
            <Group title="Theme">
              {themeBtn("light", "sun", "Light")}
              {themeBtn("dark", "moon", "Dark")}
              {themeBtn("system", "auto", "System")}
            </Group>
            <Group title="Live data">
              <Btn icon="reset" label="Back to live" onClick={p.closeViewing} disabled={!p.viewing} />
            </Group>
          </>
        )}
      </div>
    </>
  );
}
