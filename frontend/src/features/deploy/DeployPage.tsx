import { Check, Circle, CircleAlert, CircleCheck, CircleDashed, CircleMinus, Copy, Download, ExternalLink, FileText, Hand, Loader2, Play, RotateCcw, SkipForward, Square } from "lucide-react";
import { useState } from "react";
import { Link, useLocation } from "wouter";
import { useDeployAction, useDeployment, useGenerateReport, useReports } from "@/api/queries";
import type { DeployStep, DeployStepStatus, Deployment } from "@/api/types";
import { PageHeader } from "@/components/layout/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { useI18n, useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";

const ICON: Record<DeployStepStatus, typeof Circle> = {
  pending: Circle, running: Loader2, waiting: Hand, ok: CircleCheck, error: CircleAlert, skipped: CircleMinus,
};
const TONE: Record<DeployStepStatus, string> = {
  pending: "text-muted-foreground/50", running: "text-primary animate-spin", waiting: "text-warning",
  ok: "text-success", error: "text-destructive", skipped: "text-muted-foreground",
};
const SUB_TONE: Record<string, string> = { ok: "text-success", error: "text-destructive", running: "text-primary", warn: "text-warning" };

function Log({ lines }: { lines: string[] }) {
  const t = useT();
  if (!lines.length) return null;
  return (
    <details className="mt-2 text-xs">
      <summary className="cursor-pointer text-muted-foreground hover:text-foreground">{t.deployPage.log} ({lines.length})</summary>
      <pre className="mt-1 max-h-60 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap">{lines.join("\n")}</pre>
    </details>
  );
}

/** Actions de l'étape courante : formulaire de la porte, Continuer / Réessayer / Ignorer. */
function StepActions({ step, run }: { step: DeployStep; run: Deployment }) {
  const t = useT();
  const d = t.deployPage;
  const action = useDeployAction();
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const fields = step.gate?.fields ?? [];
  const busy = action.isPending || run.running;
  const resume = () => action.mutate({ action: "continue", inputs }, { onSuccess: () => setInputs({}) });
  return (
    <div className="mt-3 flex flex-col gap-3">
      {step.gate && (
        <div className="rounded-md border border-warning/40 bg-warning/10 p-3 text-[13px]">
          <p>{step.gate.text}</p>
          {step.gate.link && (
            <Link href={step.gate.link.href} className="mt-2 inline-block text-xs font-medium text-primary underline-offset-2 hover:underline">
              {step.gate.link.label} →
            </Link>
          )}
        </div>
      )}
      {fields.map((f) => (
        <div key={f.name} className="flex max-w-sm flex-col gap-1.5">
          <Label htmlFor={`deploy-${f.name}`}>{f.label}</Label>
          <Input
            id={`deploy-${f.name}`}
            type={f.type}
            autoComplete="new-password"
            value={inputs[f.name] ?? ""}
            onChange={(e) => setInputs((v) => ({ ...v, [f.name]: e.target.value }))}
          />
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        {step.status === "waiting" && (
          <Button disabled={busy || fields.some((f) => !inputs[f.name])} onClick={resume}>
            {action.isPending ? <Loader2 className="animate-spin" /> : <Play />}
            {d.continue}
          </Button>
        )}
        {(step.status === "error" || run.status === "stopped") && (
          <Button disabled={busy} onClick={resume}>
            <RotateCcw />
            {d.retry}
          </Button>
        )}
        <Button variant="outline" disabled={busy} onClick={() => action.mutate({ action: "skip" })}>
          <SkipForward />
          {d.skip}
        </Button>
      </div>
      {action.error && <p className="text-xs text-destructive">{action.error.message}</p>}
    </div>
  );
}

/** Liste des WWPN (étape « ports FC ») à copier pour l'équipe SAN. */
function CopyWwpn({ step }: { step: DeployStep }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const text = (step.substeps ?? []).map((s) => `${s.label}\t${s.detail.split(" · ")[0]}`).join("\n");
  return (
    <Button
      variant="outline"
      size="sm"
      className="mt-2"
      onClick={() =>
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 2000);
        })
      }
    >
      {copied ? <Check /> : <Copy />}
      {copied ? t.deployPage.copied : t.deployPage.copyWwpn}
    </Button>
  );
}

function StepRow({ step, index, run }: { step: DeployStep; index: number; run: Deployment }) {
  const isLast = index === run.steps.length - 1;
  const t = useT();
  const isCurrent = index === run.current && run.status !== "done";
  const Icon = ICON[step.status];
  return (
    <li className={cn("relative flex gap-3 pb-5 last:pb-0", step.status === "pending" && "opacity-70")}>
      {!isLast && <span className="absolute left-[11px] top-7 bottom-0 w-px bg-border" aria-hidden />}
      <Icon className={cn("relative z-10 mt-0.5 size-6 shrink-0 rounded-full bg-background p-0.5", TONE[step.status])} />
      <div className={cn("min-w-0 flex-1", isCurrent && "rounded-lg border bg-card p-3 shadow-sm")}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">{step.title}</span>
          {step.status !== "pending" && (
            <Badge variant={step.status === "ok" ? "success" : step.status === "error" ? "destructive" : step.status === "waiting" ? "warning" : "secondary"}>
              {t.deployPage.step[step.status]}
            </Badge>
          )}
        </div>
        <p className="text-xs text-muted-foreground">{step.detail}</p>
        {step.message && (
          <p className={cn("mt-1 text-[13px] [overflow-wrap:anywhere]", step.status === "error" && "text-destructive")}>{step.message}</p>
        )}
        {step.substeps && (
          <ul className="mt-2 flex flex-col gap-1 border-l pl-3 text-xs">
            {step.substeps.map((s) => (
              <li key={s.key} className="flex gap-2">
                <span className={cn("w-12 shrink-0 font-mono", SUB_TONE[s.status] ?? "text-muted-foreground")}>{s.status}</span>
                <span className="min-w-0">
                  {s.label}
                  {s.detail && <span className="text-muted-foreground"> · {s.detail}</span>}
                </span>
              </li>
            ))}
          </ul>
        )}
        {step.id.endsWith(".fc") && step.substeps?.length ? <CopyWwpn step={step} /> : null}
        {step.link && step.status === "ok" && (
          <a
            href={step.link.href}
            target="_blank"
            rel="noreferrer"
            className="mt-2 inline-flex items-center gap-1.5 text-[13px] font-medium text-primary underline-offset-2 hover:underline"
          >
            <FileText className="size-4" />
            {step.link.label}
            <ExternalLink className="size-3" />
          </a>
        )}
        {isCurrent && (step.status === "waiting" || step.status === "error" || (run.status === "stopped" && step.status !== "running")) && (
          <StepActions step={step} run={run} />
        )}
        <Log lines={step.log} />
      </div>
    </li>
  );
}

