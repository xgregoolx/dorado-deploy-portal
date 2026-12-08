import { Activity, Loader2, Square } from "lucide-react";
import type { ReactNode } from "react";
import type { JobStep } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";
import { JobSteps, stepProgress } from "./JobSteps";

/** Ce qu'ont en commun les jobs baie (bay_ops) et réplication (hypermetro). */
export interface JobLike {
  running: boolean;
  dry_run: boolean;
  started_at: string | null;
  finished_at: string | null;
  steps: JobStep[];
  from_file?: boolean;
}

export function JobPanel({
  title,
  job,
  onCancel,
  cancelPending = false,
  empty,
}: {
  title: ReactNode;
  job: JobLike | null | undefined;
  onCancel: () => void;
  cancelPending?: boolean;
  empty: string;
}) {
  const t = useT();
  const j = t.bayops.job;
  const progress = job ? stepProgress(job.steps) : { done: 0, total: 0 };
  const time = (at: string | null) => (at ?? "").replace("T", " ");

  return (
    <Card className={job?.running ? "border-primary/40" : ""}>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div className="min-w-0">
          <CardTitle className="flex flex-wrap items-center gap-2">
            {job?.running ? <Loader2 className="size-4 animate-spin text-primary" /> : <Activity className="size-4 text-muted-foreground" />}
            {title}
            {job?.dry_run && <Badge variant="outline">{j.check}</Badge>}
            {job?.from_file && <Badge variant="secondary">{j.last}</Badge>}
          </CardTitle>
          {job && (
            <CardDescription>
              {fmt(j.started, { at: time(job.started_at) })}
              {job.finished_at && ` · ${fmt(j.finished, { at: time(job.finished_at) })}`}
            </CardDescription>
          )}
        </div>
        {job?.running && (
          <Button size="sm" variant="destructive-outline" onClick={onCancel} disabled={cancelPending}>
            <Square />
            {j.cancel}
          </Button>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {job ? (
          <>
            <div className="flex items-center gap-3">
              <Progress value={(100 * progress.done) / Math.max(1, progress.total)} />
              <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{fmt(j.steps, progress)}</span>
            </div>
            <JobSteps steps={job.steps} />
          </>
        ) : (
          <p className="text-[13px] text-muted-foreground">{empty}</p>
        )}
      </CardContent>
    </Card>
  );
}
