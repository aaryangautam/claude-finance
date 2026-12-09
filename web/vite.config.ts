import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built files go inside the Python package so `uv run finance app` serves them with no Node installed.
// While developing, `npm run dev` proxies the API to the running `finance app` on :8765.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../finance/app/web_dist", emptyOutDir: true },
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8765", "/accounts": "http://127.0.0.1:8765", "/link": "http://127.0.0.1:8765" },
  },
});
