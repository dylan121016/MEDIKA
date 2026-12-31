import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import type { Plugin } from "vite";
import { labPreviewSvg, xrayPreviewSvg } from "./src/mocks/previews.ts";

// With VITE_MOCK=1 the page's fetch is answered in the browser (src/mocks), but <img> loads
// of document previews never go through fetch; this dev-only middleware draws them.
function mockPreviews(): Plugin {
  return {
    name: "medika-mock-previews",
    apply: "serve",
    configureServer(server) {
      if (process.env.VITE_MOCK !== "1") return;
      server.middlewares.use((req, res, next) => {
        const m = /^\/api\/files\/([^/?]+)(\/preview)?/.exec(req.url ?? "");
        if (!m) return next();
        res.setHeader("Content-Type", "image/svg+xml");
        res.end(m[1] === "f_cxr" ? xrayPreviewSvg() : labPreviewSvg(m[1]!));
      });
    },
  };
}

// Dev: `make dev` runs the server on 127.0.0.1:8765 with token "dev"; this proxy adds the
// token to every /api request, so http://127.0.0.1:5173 just works.
const backend = process.env.MEDIKA_API ?? "http://127.0.0.1:8765";
const devToken = process.env.MEDIKA_TOKEN ?? "dev";

export default defineConfig({
  base: "./", // Production runs inside a new cookie directory on every launch.
  plugins: [react(), mockPreviews()],
  build: {
    // The server serves this folder; it is committed so installs need no Node (design §3).
    outDir: fileURLToPath(new URL("../server/medika/webdist", import.meta.url)),
    emptyOutDir: true, // outside the Vite root, so it must be explicit
    assetsInlineLimit: 0, // never inline fonts/images as data: URLs (CSP default-src 'self')
    sourcemap: false,
  },
  test: {
    setupFiles: ["./src/test/setup.ts"],
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: backend, headers: { "X-MEDIKA-Token": devToken } },
    },
  },
});
