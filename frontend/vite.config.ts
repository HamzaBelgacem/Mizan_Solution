import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run build` writes straight into the Python package so `mizan serve` can host it.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../src/mizan/web", emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
