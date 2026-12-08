import { useQueryClient } from "@tanstack/react-query";
import { Download, ExternalLink, History, Loader2, ShieldCheck, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { inspectionReportUrl, useCancelInspection, useInspectionHistory, useInspectionState, useProject, useStartInspection } from "@/api/queries";
import { StatusMessage } from "@/components/layout/StatusMessage";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";
import { InspectionResult } from "./InspectionResult";

function HistoryCard({ bay, currentId }: { bay: string; currentId: string | undefined }) {
  const t = useT();
  const { data } = useInspectionHistory(bay);
  const older = (data ?? []).filter((r) => r.id !== currentId);
  if (!older.length) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <History className="size-4 text-muted-foreground" />
          {t.inspection.history}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="divide-y rounded-lg border">
          {older.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 px-3 py-2">
              <span className="text-[13px] tabular-nums">{r.started.slice(0, 19).replace("T", " ")}</span>
              <Badge variant={r.passed ? "success" : "destructive"} className="tabular-nums">
                {r.pass_rate} %
              </Badge>
              {r.finish.sent && r.finish.success && <Badge variant="success">{t.inspection.verdict.removed}</Badge>}
              <span className="ml-auto flex gap-1">
                <Button size="icon-sm" variant="ghost" asChild>
                  <a href={inspectionReportUrl(bay, r.id)} target="_blank" rel="noreferrer" aria-label={t.inspection.report} title={t.inspection.report}>
                    <ExternalLink />
                  </a>
                </Button>
                <Button size="icon-sm" variant="ghost" asChild>
                  <a href={inspectionReportUrl(bay, r.id, true)} aria-label={t.inspection.download} title={t.inspection.download}>
                    <Download />
                  </a>
                </Button>
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

export function InspectionTab({ bayId }: { bayId: string }) {
  const t = useT();
  const k = t.inspection;
  const qc = useQueryClient();
  const { data: project } = useProject();
  const { data: state, isPending } = useInspectionState(bayId);
  const start = useStartInspection(bayId);
  const cancel = useCancelInspection(bayId);
  const [finish, setFinish] = useState(true);
  const [withPeer, setWithPeer] = useState(true);
  const running = Boolean(state?.running);

  // Fin d'une inspection : l'historique est relu.
  const wasRunning = useRef(running);
  useEffect(() => {
    if (wasRunning.current && !running) void qc.invalidateQueries({ queryKey: ["inspection-history", bayId] });
    wasRunning.current = running;
  }, [running, qc, bayId]);

  if (isPending || !state) return <Skeleton className="h-72 w-full" />;
  const code = (id: string) => project?.bays.find((b) => b.id === id)?.code ?? id;
  const peers = state.available_peers;
  const progress = state.progress;
  const pct = progress && progress.total ? (100 * progress.done) / progress.total : 0;

  return (
    <div className="flex flex-col gap-5">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="size-4 text-muted-foreground" />
            {k.title}
          </CardTitle>
          <CardDescription className="max-w-3xl leading-relaxed">{k.intro}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <p className="text-xs text-muted-foreground">{k.readOnly}</p>
          <div className="flex flex-col gap-2.5">
            <label className="flex cursor-pointer items-start gap-2 text-[13px]">
              <Checkbox className="mt-0.5" checked={finish} disabled={running} onCheckedChange={(v) => setFinish(v === true)} />
              {k.finish}
            </label>
            {peers.length > 0 && (
              <label className="flex cursor-pointer items-start gap-2 text-[13px]">
                <Checkbox className="mt-0.5" checked={withPeer} disabled={running} onCheckedChange={(v) => setWithPeer(v === true)} />
                {fmt(k.withPeer, { bays: peers.map(code).join(", ") })}
              </label>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" onClick={() => start.mutate({ finish, with_peer: withPeer })} disabled={running || start.isPending}>
              {running || start.isPending ? <Loader2 className="animate-spin" /> : <ShieldCheck />}
              {k.run}
            </Button>
            {running && (
              <Button size="sm" variant="outline" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                <Square />
                {k.cancel}
              </Button>
            )}
            {!running && <span className="text-xs text-muted-foreground">{k.duration}</span>}
          </div>
          {running && progress && (
            <div className="flex flex-col gap-1.5" aria-live="polite">
              <div className="flex flex-wrap justify-between gap-2 text-xs">
                <span>{fmt(k.running, { done: progress.done, total: progress.total })}</span>
                <span className="font-mono text-muted-foreground [overflow-wrap:anywhere]">{progress.item}</span>
              </div>
              <Progress value={pct} />
            </div>
          )}
          <StatusMessage status={start.error ? { kind: "error", text: start.error.message } : state.error && !running ? { kind: "error", text: fmt(k.failed, { error: state.error }) } : null} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{k.last}</CardTitle>
        </CardHeader>
        <CardContent>{state.result ? <InspectionResult bay={bayId} result={state.result} /> : <p className="text-[13px] text-muted-foreground">{k.none}</p>}</CardContent>
      </Card>

      <HistoryCard bay={bayId} currentId={state.result?.id} />
    </div>
  );
}
