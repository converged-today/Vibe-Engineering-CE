import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  cacheDir: mode === "e2e-failed" ? "node_modules/.vite-failed" : undefined,
  build: { license: { fileName: "frontend-licenses.md" } },
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api": {
        changeOrigin: false,
        target: mode === "e2e-failed"
          ? "http://127.0.0.1:18783"
          : mode === "e2e" ? "http://127.0.0.1:18765" : "http://127.0.0.1:8765",
      },
    },
  },
}));
