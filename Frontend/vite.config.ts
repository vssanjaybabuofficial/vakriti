/// <reference types="vitest" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  // VITE_PROXY_TARGET (shell env or .env): where the dev server forwards /api and /ws when VITE_API_URL is empty.
  // Default: the backend on :8080.
  const env = { ...loadEnv(mode, process.cwd(), "VITE_"), ...process.env };
  const target = (env.VITE_PROXY_TARGET || "http://localhost:8080").replace(/\/$/, "");

  return {
    plugins: [react()],
    server: {
      // Same-origin dev proxy, used when VITE_API_URL is empty.
      proxy: {
        "/api": { target, changeOrigin: true },
        "/ws": { target: target.replace(/^http/, "ws"), ws: true, changeOrigin: true },
      },
    },
    build: {
      rollupOptions: {
        output: {
          manualChunks(id: string) {
            if (id.includes("node_modules/firebase") || id.includes("node_modules/@firebase")) return "firebase";
            if (/node_modules\/(react|react-dom|react-router|react-router-dom|scheduler)\//.test(id)) return "react";
            if (id.includes("node_modules/@tanstack")) return "query";
            if (id.includes("node_modules/i18next") || id.includes("node_modules/react-i18next")) return "i18n";
            if (id.includes("/src/i18n/locales/")) return "locales";
            return undefined;
          },
        },
      },
    },
    test: {
      environment: "node",
      include: ["src/**/*.test.ts"],
    },
  };
});
