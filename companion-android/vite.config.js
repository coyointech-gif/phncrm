import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Iter 147 · The companion bundle is served by the Rescigo FastAPI
// backend at /api/companion/. Vite must emit asset paths under that
// same prefix so index.html finds its JS/CSS at runtime.
export default defineConfig({
  plugins: [react()],
  base: "/api/companion/",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
  },
});
