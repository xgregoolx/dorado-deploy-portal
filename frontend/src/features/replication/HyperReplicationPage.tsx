import { ArrowRight, Link2, RefreshCw, Repeat2 } from "lucide-react";
import { useHrStatus } from "@/api/queries";
import type { HrSide, HyperReplicationStatus, LinkStatus } from "@/api/types";
import { PageHeader } from "@/components/layout/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";
import { SetupCard } from "./SetupCard";
import { useReplicationProject } from "./useReplicationProject";

const BADGE: Record<LinkStatus, "success" | "warning" | "secondary"> = { normal: "success", abnormal: "warning", unknown: "secondary" };

function SideCard({ side, title }: { side: HrSide; title: string }) {
  const t = useT();
  const f = t.repl.hr.linkFields;
  return (
    <div className="min-w-0 rounded-lg border p-3">
      <div className="text-xs text-muted-foreground">{title}</div>
      <div className="mt-0.5 font-medium">{side.label}</div>
      <div className="font-mono text-xs text-muted-foreground">{side.esn ?? "?"}</div>
      {side.error ? (
        <p className="mt-2 text-xs text-destructive">{side.error}</p>
      ) : (
        <div className="mt-2 space-y-0.5 text-xs">
          <div>{fmt(f.lifs, { n: side.rep_lifs.length })}</div>
          <div className={side.remote_device?.link_up ? "text-success" : "text-warning"}>
            {side.remote_device ? fmt(f.rd, { name: side.remote_device.name, links: side.remote_device.links }) : f.noRd}
          </div>
        </div>
      )}
    </div>
  );
}

function StatusCard({ data, onRefresh, refreshing }: { data: HyperReplicationStatus; onRefresh: () => void; refreshing: boolean }) {
  const t = useT();
  const r = t.repl.hr;
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2">
          <Repeat2 className="size-4 text-muted-foreground" />
          {r.stateTitle}
        </CardTitle>
        <Button size="icon-sm" variant="ghost" aria-label={t.repl.refresh} onClick={onRefresh}>
          <RefreshCw className={cn(refreshing && "animate-spin")} />
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div className="grid items-center gap-3 md:grid-cols-[1fr_auto_1fr]">
          <SideCard side={data.primary} title={t.repl.primaryBay} />
          <div className="flex flex-col items-center gap-1 text-xs text-muted-foreground">
            <Link2 className="size-4" />
            <Badge variant={BADGE[data.link]}>{t.progress.link[data.link]}</Badge>
            <ArrowRight className="hidden size-4 md:block" />
          </div>
          <SideCard side={data.secondary} title={t.repl.secondaryBay} />
        </div>
        <div>
          <h3 className="mb-2 text-[13px] font-medium">{r.pairs}</h3>
          {data.pairs.length ? (
            <ul className="divide-y rounded-lg border">
              {data.pairs.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2 text-xs">
                  <span className="font-mono font-medium">{p.local}</span>
                  <ArrowRight className="size-3 text-muted-foreground" />
                  <span className="font-mono">{p.remote}</span>
                  <Badge variant="outline">
                    {r.modes[p.mode]}
                    {p.period_s ? ` · ${fmt(r.period, { s: p.period_s })}` : ""}
                  </Badge>
                  <Badge variant={p.normal ? "success" : "warning"}>{p.status}</Badge>
                  {p.cg && <Badge variant="secondary">{p.cg}</Badge>}
                  {p.secondary_access && <span className="text-muted-foreground">{r.pairCols.secondary} : {p.secondary_access}</span>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[13px] text-muted-foreground">{r.noPair}</p>
          )}
        </div>
        <div>
          <h3 className="mb-2 text-[13px] font-medium">{r.cgs}</h3>
          {data.cgs.length ? (
            <ul className="flex flex-wrap gap-2">
              {data.cgs.map((c) => (
                <li key={c.id} className="flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs">
                  <span className="font-medium">{c.name}</span>
                  <Badge variant={c.normal ? "success" : "warning"}>{c.status}</Badge>
                  <span className="text-muted-foreground">
                    {r.modes[c.mode]} · {fmt(r.cgPairs, { n: c.pairs })}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[13px] text-muted-foreground">{r.noCg}</p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export function HyperReplicationPage() {
  const t = useT();
  const r = t.repl.hr;
  const { project, isPending, bays, pair, setPair } = useReplicationProject();
  const status = useHrStatus(pair.local, pair.remote, Boolean(project) && pair.local !== pair.remote);
  if (isPending || !project) return <Skeleton className="h-12 w-72" />;
  return (
    <>
      <PageHeader title={r.title} description={r.subtitle} />
      <div className="flex flex-col gap-5">
        {status.isPending ? (
          <Skeleton className="h-64 w-full" />
        ) : status.error || !status.data ? (
          <p className="text-sm text-destructive">{status.error?.message}</p>
        ) : (
          <StatusCard data={status.data} onRefresh={() => void status.refetch()} refreshing={status.isFetching} />
        )}
        <SetupCard
          kind="hyperreplication"
          title={r.setupTitle}
          bays={bays}
          pair={pair}
          onPair={setPair}
          pairLabels={{ local: t.repl.primaryBay, remote: t.repl.secondaryBay }}
          defaults={{ remote_user: project.replication_params.remote_user }}
        />
      </div>
    </>
  );
}
