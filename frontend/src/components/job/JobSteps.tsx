import { Check, ChevronRight, Circle, CircleAlert, CircleDashed, Loader2, TriangleAlert } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { JobStep, JobStepStatus } from "@/api/types";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";

const STATUS: Record<JobStepStatus, { icon: typeof Check; className: string; spin?: boolean }> = {
  pending: { icon: Circle, className: "text-muted-foreground/50" },
  running: { icon: Loader2, className: "text-primary", spin: true },
  ok: { icon: Check, className: "text-success" },
  todo: { icon: CircleDashed, className: "text-warning" },
  warn: { icon: TriangleAlert, className: "text-warning" },
  error: { icon: CircleAlert, className: "text-destructive" },
};

/** Nombre d'étapes terminées (ok) sur le total, sous-étapes non comprises. */
export function stepProgress(steps: JobStep[]): { done: number; total: number } {
  return { done: steps.filter((s) => s.status === "ok").length, total: steps.length };
}

function StepRow({ step, index, path, depth }: { step: JobStep; index: number; path: string; depth: number }) {
  const t = useT();
  const id = `${path}${step.key}`;
  const s = STATUS[step.status];
  const Icon = s.icon;
  const hasSub = Boolean(step.substeps?.length);
  // Sous-étapes ouvertes d'office quand l'étape tourne ou a échoué.
  const [openSub, setOpenSub] = useState<boolean | null>(null);
  const [openLog, setOpenLog] = useState(false);
  const subVisible = openSub ?? (step.status === "running" || step.status === "error");

  return (
    <li className={cn("rounded-lg", depth === 0 && "border bg-card", step.status === "running" && depth === 0 && "border-primary/40 ring-1 ring-primary/15")}>
      <div className={cn("flex items-start gap-2.5", depth === 0 ? "p-3" : "px-2 py-1.5")}>
        <span className="mt-0.5 w-4 shrink-0 text-right text-xs tabular-nums text-muted-foreground">{index + 1}</span>
        <motion.span key={step.status} initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className="mt-0.5 shrink-0">
          <Icon className={cn("size-4", s.className, s.spin && "animate-spin")} />
        </motion.span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <span className={cn("text-[13px] font-medium", step.status === "pending" && "text-muted-foreground")}>{step.label}</span>
            <span className={cn("text-[11px]", s.className)}>{t.bayops.job.status[step.status]}</span>
          </div>
          {step.detail && <div className="mt-0.5 whitespace-pre-wrap text-xs text-muted-foreground [overflow-wrap:anywhere]">{step.detail}</div>}
          {(hasSub || step.log.length > 0) && (
            <div className="mt-1.5 flex flex-wrap gap-3">
              {hasSub && (
                <button type="button" onClick={() => setOpenSub(!subVisible)} className="flex items-center gap-1 text-xs text-primary hover:underline">
                  <ChevronRight className={cn("size-3 transition-transform", subVisible && "rotate-90")} />
                  {fmt(t.bayops.job.steps, stepProgress(step.substeps ?? []))}
                </button>
              )}
              {step.log.length > 0 && (
                <button type="button" onClick={() => setOpenLog((o) => !o)} className="flex items-center gap-1 text-xs text-primary hover:underline">
                  <ChevronRight className={cn("size-3 transition-transform", openLog && "rotate-90")} />
                  {fmt(t.bayops.job.log, { n: step.log.length })}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      <AnimatePresence initial={false}>
        {openLog && (
          <motion.pre
            key="log"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            className={cn("max-h-64 overflow-auto rounded-md bg-muted/60 p-2.5 font-mono text-[11px] leading-relaxed", depth === 0 ? "mx-3 mb-3" : "mx-2 mb-1.5")}
          >
            {step.log.join("\n")}
          </motion.pre>
        )}
        {hasSub && subVisible && (
          <motion.div key="sub" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
            <JobSteps steps={step.substeps ?? []} path={`${id}/`} depth={depth + 1} className={cn("border-l-2 border-border", depth === 0 ? "mx-3 mb-3 ml-9" : "mb-1.5 ml-7")} />
          </motion.div>
        )}
      </AnimatePresence>
    </li>
  );
}

/** Étapes d'un job, avec les sous-étapes des jobs qu'elles lancent (arbre récursif). */
export function JobSteps({ steps, path = "", depth = 0, className }: { steps: JobStep[]; path?: string; depth?: number; className?: string }) {
  return (
    <ol className={cn("flex flex-col", depth === 0 ? "gap-2" : "gap-0", className)}>
      {steps.map((s, i) => (
        <StepRow key={`${path}${s.key}`} step={s} index={i} path={path} depth={depth} />
      ))}
    </ol>
  );
}
