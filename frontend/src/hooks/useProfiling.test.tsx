import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { WsMessage } from "../types/profile";
import { isRunning, ProfilingProvider, useProfiling } from "./useProfiling";

const sockets = new Map<string, (m: WsMessage) => void>();
vi.mock("./useWebSocket", () => ({
  useWebSocket: (path: string | null, handler: (m: WsMessage) => void) => {
    if (path) sockets.set(path, handler);
    return path ? "live" : "idle";
  },
}));

const wrapper = ({ children }: { children: ReactNode }) => <ProfilingProvider>{children}</ProfilingProvider>;
const session = { id: "sess_1", status: "running", synthetic: true };
const snapshot = (sequence: number) => ({
  type: "snapshot",
  data: {
    sequence, captured_at: `t${sequence}`, metrics: { cpu_percent: sequence, rss_bytes: 1 },
    alerts: [{ kind: "sync_sleep", stack: ["main", "block"], observed_samples: 10 * sequence }],
  },
}) as unknown as WsMessage;

beforeEach(() => {
  sockets.clear();
  localStorage.clear();
  vi.spyOn(api, "get").mockImplementation(async (path: string) =>
    (path === "/api/health" ? { sampler: null } : { sessions: path.startsWith("/api/sessions") ? [session] : [] }) as never);
});
afterEach(() => vi.restoreAllMocks());

async function resumed() {
  const hook = renderHook(() => useProfiling(), { wrapper });
  await waitFor(() => expect(sockets.has("/ws/sessions/sess_1")).toBe(true));
  return { ...hook, send: (m: WsMessage) => act(() => sockets.get("/ws/sessions/sess_1")!(m)) };
}

describe("useProfiling", () => {
  it("resumes a session that is still running after a reload", async () => {
    const { result } = await resumed();
    expect(result.current.session?.id).toBe("sess_1");
  });

  it("merges the same alert across windows and records metrics", async () => {
    const { result, send } = await resumed();
    send(snapshot(1));
    send(snapshot(2));
    expect(result.current.alerts).toHaveLength(1);
    expect(result.current.alerts[0]).toMatchObject({ windows: 2, firstSeen: "t1", lastSeen: "t2", observed_samples: 20 });
    expect(result.current.history.map((h) => h.cpu)).toEqual([1, 2]);
    expect(result.current.shown?.sequence).toBe(2);
  });

  it("shows the reason when a session fails", async () => {
    const { result, send } = await resumed();
    send({ type: "session_stopped", data: { status: "failed", failure_code: "TARGET_EXITED", reason: "gone" } } as WsMessage);
    expect(result.current.session?.status).toBe("failed");
    expect(result.current.error).toBe("gone");
  });

  it("ignores a corrupt saved configuration", async () => {
    localStorage.setItem("tp_config", "{not json");
    const { result } = await resumed();
    expect(result.current.config).toMatchObject({ provider: "demo", mode: "async", rate: "1khz" });
  });

  it("treats only live states as running", () => {
    for (const status of ["validating", "running", "stopping"]) expect(isRunning({ status } as never)).toBe(true);
    for (const status of ["completed", "failed"]) expect(isRunning({ status } as never)).toBe(false);
    expect(isRunning(null)).toBe(false);
  });
});
