import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import pkg from "./package.json";

// Embedded in the client so an already open Mini App shows its loaded build.
const buildId = new Date().toISOString().replace(/[-:]/g, "").replace(/T/, "-").slice(0, 15);
const release = { version: pkg.version, build: buildId };

export default defineConfig({
  plugins: [
    react(),
    {
      name: "release-metadata",
      generateBundle() {
        this.emitFile({ type: "asset", fileName: "version.json", source: JSON.stringify(release) });
      },
    },
  ],
  define: {
    __APP_VERSION__: JSON.stringify(release.version),
    __BUILD_ID__: JSON.stringify(release.build),
  },
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
