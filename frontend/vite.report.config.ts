import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Bundle des vues matérielles inliné dans le rapport d'installation (DAT) par
// app/install_report.py : un seul fichier IIFE, sans CSS ni chunk séparé.
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  build: {
    outDir: "dist/report",
    emptyOutDir: true,
    sourcemap: false,
    lib: { entry: "src/report/main.tsx", formats: ["iife"], name: "DoradoReportViews", fileName: () => "report-views.js" },
  },
});
