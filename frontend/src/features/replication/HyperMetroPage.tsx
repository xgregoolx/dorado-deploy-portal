import { Settings2, Workflow } from "lucide-react";
import { useState } from "react";
import { useFullTopology } from "@/api/queries";
import { PageHeader } from "@/components/layout/PageHeader";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useT } from "@/i18n";
import { useHashTab } from "@/lib/hash-tab";
import { QuorumHostCard, type QuorumParams } from "./QuorumHostCard";
import { SetupCard } from "./SetupCard";
import { TopologyView } from "./TopologyView";
import { useReplicationProject } from "./useReplicationProject";

type Tab = "setup" | "state";
// Mêmes ancres que l'ancienne page HyperMetro.
const HASH: Record<Tab, string> = { setup: "config", state: "etat" };

function StateTab({ local, remote, quorumIp }: { local: string; remote: string; quorumIp: string }) {
  const { data, isPending, error, refetch, isFetching, dataUpdatedAt } = useFullTopology(local, remote, quorumIp, local !== remote);
  if (isPending) return <Skeleton className="h-[32rem] w-full" />;
  if (error || !data) return <p className="text-sm text-destructive">{error?.message}</p>;
  return <TopologyView topo={data} onRefresh={() => void refetch()} refreshing={isFetching} updatedAt={dataUpdatedAt} />;
}

export function HyperMetroPage() {
  const t = useT();
  const h = t.repl.hm;
  const { project, isPending, bays, pair, setPair } = useReplicationProject();
  const [tab, setTab] = useHashTab<Tab>(HASH, "setup");
  const [params, setParams] = useState<QuorumParams | null>(null);
  if (isPending || !project) return <Skeleton className="h-12 w-72" />;
  const quorum: QuorumParams = params ?? {
    quorum_ip: project.replication_params.quorum_ip,
    quorum_name: project.replication_params.quorum_name,
    ca_cn: project.replication_params.ca_cn,
  };

  return (
    <>
      <PageHeader title={h.title} description={h.subtitle} />
      <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)}>
        <TabsList>
          <TabsTrigger value="setup">
            <Settings2 />
            {t.repl.tabs.setup}
          </TabsTrigger>
          <TabsTrigger value="state">
            <Workflow />
            {t.repl.tabs.state}
          </TabsTrigger>
        </TabsList>
        <TabsContent value="setup" className="flex flex-col gap-5">
          <QuorumHostCard params={quorum} onParams={setParams} bays={pair} />
          <SetupCard
            kind="hypermetro"
            title={h.setupTitle}
            bays={bays}
            pair={pair}
            onPair={setPair}
            pairLabels={{ local: t.repl.localBay, remote: t.repl.remoteBay }}
            defaults={{ remote_user: project.replication_params.remote_user, domain_name: project.replication_params.domain_name }}
            extra={quorum}
          />
        </TabsContent>
        <TabsContent value="state">
          <StateTab local={pair.local} remote={pair.remote} quorumIp={quorum.quorum_ip} />
        </TabsContent>
      </Tabs>
    </>
  );
}
