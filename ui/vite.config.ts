import { defineConfig } from "vite";

// relative asset paths: dist/ works from any static server path; data/ is read next to index.html
// dev: data/ (thousands of chunk files) is not watched, or the dev server can exhaust the inotify watch limit
export default defineConfig({
  base: "./",
  build: { chunkSizeWarningLimit: 1500 },
  server: { watch: { ignored: ["**/public/data/**"] } },
});
