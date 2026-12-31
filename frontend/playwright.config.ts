/**
 * Browser end-to-end tests: the built dashboard, served by the real API, in a real browser.
 *
 * Run `npm run build` first. The API runs with an empty temporary data folder and the synthetic demo,
 * so no Python 3.15 target is needed. Set PW_CHANNEL=chrome or msedge to use an installed browser
 * instead of Playwright's own Chromium, and TP_E2E_PYTHON to pick the API's Python.
 */
import { defineConfig } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const port = Number(process.env.TP_E2E_PORT ?? 8799);
const repo = resolve(import.meta.dirname, "..");
const python = process.env.TP_E2E_PYTHON
  ?? (process.platform === "win32" ? join(repo, ".venv-backend", "Scripts", "python.exe") : "python");
const dataDir = process.env.TP_E2E_DATA_DIR ?? mkdtempSync(join(tmpdir(), "tachyonpulse-e2e-"));

export default defineConfig({
  testDir: "e2e",
  testMatch: "**/*.e2e.ts",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: process.env.PW_CHANNEL || undefined,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: `"${python}" -m uvicorn tachyonpulse.api:app --host 127.0.0.1 --port ${port}`,
    cwd: repo,
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 60_000,
    env: {
      TACHYONPULSE_DATA_DIR: dataDir,
      TACHYONPULSE_UI_DIR: join(repo, "frontend", "dist"),
      TACHYONPULSE_PORT: String(port),
      TACHYONPULSE_ENV_FILE: join(dataDir, "no.env"),
    },
  },
});
