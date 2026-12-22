import { useEffect, useRef, useState } from "react";
import { getToken } from "../api/client";
import type { WsMessage } from "../types/profile";

export type ConnStatus = "idle" | "connecting" | "live" | "stale" | "reconnecting";

const STALE_AFTER_MS = 40_000; // server heartbeats every 15 s
const BACKOFF_MS = [1000, 2000, 4000, 8000, 15000];

export const wsUrl = (path: string) => `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${path}`;

/**
 * Reusable reconnecting WebSocket. Pass `path = null` to disconnect. Handlers are kept in a ref so
 * callers never trigger reconnects by re-rendering. The server replays the latest snapshot on
 * (re)subscribe, so no client-side reconciliation is needed.
 */
export function useWebSocket(path: string | null, onMessage: (m: WsMessage) => void): ConnStatus {
  const [status, setStatus] = useState<ConnStatus>("idle");
  const handler = useRef(onMessage);
  handler.current = onMessage;

  useEffect(() => {
    if (!path) {
      setStatus("idle");
      return;
    }
    let ws: WebSocket | null = null;
    let closed = false;
    let attempt = 0;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let staleTimer: ReturnType<typeof setTimeout> | undefined;

    const armStale = () => {
      clearTimeout(staleTimer);
      staleTimer = setTimeout(() => !closed && setStatus("stale"), STALE_AFTER_MS);
    };

    const connect = () => {
      setStatus(attempt === 0 ? "connecting" : "reconnecting");
      ws = new WebSocket(wsUrl(path));
      ws.onopen = () => {
        const token = getToken();
        if (token) ws?.send(JSON.stringify({ type: "auth", token }));
        attempt = 0;
        setStatus("live");
        armStale();
      };
      ws.onmessage = (ev) => {
        if (closed) return;
        armStale();
        setStatus("live");
        try {
          const msg = JSON.parse(ev.data as string) as WsMessage;
          if (msg.type !== "heartbeat") handler.current(msg);
        } catch {
          /* ignore malformed frame */
        }
      };
      ws.onclose = (ev) => {
        clearTimeout(staleTimer);
        if (closed) return;
        if (ev.code >= 4400 && ev.code < 4500) { // auth/origin/not-found: retrying cannot help
          setStatus("idle");
          return;
        }
        setStatus("reconnecting");
        retry = setTimeout(connect, BACKOFF_MS[Math.min(attempt++, BACKOFF_MS.length - 1)]);
      };
      ws.onerror = () => ws?.close();
    };
    connect();

    return () => {
      closed = true;
      clearTimeout(retry);
      clearTimeout(staleTimer);
      ws?.close();
    };
  }, [path]);

  return status;
}
