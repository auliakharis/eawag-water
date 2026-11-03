import { defineConfig } from "vite";

// relative asset paths: dist/ works from any static server path; data/ is read next to index.html
export default defineConfig({ base: "./", build: { chunkSizeWarningLimit: 1500 } });
