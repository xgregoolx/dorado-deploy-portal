import { useCancelJob } from "@/api/queries";
import type { BayJob } from "@/api/types";
import { JobPanel } from "@/components/job/JobPanel";
import { useT } from "@/i18n";

export function JobCard({ bay, job }: { bay: string; job: BayJob | null | undefined }) {
  const t = useT();
  const cancel = useCancelJob(bay);
  return (
    <JobPanel
      title={job ? t.bayops.job.kinds[job.kind] : t.bayops.job.title}
      job={job}
      onCancel={() => cancel.mutate()}
      cancelPending={cancel.isPending}
      empty={t.bayops.job.none}
    />
  );
}
