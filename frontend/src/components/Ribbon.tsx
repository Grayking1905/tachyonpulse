import { useRef } from "react";
import { useNavigate } from "react-router-dom";
import { isRunning, useProfiling } from "../hooks/useProfiling";
import { Icon } from "./Icon";
import { ProcessSelector } from "./ProcessSelector";
import { modeLabel } from "./common";
import type { CaptureMode } from "../types/profile";

export function Ribbon() {
  const p = useProfiling();
  const dialog = useRef<HTMLDialogElement>(null);
  const nav = useNavigate();
  const c = p.config;
  const demo = c.provider === "demo";

  if (isRunning(p.session)) return <button className="btn danger" disabled={p.busy} onClick={p.stop}>
    <Icon name="stop" /> Stop session
  </button>;
  return <>
    <button className="btn primary" onClick={() => dialog.current?.showModal()} disabled={!p.backendUp || p.busy}>
      <Icon name="play" /> New session
    </button>
    <dialog className="capture" ref={dialog} aria-labelledby="capture-title">
      <form className="stack" onSubmit={e => {
        e.preventDefault();
        dialog.current?.close();
        nav("/live");
        void p.start();
      }}>
        <div className="row between">
          <h1 className="page-title" id="capture-title">New session</h1>
          <button type="button" className="btn" onClick={() => dialog.current?.close()}>Cancel</button>
        </div>
        <div className="row">
          {(["tachyon", "demo"] as const).map(source =>
            <button type="button" key={source} aria-pressed={source === c.provider}
              className={source === c.provider ? "btn selected" : "btn"}
              onClick={() => p.setConfig({ provider: source })}>
              {source === "demo" ? "Synthetic demo" : "Python process"}
            </button>)}
        </div>
        {demo ? <label>Demo workload
          <select value={c.scenario} onChange={e => p.setConfig({scenario: e.target.value as "baseline" | "regressed"})}>
            <option value="baseline">Baseline</option><option value="regressed">Regressed</option>
          </select>
        </label> : <>
          {!p.sampler?.ready && <div className="banner warn">{p.sampler?.detail ?? "Sampler unavailable"}</div>}
          <ProcessSelector />
        </>}
        <div className="capture-fields">
          <label>Mode<select value={c.mode} onChange={e => p.setConfig({mode:e.target.value as CaptureMode})}>
            {Object.entries(modeLabel).map(([mode, label]) => <option key={mode} value={mode}>{label}</option>)}
          </select></label>
          <label>Sample rate<select value={c.rate} onChange={e => p.setConfig({rate:e.target.value})}>
            {["500hz", "1khz", "2khz"].map(rate => <option key={rate}>{rate}</option>)}
          </select></label>
          <label>Window (s)<input type="number" min="1" max="60" required defaultValue={c.windowSeconds}
            onChange={e => p.setConfig({windowSeconds:Number(e.target.value)})}/></label>
          <label>Blocker threshold (ms)<input type="number" min="1" max="5000" required defaultValue={c.thresholdMs}
            onChange={e => p.setConfig({thresholdMs:Number(e.target.value)})}/></label>
          <label>Session limit (s)<input type="number" min={Math.max(2,c.windowSeconds)} max="3600" required defaultValue={c.maxSeconds}
            onChange={e => p.setConfig({maxSeconds:Number(e.target.value)})}/></label>
        </div>
        <button className="btn primary" type="submit" disabled={p.busy || (!demo && (!p.sampler?.ready || !c.pid))}>
          <Icon name="play" />{demo ? "Start demo session" : c.pid ? "Profile PID " + c.pid : "Select a process"}
        </button>
      </form>
    </dialog>
  </>;
}
