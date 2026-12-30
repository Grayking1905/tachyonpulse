import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode,
} from "react";
import { api, errorMessage } from "../api/client";
import type {
  Alert, DumpRecord, Metrics, SamplerRuntime, SessionCreate, SessionInfo, SnapshotData, WsMessage,
} from "../types/profile";
import { useWebSocket, type ConnStatus } from "./useWebSocket";

export interface CaptureConfig {
  provider: "tachyon" | "demo";
  pid: number | null;
  createTime: number | null;
  mode: SessionCreate["mode"];
  rate: string;
  windowSeconds: number;
  maxSeconds: number;
  thresholdMs: number;
  scenario: "baseline" | "regressed";
  confirmUnverified: boolean;
}

export interface TrackedAlert extends Alert {
  key: string;
  firstSeen: string;
  lastSeen: string;
  windows: number;
}

export interface MetricPoint { t: number; cpu: number | null; rss: number | null }

interface Toast { id: number; text: string }

interface Ctx {
  config: CaptureConfig;
  setConfig: (patch: Partial<CaptureConfig>) => void;
  sampler: SamplerRuntime | null;
  backendUp: boolean | null;
  session: SessionInfo | null;
  live: SnapshotData | null;
  viewing: SnapshotData | null;
  shown: SnapshotData | null; // viewing ?? live
  openProfile: (profileId: string) => Promise<void>;
  closeViewing: () => void;
  alerts: TrackedAlert[];
  history: MetricPoint[];
  conn: ConnStatus;
  eventsConn: ConnStatus;
  busy: boolean;
  error: string | null;
  clearError: () => void;
  lastUpdate: number | null;
  dumpTick: number;
  toasts: Toast[];
  dismissToast: (id: number) => void;
  start: () => Promise<void>;
  stop: () => Promise<void>;
  saveSnapshot: (name?: string) => Promise<void>;
  exportReport: (format: "html" | "json") => Promise<void>;
  refreshHealth: () => Promise<void>;
}

const CONFIG_KEY = "tp_config";
const DEFAULT: CaptureConfig = {
  provider: "demo", pid: null, createTime: null, mode: "async", rate: "1khz", windowSeconds: 2,
  maxSeconds: 300, thresholdMs: 20, scenario: "baseline", confirmUnverified: false,
};
const HISTORY_MAX = 90;

const Profiling = createContext<Ctx | null>(null);

function loadConfig(): CaptureConfig {
  try {
    return { ...DEFAULT, ...(JSON.parse(localStorage.getItem(CONFIG_KEY) ?? "{}") as Partial<CaptureConfig>) };
  } catch {
    return DEFAULT;
  }
}

