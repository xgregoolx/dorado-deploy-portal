import type { LunGroupDecl } from "@/api/types";

/** Une LUN par ligne : « NOM TAILLE_GIO » (séparateur espace, ; ou ,). */
export function parseLuns(text: string): LunGroupDecl["luns"] {
  return text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean)
    .map((line) => {
      const [name = "", size = ""] = line.split(/[\s;,]+/);
      return { name, size_gib: Number(size) };
    });
}

export function formatLuns(luns: LunGroupDecl["luns"]): string {
  return luns.map((l) => `${l.name} ${l.size_gib}`).join("\n");
}

/** Série PREFIX01..PREFIXnn sans reprendre un nom déjà présent dans `text`. */
export function generateSeries(text: string, prefix: string, count: number, size: number): string {
  const used = new Set(parseLuns(text).map((l) => l.name));
  const width = Math.max(2, String(count).length);
  const lines: string[] = [];
  for (let n = 1; lines.length < count; n++) {
    const name = prefix + String(n).padStart(width, "0");
    if (!used.has(name)) lines.push(`${name} ${size}`);
  }
  return [text.trim(), ...lines].filter(Boolean).join("\n");
}
