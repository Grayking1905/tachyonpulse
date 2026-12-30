import { NavLink, Outlet, Link, useLocation, useNavigate } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import { useTheme } from "../theme/ThemeProvider";
import { isRunning, useProfiling } from "../hooks/useProfiling";
import { Icon } from "./Icon";
import { Ribbon } from "./Ribbon";

const NAV: { to: string; label: string; icon: string; group?: string }[] = [
  { to: "/", label: "API performance", icon: "chart", group: "Application" },
  { to: "/monitor", label: "Monitor by PID", icon: "pulse" },
  { to: "/overview", label: "Overview", icon: "home", group: "Profiler" },
  { to: "/live", label: "Live Profiler", icon: "flame" },
  { to: "/async", label: "Async Inspector", icon: "tasks" },
  { to: "/threads", label: "Thread Inspector", icon: "threads" },
  { to: "/alerts", label: "Event Loop Blockers", icon: "alert" },
  { to: "/diff", label: "Differential", icon: "diff" },
  { to: "/folded", label: "Folded Profile", icon: "flame" },
  { to: "/snapshots", label: "Snapshots", icon: "history", group: "History" },
  { to: "/hung", label: "Hung Snapshots", icon: "hung" },
  { to: "/reports", label: "Profile reports", icon: "report" },
  { to: "/settings", label: "Settings", icon: "settings", group: "System" },
];

const STATUS_TEXT: Record<string, string> = {
  idle: "Not streaming", connecting: "Connecting…", live: "Live", stale: "Stale: no data", reconnecting: "Reconnecting…",
};

export function Layout() {
  const { pathname } = useLocation();
  const search = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  const nav = useNavigate();
  const matches = NAV.filter(n => n.label.toLowerCase().includes(query.toLowerCase()));
  useEffect(() => {
    const shortcut = (ev: KeyboardEvent) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key === "k") { ev.preventDefault(); search.current?.focus(); }
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  const p = useProfiling();
  const { theme, toggle } = useTheme();
  const running = isRunning(p.session);
  const shown = p.shown;
  const connClass = p.backendUp === false ? "error" : running ? p.conn : p.backendUp ? "live" : "idle";
  const title = p.viewing ? `History   /   ${shown?.synthetic ? "Demo" : "PID " + shown?.pid}   /   Window #${shown?.sequence}` : p.session
    ? `${p.session.synthetic ? "Demo (synthetic)" : `PID ${p.session.pid}`} · ${p.session.mode} · ${p.session.sampling_rate_hz} Hz`
    : "Local workspace";

  return (
    <div className={collapsed ? "app collapsed" : "app"}>
      <header className="titlebar">
        <div className="brand"><Icon name="pulse" size={23} /> TachyonPulse</div>
        <form className="command-search" onSubmit={e=>{e.preventDefault(); if(matches[0]){nav(matches[0].to);setQuery("");}}}
          onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setQuery("");}}>
          <Icon name="search"/>
          <input ref={search} type="search" aria-label="Find a view" placeholder="Find a view (Ctrl+K)" value={query}
            onKeyDown={e=>{if(e.key==="Escape")setQuery("");}} onChange={e=>setQuery(e.target.value)}/>
          {query && <div className="search-results">{matches.length ? matches.map(n=>
            <Link key={n.to} to={n.to} onClick={()=>setQuery("")}><Icon name={n.icon}/>{n.label}</Link>) : "No matching view"}</div>}
        </form>
        <div className="spacer" />
        {pathname !== "/" && shown?.synthetic && <span className="badge synthetic">Synthetic</span>}
        <span className="pill" role="status">
          <span className={`dot ${connClass}`} />
          {p.backendUp === false ? "Offline" : running ? STATUS_TEXT[p.conn] : p.backendUp ? "Connected" : "Connecting"}
        </span>
        <button className="btn" onClick={toggle} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
      </header>
      <div className="commands">
        <button className="btn" aria-label="Toggle navigation" aria-expanded={!collapsed} onClick={()=>setCollapsed(!collapsed)}><Icon name="menu"/></button>
        <Ribbon />
        <Link className="btn" to="/"><Icon name="chart"/>API report</Link>
        <span className="divider"/>
        {pathname === "/" ? <Link className="btn" to="/overview"><Icon name="home"/>Overview</Link> :
          <button className="btn" disabled={!shown} onClick={()=>void p.saveSnapshot()}><Icon name="save"/>Save profile</button>}
        <Link className="btn" to="/diff"><Icon name="diff"/>Compare</Link>
        <Link className="btn" to="/snapshots"><Icon name="history"/>History</Link>
        <span className="doc">{pathname === "/" ? "Application analysis" : title}</span>
      </div>
      <div className="workspace">
        <nav className="navpane" aria-label="Main">
          {NAV.map((n) => (
            <div key={n.to}>
              {n.group && <h2>{n.group}</h2>}
              <NavLink aria-label={n.label} title={n.label} to={n.to} end={n.to === "/"} className={({ isActive }) => `navlink${isActive ? " active" : ""}`}>
                <Icon name={n.icon} /> <span className="label">{n.label}</span>
                {pathname !== "/" && n.to === "/alerts" && (p.viewing ?? p).alerts.length > 0 && <span className="badge warn">{(p.viewing ?? p).alerts.length}</span>}
              </NavLink>
            </div>
          ))}
        </nav>
        <main className="content" key={pathname}>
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
        <span>{running ? `Session ${p.session?.id} · ${p.session?.status}` : "Ready"}</span>
        {pathname === "/" ? <span>Local analysis</span> : shown && <span>Snapshot #{shown.sequence} · {shown.total_samples.toLocaleString()} samples · {shown.mode} · {shown.measurement}</span>}
        {pathname !== "/" && shown?.refresh_gap_seconds != null && <span>Refresh gap {shown.refresh_gap_seconds}s</span>}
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
