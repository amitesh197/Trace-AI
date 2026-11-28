import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "path";

// Two websites from one codebase: zs.html (ZS analyst console) and rep.html (rep portal).
// In development, API and live events are proxied to the FastAPI server on port 8000.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "dist",
    rollupOptions: {
      input: { zs: resolve(__dirname, "zs.html"), rep: resolve(__dirname, "rep.html") },
      // the charting library gets its own cached file
      output: { manualChunks: (id) => (id.includes("node_modules/recharts") ? "charts" : undefined) },
    },
    chunkSizeWarningLimit: 1500,
  },
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8000", "/ws": { target: "ws://localhost:8000", ws: true } },
  },
});
