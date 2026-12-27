import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, errorMessage, setToken } from "./client";

const respond = (status: number, body: string | null = null) => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("api client", () => {
  it("sends the token as a header and never in the URL", async () => {
    setToken("s3cret");
    const f = respond(200, '{"ok":true}');
    await expect(api.get("/api/x")).resolves.toEqual({ ok: true });
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/api/x");
    expect(init.headers.Authorization).toBe("Bearer s3cret");
  });

  it("omits the header once the token is cleared", async () => {
    setToken("a");
    setToken("");
    const f = respond(200, "{}");
    await api.get("/api/x");
    expect(f.mock.calls[0][1].headers.Authorization).toBeUndefined();
  });

  it("posts an empty object when there is no body", async () => {
    const f = respond(200, "{}");
    await api.post("/api/x");
    expect(f.mock.calls[0][1]).toMatchObject({ method: "POST", body: "{}" });
  });

  it("returns undefined for 204", async () => {
    respond(204);
    await expect(api.del("/api/x")).resolves.toBeUndefined();
  });

  it.each([
    [409, '{"error":{"code":"SESSION_ACTIVE","message":"busy"}}', "SESSION_ACTIVE"],
    [422, '{"detail":[{}]}', "INVALID_REQUEST"],
    [500, "<html>oops</html>", "HTTP_500"],
  ])("maps a %i response to a typed error", async (status, body, code) => {
    respond(status, body);
    await expect(api.get("/api/x")).rejects.toMatchObject({ code, status });
  });

  it("reports an unreachable backend", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(api.get("/api/x")).rejects.toMatchObject({ code: "BACKEND_UNREACHABLE", status: 0 });
  });

  it("formats errors for display", () => {
    expect(errorMessage(new ApiError("X", "Broken", 1))).toBe("Broken (X)");
    expect(errorMessage("plain")).toBe("plain");
  });

  it("fails a download without creating a link", async () => {
    respond(404);
    await expect(api.download("/api/reports/x", "x.html")).rejects.toMatchObject({ code: "HTTP_404" });
    expect(document.querySelector("a")).toBeNull();
  });
});
