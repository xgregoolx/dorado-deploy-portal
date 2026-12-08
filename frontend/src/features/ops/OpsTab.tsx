import { useQueryClient } from "@tanstack/react-query";
import { Info, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { useBackups, useBayJob, useStartJob } from "@/api/queries";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { CleanupCard, FactoryCard, RestoreCard } from "./ActionCards";
import { BackupsCard } from "./BackupsCard";
import { JobCard } from "./JobCard";

export function OpsTab({ bayId }: { bayId: string }) {
  const t = useT();
  const qc = useQueryClient();
  const backups = useBackups(bayId);
  const { data: job } = useBayJob(bayId);
  const start = useStartJob(bayId);
  const [picked, setPicked] = useState("");
  const running = Boolean(job?.running);

  // Sauvegarde choisie par défaut : la plus récente de cette baie.
  useEffect(() => {
    const data = backups.data;
    if (!data || picked) return;
    const own = data.backups.find((b) => !b.error) ?? data.all.find((b) => !b.error);
    if (own) setPicked(own.id);
  }, [backups.data, picked]);

  // Fin d'une opération : tout ce qui dépend de la baie est relu.
  const wasRunning = useRef(running);
  useEffect(() => {
    if (wasRunning.current && !running) void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "bay-job" });
    wasRunning.current = running;
  }, [running, qc]);

  if (backups.isPending) return <Skeleton className="h-96 w-full" />;
  if (backups.error || !backups.data) {
    return (
      <p className="flex items-start gap-2 text-sm text-destructive">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" />
        {backups.error?.message}
      </p>
    );
  }
  const data = backups.data;
  const busy = running || start.isPending;
  const tracker = <JobCard bay={bayId} job={job} />;

  return (
    <div className="flex flex-col gap-5">
      <div className="max-w-3xl space-y-2 text-[13px] leading-relaxed text-muted-foreground">
        <p>{t.bayops.intro}</p>
        <p className="flex items-start gap-1.5 font-medium text-foreground">
          <Info className="mt-0.5 size-4 shrink-0 text-warning" />
          {t.bayops.noData}
        </p>
      </div>
      {running && (
        <motion.div initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }}>
          {tracker}
        </motion.div>
      )}
      <BackupsCard bay={bayId} data={data} picked={picked} onPick={setPicked} busy={busy} />
      <RestoreCard start={start} busy={busy} backups={data.all} picked={picked} onPick={setPicked} ownEsn={data.esn} />
      <div className="grid gap-5 lg:grid-cols-2">
        <CleanupCard start={start} busy={busy} esn={data.esn} />
        <FactoryCard start={start} busy={busy} esn={data.esn} job={job} />
      </div>
      {!running && tracker}
    </div>
  );
}
