import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useWebSocket } from "./useWebSocket";

class FakeSocket {
  static all: FakeSocket[] = [];
  sent: string[] = [];
  closed = false;
  onopen?: () => void;
  onmessage?: (e: { data: string }) => void;
  onclose?: (e: { code: number }) => void;
  onerror?: () => void;
  constructor(public url: string) { FakeSocket.all.push(this); }
  send(data: string) { this.sent.push(data); }
  close() { this.closed = true; }
}

const last = () => FakeSocket.all[FakeSocket.all.length - 1];
const tick = (ms: number) => act(() => { vi.advanceTimersByTime(ms); });

beforeEach(() => {
  FakeSocket.all = [];
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const mount = (path: string | null = "/ws/events") => {
  const onMessage = vi.fn();
  const hook = renderHook(() => useWebSocket(path, onMessage));
  return { ...hook, onMessage };
};

describe("useWebSocket", () => {
  it("stays idle without a path", () => {
    const { result } = mount(null);
    expect(result.current).toBe("idle");
    expect(FakeSocket.all).toHaveLength(0);
  });

  it("authenticates in the first message, not in the URL", () => {
    localStorage.setItem("tp_token", "s3cret");
    const { result } = mount();
    act(() => last().onopen?.());
    expect(result.current).toBe("live");
    expect(last().url).not.toContain("s3cret");
    expect(JSON.parse(last().sent[0])).toEqual({ type: "auth", token: "s3cret" });
  });

  it("delivers messages but not heartbeats or malformed frames", () => {
    const { onMessage } = mount();
    act(() => {
      last().onmessage?.({ data: '{"type":"heartbeat"}' });
      last().onmessage?.({ data: "not json" });
      last().onmessage?.({ data: '{"type":"snapshot"}' });
    });
    expect(onMessage).toHaveBeenCalledTimes(1);
    expect(onMessage).toHaveBeenCalledWith({ type: "snapshot" });
  });

  it("goes stale after 40 s of silence", () => {
    const { result } = mount();
    act(() => last().onopen?.());
    tick(39_999);
    expect(result.current).toBe("live");
    tick(1);
    expect(result.current).toBe("stale");
  });

  it("reconnects with growing backoff", () => {
    const { result } = mount();
    act(() => last().onclose?.({ code: 1006 }));
    expect(result.current).toBe("reconnecting");
    tick(1000);
    expect(FakeSocket.all).toHaveLength(2);
    act(() => last().onclose?.({ code: 1006 }));
    tick(1999);
    expect(FakeSocket.all).toHaveLength(2);
    tick(1);
    expect(FakeSocket.all).toHaveLength(3);
  });

  it.each([4401, 4403, 4404])("does not retry after close code %i", (code) => {
    const { result } = mount();
    act(() => last().onclose?.({ code }));
    tick(60_000);
    expect(result.current).toBe("idle");
    expect(FakeSocket.all).toHaveLength(1);
  });

  it("closes on unmount and does not come back", () => {
    const { unmount } = mount();
    const socket = last();
    unmount();
    expect(socket.closed).toBe(true);
    act(() => socket.onclose?.({ code: 1006 }));
    tick(60_000);
    expect(FakeSocket.all).toHaveLength(1);
  });
});
