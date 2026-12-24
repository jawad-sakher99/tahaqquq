import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.API_PROXY_TARGET ?? "http://localhost:28000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: Number(process.env.WEB_PORT ?? 25173),
    strictPort: true,
    // The browser only ever talks to one origin, so cookies work the same way as in production.
    proxy: { "/api": { target: api, ws: true } },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test-setup.ts",
    css: false,
    // One worker that makes jsdom once: little memory, and six times faster than one process per file.
    pool: "vmForks",
    fileParallelism: false,
    // Not Jordan's time zone, so a date that follows the device fails.
    env: { TZ: "America/New_York" },
    unstubGlobals: true,
    restoreMocks: true,
  },
});
