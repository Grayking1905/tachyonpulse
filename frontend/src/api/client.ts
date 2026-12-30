const TOKEN_KEY = "tp_token";

export class ApiError extends Error {
  constructor(public code: string, message: string, public status: number) {
    super(message);
  }
}

export const getToken = () => localStorage.getItem(TOKEN_KEY) ?? "";
export const setToken = (t: string) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY));

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("BACKEND_UNREACHABLE", "Cannot reach the TachyonPulse backend. Is it running on port 8000?", 0);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let json: unknown = null;
  try { json = text ? JSON.parse(text) : null; } catch { /* non-JSON body */ }
  if (!res.ok) {
    const j = json as { error?: { code: string; message: string }; detail?: unknown } | null;
    if (j?.error) throw new ApiError(j.error.code, j.error.message, res.status);
    if (j?.detail) throw new ApiError("INVALID_REQUEST", "Invalid request: check the highlighted settings", res.status);
    throw new ApiError("HTTP_" + res.status, res.statusText || "Request failed", res.status);
  }
  return json as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  del: <T = void>(path: string) => request<T>("DELETE", path),
  /** GET a text body (for example a folded-stack profile). */
  async text(path: string): Promise<string> {
    const token = getToken();
    let res: Response;
    try {
      res = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
    } catch {
      throw new ApiError("BACKEND_UNREACHABLE", "Cannot reach the TachyonPulse backend. Is it running on port 8000?", 0);
    }
    if (!res.ok) throw new ApiError("HTTP_" + res.status, res.statusText || "Request failed", res.status);
    return res.text();
  },
  /** Download an authenticated file without putting credentials in the URL. */
  async download(path: string, filename: string) {
    const token = getToken();
    const res = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
    if (!res.ok) throw new ApiError("HTTP_" + res.status, "Download failed", res.status);
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: filename });
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
};

export const errorMessage = (e: unknown) => (e instanceof ApiError ? `${e.message} (${e.code})` : String(e));
