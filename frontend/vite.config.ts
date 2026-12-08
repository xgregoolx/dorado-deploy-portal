import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Servi par Flask sous /ui/ (cf main.py) ; en dev, l'API Flask est relayée.
export default defineConfig({
  base: "/ui/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, proxy: { "/api": "http://localhost:5000" } },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 600 },
});
