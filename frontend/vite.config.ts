import { defineConfig } from "vite";

export default defineConfig({
  base: "/app/",
  server: {
    proxy: {
      "/auth": "http://127.0.0.1:8000",
      "/chat": "http://127.0.0.1:8000",
      "/eval": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
      "/knowledge": "http://127.0.0.1:8000",
      "/projects": "http://127.0.0.1:8000",
      "/ready": "http://127.0.0.1:8000",
      "/trace": "http://127.0.0.1:8000",
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: true,
  },
});
