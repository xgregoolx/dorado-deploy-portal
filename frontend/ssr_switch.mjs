// Rendu SSR de SwitchFrontView avec les vraies données, pour vérifier la fidélité.
import { createServer } from "vite";
import { readFileSync, writeFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const inv = JSON.parse(readFileSync(process.argv[2], "utf8"));
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom" });
const { SwitchFrontView } = await vite.ssrLoadModule("/src/features/switch/SwitchFrontView.tsx");
const svg = renderToStaticMarkup(createElement(SwitchFrontView, { inventory: inv }));
await vite.close();

const html = `<!doctype html><html><head><meta charset="utf-8"><style>
  body{margin:0;background:#0f1115;padding:28px;font-family:system-ui}
  .card{background:#171a1f;border:1px solid #2a2e35;border-radius:12px;padding:20px;max-width:1680px}
  h1{color:#e6e8ea;font-size:15px;margin:0 0 14px}
  .w-full{width:100%}
</style></head><body><div class="card">
  <h1>${inv.system.board_type || inv.system.model} — ${inv.system.os_version}</h1>
  ${svg}
</div></body></html>`;
writeFileSync(process.argv[3], html);
console.log("écrit:", process.argv[3]);
