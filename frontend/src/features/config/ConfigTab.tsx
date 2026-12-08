import { TriangleAlert } from "lucide-react";
import { useConfigStatus, useProject } from "@/api/queries";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { LicenseCard } from "./LicenseCard";
import { PoolCard } from "./PoolCard";
import { ServersCard } from "./ServersCard";

export function ConfigTab({ bayId }: { bayId: string }) {
  const { data, isPending, error } = useConfigStatus(bayId);
  const { data: project } = useProject();
  if (isPending) {
    return (
      <div className="grid gap-5 lg:grid-cols-2">
        {Array.from({ length: 4 }, (_, i) => (
          <Skeleton key={i} className="h-56" />
        ))}
      </div>
    );
  }
  if (error || !data) {
    return (
      <Card className="flex items-start gap-3 p-5 text-sm text-destructive">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" />
        <span className="[overflow-wrap:anywhere]">{error?.message}</span>
      </Card>
    );
  }
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <LicenseCard bay={bayId} license={data.license} />
      <PoolCard bay={bayId} pool={data.pool} />
      <ServersCard
        bay={bayId}
        kind="ntp"
        current={data.ntp.servers}
        project={project?.common.ntp ?? []}
        disabled={!data.ntp.enabled && data.ntp.servers.length > 0}
      />
      <ServersCard bay={bayId} kind="dns" current={data.dns.servers} project={project?.common.dns ?? []} />
    </div>
  );
}
