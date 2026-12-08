import type { fr } from "./fr";

/** Même arborescence que fr.ts, chaque feuille étant une chaîne quelconque. */
type Widen<T> = { readonly [K in keyof T]: T[K] extends string ? string : Widen<T[K]> };

export type Messages = Widen<typeof fr>;
export const LOCALES = ["fr", "en", "zh"] as const;
export type Locale = (typeof LOCALES)[number];
