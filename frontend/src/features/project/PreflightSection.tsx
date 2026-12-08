import { CircleAlert, CircleCheck, Loader2, Rocket, RefreshCw, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useLocation } from "wouter";
import { useDeployAction, useDeployment, usePreflight } from "@/api/queries";
import type { PreflightCheck, PreflightLevel } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";
import { Section } from "./Section";

const ICON: Record<PreflightLevel, typeof CircleCheck> = { error: CircleAlert, warning: TriangleAlert, ok: CircleCheck };
const TONE: Record<PreflightLevel, string> = { error: "text-destructive", warning: "text-warning", ok: "text-success" };

function goTo(section: string | null) {
  if (section) document.getElementById(`section-${section}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
}

function CheckRow({ check }: { check: PreflightCheck }) {
  const t = useT();
  const Icon = ICON[check.level];
  return (
    <li className="flex items-start gap-3 py-2">
      <Icon className={cn("mt-0.5 size-4 shrink-0", TONE[check.level])} />
      <div className="min-w-0 flex-1">
        <div className="text-[13px] font-medium">{check.title}</div>
        {check.detail && <div className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{check.detail}</div>}
      </div>
      {check.section && check.level !== "ok" && (
        <Button type="button" variant="ghost" size="sm" onClick={() => goTo(check.section)}>
          {t.project.deploy.fix}
        </Button>
      )}
    </li>
  );
}

/** Contrôle avant déploiement (projet enregistré) et bouton « Lancer le déploiement ». */
export function PreflightSection({ dirty }: { dirty: boolean }) {
  const t = useT();
  const d = t.project.deploy;
  const { data, isPending, isFetching, error, refetch } = usePreflight();
  const [showOk, setShowOk] = useState(false);
  const [planOpen, setPlanOpen] = useState(false);
  const [, navigate] = useLocation();
  const { data: deployState } = useDeployment();
  const action = useDeployAction();
  const existing = deployState?.deployment;
  const unfinished = !!existing && existing.status !== "done";

  const errors = data?.checks.filter((c) => c.level === "error") ?? [];
  const warnings = data?.checks.filter((c) => c.level === "warning") ?? [];
  const oks = data?.checks.filter((c) => c.level === "ok") ?? [];
  const canLaunch = !!data?.ready && !dirty;

  return (
    <Section
      id="deploy"
      delay={0.24}
      title={
        <span className="flex items-center gap-2">
          {d.title}
          {data && (data.ready ? <Badge variant="success">{d.ready}</Badge> : <Badge variant="destructive">{fmt(d.blocking, { n: errors.length })}</Badge>)}
        </span>
      }
      description={d.hint}
    >
      {isPending ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" />
          {t.common.loading}
        </div>
      ) : error || !data ? (
        <p className="text-sm text-destructive">{error?.message}</p>
      ) : (
        <div className="flex flex-col gap-4">
          {dirty && (
            <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs">{d.dirty}</p>
          )}
          {(errors.length > 0 || warnings.length > 0) && (
            <ul className="divide-y">
              {[...errors, ...warnings].map((c) => (
                <CheckRow key={c.id} check={c} />
              ))}
            </ul>
          )}
          {oks.length > 0 && (
            <div>
              <button type="button" className="text-xs text-muted-foreground hover:text-foreground" onClick={() => setShowOk((v) => !v)}>
                {fmt(showOk ? d.hideOk : d.showOk, { n: oks.length })}
              </button>
              {showOk && (
                <ul className="mt-1 divide-y">
                  {oks.map((c) => (
                    <CheckRow key={c.id} check={c} />
                  ))}
                </ul>
              )}
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2 border-t pt-4">
            <Button type="button" size="lg" disabled={!canLaunch} onClick={() => setPlanOpen(true)}>
              <Rocket />
              {d.launch}
            </Button>
            <Button type="button" variant="ghost" size="icon-sm" aria-label={t.common.refresh} title={t.common.refresh} onClick={() => void refetch()}>
              <RefreshCw className={cn(isFetching && "animate-spin")} />
            </Button>
            {!canLaunch && <span className="text-xs text-muted-foreground">{dirty ? d.saveFirst : d.fixFirst}</span>}
          </div>
        </div>
      )}

      <Dialog open={planOpen} onOpenChange={setPlanOpen}>
        <DialogContent closeLabel={t.app.close} className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{d.planTitle}</DialogTitle>
            <DialogDescription>{d.planHint}</DialogDescription>
          </DialogHeader>
          <ol className="flex max-h-[55vh] flex-col gap-2 overflow-y-auto py-1">
            {data?.plan.map((step, i) => (
              <li key={step.id} className="flex gap-3 rounded-lg border p-3">
                <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold">{i + 1}</span>
                <div className="min-w-0">
                  <div className="text-sm font-medium">{step.title}</div>
                  <div className="text-xs text-muted-foreground">{step.detail}</div>
                </div>
              </li>
            ))}
          </ol>
          {unfinished && <p className="text-xs text-muted-foreground">{d.unfinished}</p>}
          {action.error && <p className="text-xs text-destructive">{action.error.message}</p>}
          <DialogFooter>
            <Button variant="outline" onClick={() => setPlanOpen(false)}>
              {t.app.close}
            </Button>
            {unfinished ? (
              <Button onClick={() => navigate("/deploy")}>
                <Rocket />
                {d.resume}
              </Button>
            ) : (
              <Button
                disabled={action.isPending}
                onClick={() => action.mutate({ action: "start" }, { onSuccess: () => navigate("/deploy") })}
              >
                {action.isPending ? <Loader2 className="animate-spin" /> : <Rocket />}
                {d.start}
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Section>
  );
}
