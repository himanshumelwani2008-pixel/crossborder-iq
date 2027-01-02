/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin, type PreviewServer, type ViteDevServer } from "vite";

import { createProxy, loadConfig, statusHandler } from "./server/proxy.mjs";

/** Mounts the local BFF (server/proxy.mjs) in the dev and preview servers.
 * It runs in Node: CBIQ_INTERNAL_API_KEY is read from process.env here and is
 * never given to the browser bundle (only VITE_ variables are). */
function localBff(): Plugin {
  const mount = (server: ViteDevServer | PreviewServer) => {
    const config = loadConfig(process.env);
    server.middlewares.use(statusHandler(config));
    server.middlewares.use(createProxy(config));
  };
  return { name: "cbiq-local-bff", configureServer: mount, configurePreviewServer: mount };
}

export default defineConfig({
  plugins: [react(), localBff()],
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true },
  build: { sourcemap: false },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}", "server/**/*.test.mjs"],
  },
});