export function ProfilingProvider({ children }: { children: ReactNode }) {
  const [config, setCfg] = useState<CaptureConfig>(loadConfig);
  const [sampler, setSampler] = useState<SamplerRuntime | null>(null);
  const [backendUp, setBackendUp] = useState<boolean | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [live, setLive] = useState<SnapshotData | null>(null);
  const [viewing, setViewing] = useState<SnapshotData | null>(null);
  const [alerts, setAlerts] = useState<TrackedAlert[]>([]);
  const [history, setHistory] = useState<MetricPoint[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdate, setLastUpdate] = useState<number | null>(null);
  const [dumpTick, setDumpTick] = useState(0);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toastId = useRef(0);

  const setConfig = useCallback((patch: Partial<CaptureConfig>) => {
    setCfg((c) => {
      const next = { ...c, ...patch };
      localStorage.setItem(CONFIG_KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  const pushToast = useCallback((text: string) => {
    const id = ++toastId.current;
    setToasts((t) => [...t, { id, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 12000);
  }, []);
  const dismissToast = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await api.get<{ sampler: SamplerRuntime | null }>("/api/health");
      setSampler(h.sampler);
      setBackendUp(true);
    } catch {
      setBackendUp(false);
    }
  }, []);
  useEffect(() => {
    void refreshHealth();
    const t = setInterval(refreshHealth, 15000);
    return () => clearInterval(t);
  }, [refreshHealth]);

  // A page reload must not orphan a session that is still running server-side: resume the newest one.
  // The hub replays the latest snapshot on subscribe, so the UI repopulates without extra calls.
  const resumed = useRef(false);
  const selection = useRef(0);
  useEffect(() => {
    if (!backendUp || resumed.current) return;
    resumed.current = true;
    const initial = selection.current;
    api.get<{ sessions: SessionInfo[] }>("/api/sessions?limit=10")
      .then(async (r) => {
        if (initial !== selection.current) return;
        const active = r.sessions.find(isRunning);
        if (active) setSession(active);
        const requested = new URLSearchParams(location.search).get("profile");
        if (active && !requested) return;
        const id = requested || (await api.get<{ sessions: { profile_id: string }[] }>("/api/history?limit=1")).sessions[0]?.profile_id;
        if (!id) return;
        if (!/^prof_[a-f0-9]{12}$/.test(id)) throw new Error("Invalid profile link");
        const snap = await api.get<SnapshotData>(`/api/profiles/${id}/analysis`);
        if (initial === selection.current) setViewing(snap);
      })
      .catch((e) => { if (initial === selection.current) setError(errorMessage(e)); });
  }, [backendUp]);

  const absorb = useCallback((snap: SnapshotData) => {
    // `session_started` can be published before the socket subscribes; a snapshot proves it is running.
    setSession((s) => (s && s.status === "validating" ? { ...s, status: "running" } : s));
    setLive(snap);
    setLastUpdate(Date.now());
    if (snap.metrics) {
      const m: Metrics = snap.metrics;
      setHistory((h) => [...h, { t: Date.now(), cpu: m.cpu_percent, rss: m.rss_bytes }].slice(-HISTORY_MAX));
    }
    setAlerts((prev) => {
      const map = new Map(prev.map((a) => [a.key, a]));
      for (const a of snap.alerts) {
        const key = `${a.kind}|${a.stack[a.stack.length - 1]}`;
        const old = map.get(key);
        map.set(key, { ...a, key, firstSeen: old?.firstSeen ?? snap.captured_at, lastSeen: snap.captured_at,
                       windows: (old?.windows ?? 0) + 1 });
      }
      return [...map.values()].sort((a, b) => b.observed_samples - a.observed_samples);
    });
  }, []);

  const onSessionMessage = useCallback((m: WsMessage) => {
    switch (m.type) {
      case "snapshot": absorb(m.data as SnapshotData); break;
      case "session_started": setSession(m.data as SessionInfo); break;
      case "status": setSession((s) => (s ? { ...s, status: (m.data as { status: SessionInfo["status"] }).status } : s)); break;
      case "error": setError((m.data as { message: string }).message); break;
      case "session_stopped": {
        const d = m.data as { status: SessionInfo["status"]; failure_code: string | null; reason: string | null };
        setSession((s) => (s ? { ...s, status: d.status, failure_code: d.failure_code, failure_reason: d.reason } : s));
        if (d.status === "failed" && d.reason) setError(d.reason);
        break;
      }
      default: break;
    }
  }, []);

  const sessionPath = isRunning(session) ? `/ws/sessions/${session!.id}` : null;
  const conn = useWebSocket(sessionPath, onSessionMessage);

  const eventsConn = useWebSocket(backendUp ? "/ws/events" : null, useCallback((m: WsMessage) => {
    if (m.type === "dump") {
      const d = (m.data as { dump: DumpRecord }).dump;
      setDumpTick((n) => n + 1);
      pushToast(`Diagnostic dump captured for PID ${d.pid}: ${d.reason}`);
    } else if (m.type === "error") {
      pushToast((m.data as { message: string }).message);
    }
  }, [pushToast]));

  const start = useCallback(async () => {
    selection.current++;
    setBusy(true);
    setError(null);
    try {
      const body: SessionCreate = {
        provider: config.provider, mode: config.mode, duration_seconds: config.windowSeconds,
        max_session_seconds: config.maxSeconds,
        sampling_rate: config.rate, blocker_threshold_ms: config.thresholdMs,
        ...(config.provider === "demo" ? { scenario: config.scenario } : {
          pid: config.pid ?? undefined, target_create_time: config.createTime ?? undefined,
          confirm_unverified: config.confirmUnverified }),
      };
      const s = await api.post<SessionInfo>("/api/sessions", body);
      setLive(null); setAlerts([]); setHistory([]); setViewing(null); setLastUpdate(null);
      setSession(s);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }, [config]);

  const stop = useCallback(async () => {
    if (!session) return;
    setBusy(true);
    try {
      setSession(await api.post<SessionInfo>(`/api/sessions/${session.id}/stop`));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }, [session]);

  const openProfile = useCallback(async (profileId: string) => {
    const request = ++selection.current;
    try {
      const snap = await api.get<SnapshotData>(`/api/profiles/${profileId}/analysis`);
      if (request === selection.current) setViewing(snap);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);

  const saveSnapshot = useCallback(async (name?: string) => {
    const target = viewing ?? live;
    if (!target) return;
    // A name such as "Commit A" makes the profile easy to pick in Differential.
    const chosen = name ?? window.prompt("Name this profile (for example: Commit A)", `Snapshot #${target.sequence}`);
    if (chosen === null) return;
    try {
      await api.post(`/api/profiles/${target.profile_id}/save`, { name: chosen.trim().slice(0, 80) || `Snapshot #${target.sequence}` });
      pushToast("Snapshot saved. Find it under Snapshots.");
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [live, viewing, pushToast]);

  const exportReport = useCallback(async (format: "html" | "json") => {
    const target = viewing ?? live;
    if (!target) return;
    try {
      const r = await api.post<{ id: string; download_url: string }>("/api/reports", { profile_id: target.profile_id, format });
      await api.download(r.download_url, `tachyonpulse-${target.profile_id}.${format}`);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [live, viewing]);

  const value = useMemo<Ctx>(() => ({
    config, setConfig, sampler, backendUp, session, live, viewing, shown: viewing ?? live,
    openProfile, closeViewing: () => { selection.current++; setViewing(null); }, alerts, history, conn, eventsConn, busy, error,
    clearError: () => setError(null), lastUpdate, dumpTick, toasts, dismissToast, start, stop,
    saveSnapshot, exportReport, refreshHealth,
  }), [config, setConfig, sampler, backendUp, session, live, viewing, openProfile, alerts, history, conn,
       eventsConn, busy, error, lastUpdate, dumpTick, toasts, dismissToast, start, stop, saveSnapshot,
       exportReport, refreshHealth]);

  return <Profiling.Provider value={value}>{children}</Profiling.Provider>;
}

export function useProfiling(): Ctx {
  const c = useContext(Profiling);
  if (!c) throw new Error("useProfiling must be used inside ProfilingProvider");
  return c;
}

export const isRunning = (s: SessionInfo | null) => !!s && (s.status === "running" || s.status === "validating" || s.status === "stopping");
