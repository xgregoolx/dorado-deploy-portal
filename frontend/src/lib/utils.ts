import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

/** Remplace les jetons `{nom}` d'un message traduit. */
export function fmt(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) => (key in values ? String(values[key]) : match));
}

const BYTE_UNITS = { fr: ["o", "Ko", "Mo", "Go", "To", "Po"], si: ["B", "KB", "MB", "GB", "TB", "PB"] } as const;

/** Capacité en unités décimales, comme DeviceManager (3,84 To). */
export function formatBytes(bytes: number | null | undefined, locale: string = "fr"): string {
  if (!bytes) return "–";
  const units = locale === "fr" ? BYTE_UNITS.fr : BYTE_UNITS.si;
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  const digits = value < 10 && unit > 0 ? 2 : 1;
  return `${new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(value)} ${units[unit]}`;
}
