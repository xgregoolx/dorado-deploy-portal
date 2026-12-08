import { ArrowRight, Check, Circle, HelpCircle, RefreshCw, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import type { ReactNode } from "react";
import { Link } from "wouter";
import { useBayProgress, useHyperMetroTopology, useHyperReplicationStatus } from "@/api/queries";
import type { LinkStatus, Project, ProjectBay, StepState } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";

const STATE_STYLE: Record<StepState, { icon: typeof Check; className: string }> = {
  done: { icon: Check, className: "bg-success/15 text-success" },
  todo: { icon: Circle, className: "bg-muted text-muted-foreground" },
  diff: { icon: TriangleAlert, className: "bg-warning/18 text-warning" },
  unknown: { icon: HelpCircle, className: "bg-muted text-muted-foreground/60" },
};
const LINK_STATE: Record<LinkStatus, StepState> = { normal: "done", abnormal: "diff", unknown: "unknown" };

function StepRow({ state, label, detail }: { state: StepState; label: string; detail: string }) {
  const s = STATE_STYLE[state];
  return (
    <li className="flex items-start gap-2.5 py-1">
      <span className={cn("mt-px flex size-5 shrink-0 items-center justify-center rounded-md", s.className)}>
        <s.icon className="size-3" strokeWidth={2.5} />
      </span>
      <span className="w-28 shrink-0 text-[13px]">{label}</span>
      <span className="min-w-0 pt-0.5 text-xs text-muted-foreground [overflow-wrap:anywhere]">{detail}</span>
    </li>
  );
}

function CardShell({ title, subtitle, action, children, index }: { title: ReactNode; subtitle: ReactNode; action: ReactNode; children: ReactNode; index: number }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay: 0.05 * index, ease: [0.22, 1, 0.36, 1] }}
    >
      <Card className="h-full p-5 transition-colors hover:border-ring/30">
        <div className="mb-4 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="truncate text-[15px] font-semibold tracking-tight">{title}</div>
            <div className="mt-0.5 truncate font-mono text-xs text-muted-foreground">{subtitle}</div>
          </div>
          {action}
        </div>
        {children}
      </Card>
    </motion.div>
  );
}

function BayCard({ bay, index }: { bay: ProjectBay; index: number }) {
  const t = useT();
  const { data, isPending, isFetching, refetch, error } = useBayProgress(bay.id);
  const done = data?.steps.filter((s) => s.state === "done").length ?? 0;
  const labels: Record<string, string> = t.progress.steps;

  return (
    <CardShell
      index={index}
      title={`${fmt(t.project.bays.bay, { n: index + 1 })} · ${bay.code}`}
      subtitle={[bay.site, bay.ip].filter(Boolean).join(" · ")}
      action={
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="icon-sm" aria-label={t.common.refresh} onClick={() => void refetch()}>
            <RefreshCw className={cn(isFetching && "animate-spin")} />
          </Button>
          <Button variant="outline" size="sm" asChild>
            <Link href={`/bay/${bay.id}`}>
              {t.common.open}
              <ArrowRight />
            </Link>
          </Button>
        </div>
      }
    >
      {isPending ? (
        <div className="space-y-2">
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-1.5 w-full" />
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-4 w-full" />
          ))}
        </div>
      ) : error || !data?.reachable ? (
        <p className="flex items-start gap-1.5 text-[13px] text-destructive [overflow-wrap:anywhere]">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          {t.common.unreachable} : {error?.message ?? data?.error}
        </p>
      ) : (
        <>
          {data.system && (
            <div className="mb-3 flex flex-wrap items-center gap-1.5">
              <Badge variant="secondary">{data.system.model}</Badge>
              <Badge variant="outline">{data.system.version}</Badge>
              <Badge variant="outline" className="font-mono">
                {data.system.esn}
              </Badge>
            </div>
          )}
          <div className="mb-3 flex items-center gap-3">
            <Progress value={(100 * done) / Math.max(1, data.steps.length)} />
            <span className="text-xs tabular-nums text-muted-foreground">
              {done}/{data.steps.length}
            </span>
          </div>
          <ul>
            {data.steps.map((s) => (
              <StepRow key={s.key} state={s.state} label={labels[s.key] ?? s.label} detail={s.detail} />
            ))}
          </ul>
        </>
      )}
    </CardShell>
  );
}

