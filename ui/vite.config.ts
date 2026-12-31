/// <reference types="vitest" />
import { defineConfig } from "vitest/config";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";

const api = process.env.API_URL ?? "http://127.0.0.1:8001";
const previewDist = process.env.PREVIEW_DIST;
export default defineConfig({
  base: process.env.APP_BASE_PATH || "/",
  plugins: [react(), tailwindcss()],
  server: { port: 5173, proxy: { "/api": api, "/health": api } },
  build: { outDir: previewDist ?? "dist" },
  preview: { headers: { "X-Fundthesia-Preview": previewDist ? "pinned-assets" : "source-dist" } },
  test: { environment: "jsdom", globals: true, include: ["src/**/*.test.{ts,tsx}"] },
});
