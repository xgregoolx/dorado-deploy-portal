import type { LunGroupDecl } from "@/api/types";

/** Unité de saisie des tailles : la baie compte en Gio, 1 Tio = 1024 Gio. */
export type SizeUnit = "GiB" | "TiB";
export const UNIT_GIB: Record<SizeUnit, number> = { GiB: 1, TiB: 1024 };

const SIZE_RE = /^(\d+(?:[.,]\d+)?)\s*(g|gb|gio|gib|go|t|tb|tio|tib|to)?$/i;

/** Taille saisie (« 2 », « 1,5 », « 2T », « 500 GB ») -> Gio entiers ; NaN si illisible. */
export function sizeToGib(text: string, unit: SizeUnit): number {
  const m = SIZE_RE.exec(text.trim());
  if (!m) return NaN;
  const value = Number(m[1]!.replace(",", "."));
  const suffix = (m[2] ?? "").toLowerCase();
  const factor = suffix ? (suffix.startsWith("t") ? 1024 : 1) : UNIT_GIB[unit];
  return Math.round(value * factor);
}

/** Une LUN par ligne : « NOM TAILLE » (séparateur espace, ; ou ,), taille dans `unit`
 *  sauf suffixe explicite (G/GB/Gio, T/TB/Tio). */
export function parseLuns(text: string, unit: SizeUnit = "GiB"): LunGroupDecl["luns"] {
  return text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean)
    .map((line) => {
      const m = /^([^\s;,]+)[\s;,]+(.*)$/.exec(line);
      return { name: m ? m[1]! : line, size_gib: sizeToGib(m ? m[2]! : "", unit) };
    });
}

/** Unité d'affichage d'un groupe existant : Tio si toutes les tailles en sont des multiples. */
export function preferredUnit(luns: LunGroupDecl["luns"]): SizeUnit {
  return luns.length > 0 && luns.every((l) => l.size_gib % 1024 === 0) ? "TiB" : "GiB";
}

export function formatLuns(luns: LunGroupDecl["luns"], unit: SizeUnit = "GiB"): string {
  return luns.map((l) => `${l.name} ${l.size_gib / UNIT_GIB[unit]}`).join("\n");
}

/** Taille lisible : « 2 Tio », « 1,5 Tio » ou « 500 Gio ». */
export function formatSize(gib: number, labels: { gib: string; tib: string }): string {
  if (gib >= 1024) {
    const tib = Math.round((gib / 1024) * 100) / 100;
    return `${tib.toLocaleString()} ${labels.tib}`;
  }
  return `${gib} ${labels.gib}`;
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