function ReplicationRows({ rows }: { rows: { label: string; status: LinkStatus; text: string }[] }) {
  return (
    <ul>
      {rows.map((r) => (
        <StepRow key={r.label} state={LINK_STATE[r.status]} label={r.label} detail={r.text} />
      ))}
    </ul>
  );
}

function HyperMetroBody({ project }: { project: Project }) {
  const t = useT();
  const { data, isPending, error } = useHyperMetroTopology(project);
  if (isPending) return <Skeleton className="h-28 w-full" />;
  if (error || !data) return <p className="text-[13px] text-destructive">{t.common.unavailable} : {error?.message}</p>;
  const link = (s: LinkStatus) => t.progress.link[s];
  const [a, b] = project.bays;
  const domainStatus: LinkStatus = !data.domain ? "unknown" : data.domain.status === "Normal" ? "normal" : "abnormal";
  return (
    <ReplicationRows
      rows={[
        { label: t.progress.domain, status: domainStatus, text: data.domain ? `${data.domain.name} · ${data.domain.status}` : t.progress.notCreated },
        { label: t.progress.remoteDevice, status: data.edges.replication.status, text: link(data.edges.replication.status) },
        { label: t.progress.quorum, status: data.quorum.status, text: link(data.quorum.status) },
        { label: fmt(t.progress.quorumLink, { bay: a?.code ?? "1" }), status: data.edges.quorum_local.status, text: link(data.edges.quorum_local.status) },
        { label: fmt(t.progress.quorumLink, { bay: b?.code ?? "2" }), status: data.edges.quorum_remote.status, text: link(data.edges.quorum_remote.status) },
      ]}
    />
  );
}

function HyperReplicationBody({ project }: { project: Project }) {
  const t = useT();
  const { data, isPending, error } = useHyperReplicationStatus(project);
  if (isPending) return <Skeleton className="h-20 w-full" />;
  if (error || !data) return <p className="text-[13px] text-destructive">{t.common.unavailable} : {error?.message}</p>;
  const bad = data.pairs.filter((p) => !p.normal).length;
  return (
    <ReplicationRows
      rows={[
        { label: t.progress.remoteDevice, status: data.link, text: t.progress.link[data.link] },
        {
          label: t.progress.pairs,
          status: !data.pairs.length ? "unknown" : bad ? "abnormal" : "normal",
          text: data.pairs.length ? fmt(t.progress.pairsNormal, { ok: data.pairs.length - bad, total: data.pairs.length }) : t.common.none,
        },
        {
          label: t.progress.cgs,
          status: !data.cgs.length ? "unknown" : data.cgs.some((c) => !c.normal) ? "abnormal" : "normal",
          text: data.cgs.length ? String(data.cgs.length) : t.common.none,
        },
      ]}
    />
  );
}

export function ProgressCards({ project }: { project: Project }) {
  const t = useT();
  const bays = project.bays.slice(0, project.bay_count);
  const [a, b] = project.bays;
  return (
    <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
      {bays.map((bay, i) => (
        <BayCard key={bay.id} bay={bay} index={i} />
      ))}
      {project.replication !== "none" && (
        <CardShell
          index={bays.length}
          title={fmt(t.progress.replicationCard, { type: t.replication[project.replication] })}
          subtitle={`${a?.code ?? ""} ↔ ${b?.code ?? ""}`}
          action={
            <Button variant="outline" size="sm" asChild>
              <Link href={`/${project.replication}`}>
                {t.common.open}
                <ArrowRight />
              </Link>
            </Button>
          }
        >
          {project.replication === "hypermetro" ? <HyperMetroBody project={project} /> : <HyperReplicationBody project={project} />}
        </CardShell>
      )}
    </div>
  );
}
