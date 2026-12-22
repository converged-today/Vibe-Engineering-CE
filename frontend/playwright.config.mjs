import { randomUUID } from "node:crypto";
import { mkdirSync } from "node:fs";
import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:14173";
const python = process.platform === "win32" ? "../.venv/Scripts/python.exe" : "../.venv/bin/python";
const api = `"${python}" -B -X utf8 -c "from vibe_engineering.api.server import main; main()"`;
const failedSample = `test-results/failed-${randomUUID()}`;
mkdirSync(new URL("./test-results/", import.meta.url), { recursive: true });

export default defineConfig({
  testDir: "./tests",
  outputDir: "./test-results/preview",
  use: { baseURL, locale: "zh-CN", ...(process.env.V1_CHROME === "1" ? { channel: "chrome" } : {}) },
  webServer: [
    {
      command: `${api} --port 18765 --workspace test-results/flow-${randomUUID()}`,
      url: "http://127.0.0.1:18765/api/status",
      reuseExistingServer: false,
    },
    {
      command: "npm run dev -- --mode e2e --port 14173 --strictPort",
      url: baseURL,
      reuseExistingServer: false,
    },
    {
      // 只读回查与写入回归分开，避免并行用例相互改动判定。
      command: `"${python}" -B -X utf8 ../scripts/seed_run_evidence.py --workspace ${failedSample} --failed-rerun && ${api} --port 18783 --workspace ${failedSample}`,
      url: "http://127.0.0.1:18783/api/status",
      reuseExistingServer: false,
    },
    {
      command: "npm run dev -- --mode e2e-failed --port 14183 --strictPort",
      url: "http://127.0.0.1:14183",
      reuseExistingServer: false,
    },
  ],
});
