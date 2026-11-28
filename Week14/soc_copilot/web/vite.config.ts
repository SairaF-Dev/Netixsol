import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev the Copilot API runs on :8014; the app calls the same paths, proxied.
// In production FastAPI serves the built app itself (soc/api/main.py), so no proxy is needed.
const API = process.env.API_URL ?? "http://localhost:8014";
const paths = ["/health", "/summary", "/events", "/incidents", "/alerts", "/hunt", "/actions", "/enforcement",
  "/phishing", "/audit", "/stats"];

export default defineConfig({
  plugins: [react()],
  base: "./",
  server: { port: 5173, proxy: Object.fromEntries(paths.map((p) => [p, { target: API, changeOrigin: true }])) },
});
