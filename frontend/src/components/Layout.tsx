import { NavLink, Outlet } from "react-router-dom";
import { useTheme } from "../theme/ThemeProvider";
import { isRunning, useProfiling } from "../hooks/useProfiling";
import { Icon } from "./Icon";
import { Ribbon } from "./Ribbon";

const NAV: { to: string; label: string; icon: string; group?: string }[] = [
  { to: "/", label: "Overview", icon: "home", group: "Profile" },
  { to: "/live", label: "Live Profiler", icon: "flame" },
  { to: "/async", label: "Async Inspector", icon: "tasks" },
  { to: "/threads", label: "Thread Inspector", icon: "threads" },
  { to: "/alerts", label: "Blocker Alerts", icon: "alert" },
  { to: "/diff", label: "Differential", icon: "diff", group: "Compare" },
  { to: "/snapshots", label: "Snapshots", icon: "history" },
  { to: "/hung", label: "Hung Snapshots", icon: "hung", group: "Diagnose" },
  { to: "/reports", label: "Reports", icon: "report" },
  { to: "/settings", label: "Settings", icon: "settings", group: "System" },
];

const STATUS_TEXT: Record<string, string> = {
  idle: "Not streaming", connecting: "Connecting…", live: "Live", stale: "Stale: no data", reconnecting: "Reconnecting…",
};

export function Layout() {
  const p = useProfiling();
  const { theme, toggle } = useTheme();
  const running = isRunning(p.session);
  const shown = p.shown;
  const connClass = p.backendUp === false ? "error" : p.conn;
  const title = p.session
    ? `${p.session.synthetic ? "Demo (synthetic)" : `PID ${p.session.pid}`} · ${p.session.mode} · ${p.session.sampling_rate_hz} Hz`
    : "No active session";

  return (
    <div className="app">
      <header className="titlebar">
        <div className="brand"><Icon name="pulse" size={20} /> TachyonPulse</div>
        <div className="doc">{title}</div>
        <div className="spacer" />
        {shown?.synthetic && <span className="badge synthetic">SYNTHETIC DATA</span>}
        <span className="pill" role="status">
          <span className={`dot ${connClass}`} />
          {p.backendUp === false ? "Backend offline" : running ? STATUS_TEXT[p.conn] : "Idle"}
        </span>
        <button className="btn small" onClick={toggle} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
                style={{ background: "rgba(255,255,255,.16)", color: "#fff", borderColor: "transparent" }}>
          <Icon name={theme === "dark" ? "sun" : "moon"} /> {theme === "dark" ? "Light" : "Dark"}
        </button>
      </header>
      <Ribbon />
      <div className="workspace">
        <nav className="navpane" aria-label="Main">
          {NAV.map((n) => (
            <div key={n.to}>
              {n.group && <h2>{n.group}</h2>}
              <NavLink to={n.to} end={n.to === "/"} className={({ isActive }) => `navlink${isActive ? " active" : ""}`}>
                <Icon name={n.icon} /> <span className="label">{n.label}</span>
                {n.to === "/alerts" && p.alerts.length > 0 && <span className="badge warn">{p.alerts.length}</span>}
              </NavLink>
            </div>
          ))}
        </nav>
        <main className="content">
          {p.error && (
            <div className="banner err" role="alert">
              <div style={{ flex: 1 }}>{p.error}</div>
              <button className="btn small" onClick={p.clearError}>Dismiss</button>
            </div>
          )}
          {p.backendUp === false && (
            <div className="banner warn" role="alert">
              Backend unreachable. Start it with <code>.\.venv-backend\Scripts\tachyonpulse serve</code>.
            </div>
          )}
          {p.conn === "stale" && running && (
            <div className="banner warn">No data received for 40 s. Showing the last snapshot as stale.</div>
          )}
          <Outlet />
        </main>
      </div>
      <footer className="statusbar">
        <span>{p.session ? `Session ${p.session.id} · ${p.session.status}` : "Ready"}</span>
        {shown && <span>Snapshot #{shown.sequence} · {shown.total_samples.toLocaleString()} samples · {shown.mode} · {shown.measurement}</span>}
        {shown?.refresh_gap_seconds != null && <span>Refresh gap {shown.refresh_gap_seconds}s</span>}
        {shown?.dropped_updates ? <span>⚠ {shown.dropped_updates} updates dropped</span> : null}
        <span className="spacer" />
        {p.lastUpdate && <span>Updated {new Date(p.lastUpdate).toLocaleTimeString()}</span>}
        <span>Sampler: {p.sampler?.ready ? `Python ${p.sampler.version}` : "unavailable"}</span>
      </footer>
      <div className="toast-area" aria-live="polite">
        {p.toasts.map((t) => (
          <div className="toast" key={t.id} onClick={() => p.dismissToast(t.id)} role="status">{t.text}</div>
        ))}
      </div>
    </div>
  );
}
