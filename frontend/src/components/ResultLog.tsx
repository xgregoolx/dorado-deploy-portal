import { CheckCircle2, CircleAlert, MinusCircle } from "lucide-react";
import { motion } from "motion/react";
import type { ApplyLog } from "@/api/types";
import { useT } from "@/i18n";

export interface ResultEntry extends ApplyLog {
  title: string;
}

/** Bilan d'une application : actions faites et erreurs, par objet. */
export function ResultLog({ entries }: { entries: ResultEntry[] }) {
  const t = useT();
  if (!entries.length) return null;
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="rounded-lg border bg-muted/30 p-3">
      <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">{t.ops.results}</div>
      <ul className="space-y-2 text-[13px]">
        {entries.map((e, i) => {
          const Icon = e.errors.length ? CircleAlert : e.actions.length ? CheckCircle2 : MinusCircle;
          const color = e.errors.length ? "text-destructive" : e.actions.length ? "text-success" : "text-muted-foreground";
          return (
            <li key={i} className="flex gap-2">
              <Icon className={`mt-0.5 size-4 shrink-0 ${color}`} />
              <div className="min-w-0">
                <div className="font-medium">{e.title}</div>
                {e.actions.map((a, j) => (
                  <div key={`a${j}`} className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{a}</div>
                ))}
                {e.errors.map((a, j) => (
                  <div key={`e${j}`} className="text-xs text-destructive [overflow-wrap:anywhere]">{a}</div>
                ))}
                {!e.actions.length && !e.errors.length && <div className="text-xs text-muted-foreground">{t.ops.noAction}</div>}
              </div>
            </li>
          );
        })}
      </ul>
    </motion.div>
  );
}
