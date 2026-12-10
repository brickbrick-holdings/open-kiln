import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, "../..", "");
  const engine = {
    target: env.OPEN_KILN_API_URL || "http://127.0.0.1:8000",
    changeOrigin: true,
  };
  return {
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        "/api": engine,
        "/mcp": engine,
        "^/docs(?:/tutorials)?/[a-z-]+\\.md(?:\\?|$)": engine,
        "^/docs/?(?:\\?|$)": engine,
        "^/(?:robots\\.txt|sitemap\\.xml|api-docs|openapi\\.json)(?:\\?|$)": engine,
        "^/llms(?:-full)?\\.txt(?:\\?|$)": engine,
      },
    },
    clearScreen: false,
    envPrefix: ["VITE_", "TAURI_ENV_"],
    build: {
      target: "es2022",
      rollupOptions: {
        output: { manualChunks: { graph: ["@xyflow/react"] } },
      },
    },
  };
});
