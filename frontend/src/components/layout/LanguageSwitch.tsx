import { motion } from "motion/react";
import { type Locale, LOCALES, useI18n } from "@/i18n";
import { cn } from "@/lib/utils";

const LABELS: Record<Locale, { short: string; name: string }> = {
  fr: { short: "FR", name: "Français" },
  en: { short: "EN", name: "English" },
  zh: { short: "中文", name: "简体中文" },
};

export function LanguageSwitch() {
  const { locale, setLocale, t } = useI18n();
  return (
    <div role="radiogroup" aria-label={t.app.language} className="flex items-center rounded-lg border bg-card/60 p-0.5">
      {LOCALES.map((l) => {
        const active = l === locale;
        return (
          <button
            key={l}
            type="button"
            role="radio"
            aria-checked={active}
            title={LABELS[l].name}
            lang={l}
            onClick={() => setLocale(l)}
            className={cn(
              "relative h-7 min-w-9 rounded-md px-2 text-xs font-semibold transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
              active ? "text-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {active && (
              <motion.span
                layoutId="lang-active"
                className="absolute inset-0 rounded-md bg-accent"
                transition={{ type: "spring", stiffness: 500, damping: 38 }}
              />
            )}
            <span className="relative">{LABELS[l].short}</span>
          </button>
        );
      })}
    </div>
  );
}