/** Rapports d'installation (DAT) : générés en fin de déroulé ou à la demande. */
function ReportsCard() {
  const t = useT();
  const r = t.deployPage.reports;
  const { locale } = useI18n();
  const { data: reports } = useReports();
  const generate = useGenerateReport();
  return (
    <Card className="mt-8">
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div>
          <CardTitle>{r.title}</CardTitle>
          <CardDescription>{r.hint}</CardDescription>
        </div>
        <Button variant="outline" size="sm" disabled={generate.isPending} onClick={() => generate.mutate()}>
          {generate.isPending ? <Loader2 className="animate-spin" /> : <FileText />}
          {generate.isPending ? r.generating : r.generate}
        </Button>
      </CardHeader>
      <CardContent>
        {generate.error && <p className="mb-2 text-xs text-destructive">{generate.error.message}</p>}
        {!reports?.length ? (
          <p className="text-sm text-muted-foreground">{r.none}</p>
        ) : (
          <ul className="divide-y">
            {reports.map((rep) => (
              <li key={rep.id} className="flex flex-wrap items-center gap-2 py-2">
                <FileText className="size-4 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate font-mono text-xs" title={rep.id}>{rep.id}</span>
                <span className="text-xs text-muted-foreground">{new Date(rep.created).toLocaleString(locale)}</span>
                <Button asChild variant="ghost" size="sm">
                  <a href={`/api/reports/${encodeURIComponent(rep.id)}`} target="_blank" rel="noreferrer">
                    <ExternalLink />
                    {r.open}
                  </a>
                </Button>
                <Button asChild variant="ghost" size="icon-sm" aria-label={r.download} title={r.download}>
                  <a href={`/api/reports/${encodeURIComponent(rep.id)}?download=1`}>
                    <Download />
                  </a>
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export function DeployPage() {
  const t = useT();
  const d = t.deployPage;
  const [, navigate] = useLocation();
  const { data, isPending, error } = useDeployment();
  const action = useDeployAction();
  const [confirmReset, setConfirmReset] = useState(false);
  const run = data?.deployment;

  if (isPending) return <Skeleton className="h-64 w-full" />;
  if (error) return <p className="text-sm text-destructive">{error.message}</p>;

  if (!run) {
    return (
      <>
        <PageHeader title={d.title} description={d.subtitle} />
        <Card className="flex flex-col items-start gap-3 p-5 text-sm text-muted-foreground">
          <CircleDashed className="size-5" />
          {d.none}
          <Button variant="outline" onClick={() => navigate("/")}>{d.toProject}</Button>
        </Card>
        <ReportsCard />
      </>
    );
  }

  const done = run.steps.filter((s) => s.status === "ok" || s.status === "skipped").length;
  const statusVariant = run.status === "done" ? "success" : run.status === "error" ? "destructive" : run.status === "waiting" ? "warning" : "default";

  return (
    <>
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-3">
            {d.title}
            <Badge variant={statusVariant}>{d.status[run.status]}</Badge>
          </span>
        }
        description={d.subtitle}
        actions={
          <div className="flex flex-wrap gap-2">
            {run.running && (
              <Button variant="outline" size="sm" disabled={action.isPending} onClick={() => action.mutate({ action: "stop" })}>
                <Square />
                {d.stop}
              </Button>
            )}
            {!run.running &&
              (confirmReset ? (
                <span className="flex flex-wrap items-center gap-2 text-xs">
                  {d.restartConfirm}
                  <Button size="sm" variant="destructive" onClick={() => action.mutate({ action: "reset" }, { onSuccess: () => navigate("/") })}>
                    {t.common.confirm}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setConfirmReset(false)}>
                    {t.common.cancel}
                  </Button>
                </span>
              ) : (
                <Button variant="ghost" size="sm" onClick={() => setConfirmReset(true)}>
                  <RotateCcw />
                  {d.restart}
                </Button>
              ))}
          </div>
        }
      />
      <div className="mb-5 flex items-center gap-3">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
          <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${(done / run.steps.length) * 100}%` }} />
        </div>
        <span className="text-xs text-muted-foreground">{fmt(d.progress, { done, total: run.steps.length })}</span>
      </div>
      {action.error && <p className="mb-3 text-sm text-destructive">{action.error.message}</p>}
      <ol className="flex flex-col">
        {run.steps.map((s, i) => (
          <StepRow key={s.id} step={s} index={i} run={run} />
        ))}
      </ol>
      <ReportsCard />
    </>
  );
}
