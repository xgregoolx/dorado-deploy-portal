import { Database, HardDrive, Network, RefreshCw, Server, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { type ReactNode, useState } from "react";
import type { HyperMetroTopology, LinkStatus, QuorumEdge, TopoArray } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";
import { useMediaQuery } from "@/lib/media";
import { cn, fmt } from "@/lib/utils";

type NodeKey = "local" | "remote" | "quorum";
type EdgeKey = "replication" | "quorum_local" | "quorum_remote";
type Focus = NodeKey | EdgeKey | null;

const COLOR: Record<LinkStatus, string> = {
  normal: "var(--color-success)",
  abnormal: "var(--color-warning)",
  unknown: "var(--color-muted-foreground)",
};
const BADGE: Record<LinkStatus, "success" | "warning" | "secondary"> = { normal: "success", abnormal: "warning", unknown: "secondary" };

interface Layout {
  width: number;
  height: number;
  r: number;
  font: number;
  nodes: Record<NodeKey, { x: number; y: number }>;
}

// Bureau : triangle large. Téléphone : triangle resserré, libellés plus grands à l'échelle.
const WIDE: Layout = { width: 1000, height: 545, r: 58, font: 19, nodes: { local: { x: 170, y: 150 }, remote: { x: 830, y: 150 }, quorum: { x: 500, y: 420 } } };
const NARROW: Layout = { width: 600, height: 600, r: 52, font: 24, nodes: { local: { x: 130, y: 170 }, remote: { x: 470, y: 170 }, quorum: { x: 300, y: 440 } } };
const EDGES: [EdgeKey, NodeKey, NodeKey][] = [
  ["replication", "local", "remote"],
  ["quorum_local", "local", "quorum"],
  ["quorum_remote", "remote", "quorum"],
];

function clip(l: Layout, a: NodeKey, b: NodeKey) {
  const R = l.r;
  const p = l.nodes[a];
  const q = l.nodes[b];
  const d = Math.hypot(q.x - p.x, q.y - p.y);
  const ux = (q.x - p.x) / d;
  const uy = (q.y - p.y) / d;
  return { x1: p.x + ux * R, y1: p.y + uy * R, x2: q.x - ux * R, y2: q.y - uy * R };
}

function StatusBadge({ status }: { status: LinkStatus }) {
  const t = useT();
  return <Badge variant={BADGE[status]}>{t.progress.link[status]}</Badge>;
}

function Diagram({ topo, focus, onFocus }: { topo: HyperMetroTopology; focus: Focus; onFocus: (f: Focus) => void }) {
  const t = useT();
  const l = useMediaQuery("(max-width: 639px)") ? NARROW : WIDE;
  const R = l.r;
  const max = l === NARROW ? 18 : 30;
  const h = t.repl.hm;
  const nodes: { key: NodeKey; title: string; sub: string; ip: string; status: LinkStatus }[] = [
    { key: "local", title: h.nodes.local, sub: topo.local.label, ip: topo.local.esn ?? "", status: topo.local.status },
    { key: "remote", title: h.nodes.remote, sub: topo.remote.label, ip: topo.remote.esn ?? "", status: topo.remote.status },
    { key: "quorum", title: h.nodes.quorum, sub: topo.quorum.name || topo.quorum.ip, ip: topo.quorum.ip, status: topo.quorum.status },
  ];
  return (
    <svg viewBox={`0 0 ${l.width} ${l.height}`} className="mx-auto block h-auto w-full max-w-3xl select-none" role="img" aria-label={h.topology}>
      {EDGES.map(([key, a, b]) => {
        const e = topo.edges[key];
        const p = clip(l, a, b);
        const active = focus === key;
        return (
          <g key={key} className="cursor-pointer" onClick={() => onFocus(active ? null : key)}>
            <title>{`${h.edges[key]} : ${t.progress.link[e.status]}\n${e.summary}`}</title>
            <line {...p} stroke={COLOR[e.status]} strokeWidth={active ? 6 : 3.5} strokeLinecap="round" strokeDasharray={e.status === "unknown" ? "8 7" : undefined} />
            {e.status === "normal" && (
              <motion.circle
                r={5}
                fill={COLOR.normal}
                initial={{ cx: p.x1, cy: p.y1 }}
                animate={{ cx: [p.x1, p.x2], cy: [p.y1, p.y2] }}
                transition={{ duration: 2.4, repeat: Infinity, ease: "linear", repeatType: "reverse" }}
              />
            )}
            <line {...p} stroke="transparent" strokeWidth={26} />
          </g>
        );
      })}
      {nodes.map((n) => {
        const { x, y } = l.nodes[n.key];
        const active = focus === n.key;
        const above = n.key !== "quorum";
        const ty = above ? y - R - l.font * 3.2 : y + R + l.font * 1.8;
        const Icon = n.key === "quorum" ? Server : HardDrive;
        return (
          <g key={n.key} className="cursor-pointer" onClick={() => onFocus(active ? null : n.key)}>
            <title>{`${n.title} : ${t.progress.link[n.status]}`}</title>
            <circle cx={x} cy={y} r={R} fill="var(--color-card)" stroke={active ? "var(--color-primary)" : COLOR[n.status]} strokeWidth={active ? 5 : 3} />
            <foreignObject x={x - 24} y={y - 24} width={48} height={48}>
              <Icon className="size-12" style={{ color: COLOR[n.status] }} strokeWidth={1.6} />
            </foreignObject>
            <text x={x} y={ty} textAnchor="middle" fontSize={l.font} fill="var(--color-muted-foreground)">
              {n.title}
            </text>
            <text x={x} y={ty + l.font * 1.3} textAnchor="middle" fontSize={l.font + 1} fontWeight={600} fill="var(--color-foreground)">
              {n.sub.length > max ? `${n.sub.slice(0, max - 1)}…` : n.sub}
            </text>
            <text x={x} y={ty + l.font * 2.4} textAnchor="middle" fontSize={l.font * 0.75} fill="var(--color-muted-foreground)" fontFamily="var(--font-mono)">
              {n.ip}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="min-w-0 [overflow-wrap:anywhere]">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function DetailCard({ id, focus, title, icon: Icon, status, children, className }: {
  id: Focus;
  focus: Focus;
  title: string;
  icon: typeof Server;
  status: LinkStatus;
  children: ReactNode;
  className?: string;
}) {
  return (
    <Card className={cn("transition-shadow", focus === id && "ring-2 ring-primary", className)}>
      <CardHeader className="flex-row items-center justify-between gap-2 pb-2">
        <CardTitle className="flex items-center gap-2 text-sm">
          <Icon className="size-4 text-muted-foreground" />
          {title}
        </CardTitle>
        <StatusBadge status={status} />
      </CardHeader>
      <CardContent className="flex flex-col gap-3">{children}</CardContent>
    </Card>
  );
}

function QuorumLinks({ edge, focus, id }: { edge: QuorumEdge; focus: Focus; id: EdgeKey }) {
  const t = useT();
  const h = t.repl.hm;
  return (
    <div className={cn("rounded-lg border p-2.5", focus === id && "ring-2 ring-primary")}>
      <div className="mb-1.5 flex items-center justify-between gap-2 text-xs font-medium">
        {h.quorumLinks}
        <StatusBadge status={edge.status} />
      </div>
      {edge.links ? (
        <ul className="space-y-1 text-xs">
          {edge.links.map((l) => (
            <li key={l.port} className="flex items-center justify-between gap-2">
              <span>
                {l.controller} · <span className="font-mono">{l.port}</span>
              </span>
              <span className={l.up ? "text-success" : "text-warning"}>{l.status}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-muted-foreground">{edge.summary}</p>
      )}
      <div className="mt-2 text-[11px] text-muted-foreground">
        {h.sessions} : {edge.sessions?.length ? edge.sessions.map((s) => `${s.remote_ip} ${s.state}`).join(", ") : h.noSession}
      </div>
    </div>
  );
}

function ArrayCard({ node, edge, keyName, edgeKey, focus }: { node: TopoArray; edge: QuorumEdge; keyName: NodeKey; edgeKey: EdgeKey; focus: Focus }) {
  const t = useT();
  const h = t.repl.hm;
  return (
    <DetailCard id={keyName} focus={focus} title={h.nodes[keyName as "local" | "remote"]} icon={HardDrive} status={node.status}>
      {node.error && <p className="text-xs text-destructive">{node.error}</p>}
      <Rows
        rows={[
          [t.nav.bays, node.label],
          [h.array.esn, <span className="font-mono">{node.esn ?? "?"}</span>],
          [h.array.model, node.model ?? "?"],
          [h.array.version, node.version ?? "?"],
          [h.array.mgmt, <span className="font-mono">{node.mgmt_ips.join(", ")}</span>],
        ]}
      />
      {node.pairs && <p className="text-xs text-muted-foreground">{fmt(h.array.pairs, { total: node.pairs.total, normal: node.pairs.normal, cgs: node.consistency_groups })}</p>}
      <QuorumLinks edge={edge} focus={focus} id={edgeKey} />
    </DetailCard>
  );
}

function QuorumCard({ q, focus }: { q: HyperMetroTopology["quorum"]; focus: Focus }) {
  const t = useT();
  const h = t.repl.hm;
  const established = q.sessions.filter((s) => s.state === "Established").length;
  return (
    <DetailCard id="quorum" focus={focus} title={`${h.nodes.quorum} ${q.name}`} icon={Server} status={q.status}>
      {q.error && <p className="text-xs text-destructive">{q.error}</p>}
      <Rows
        rows={[
          [h.container, `${q.container} : ${q.state ?? "?"}${q.health ? ` (${q.health})` : ""}`],
          [h.started, q.started_at ?? "?"],
          [h.listen, <span className="font-mono">{q.listen.map((l) => `${l.ip}:${l.port}`).join(", ") || "?"}</span>],
          ...(q.ca ? ([[h.ca, <span>{q.ca.cn} · {q.ca.status}<br /><span className="font-mono text-[10px] text-muted-foreground">{q.ca.fingerprint}</span></span>]] as [string, ReactNode][]) : []),
          ...(q.cert ? ([[h.cert, fmt(h.certExpires, { name: q.cert.name, state: q.cert.state, date: q.cert.expires })]] as [string, ReactNode][]) : []),
          [h.whitelist, <span className="font-mono">{q.whitelist_enabled ? q.whitelist.join(", ") || "–" : h.whitelistOff}</span>],
          [h.sessions, fmt(h.sessionsCount, { ok: established, total: q.sessions.length })],
        ]}
      />
    </DetailCard>
  );
}

export function TopologyView({ topo, onRefresh, refreshing, updatedAt }: { topo: HyperMetroTopology; onRefresh: () => void; refreshing: boolean; updatedAt: number }) {
  const t = useT();
  const h = t.repl.hm;
  const [focus, setFocus] = useState<Focus>(null);
  const d = topo.domain;
  const rep = topo.edges.replication;
  return (
    <div className="flex flex-col gap-5">
      <Card>
        <CardHeader className="flex-row items-start justify-between gap-3">
          <div className="min-w-0">
            <CardTitle className="flex items-center gap-2">
              <Network className="size-4 text-muted-foreground" />
              {h.domain}
              {d && <StatusBadge status={d.status_code === "1" ? "normal" : "abnormal"} />}
            </CardTitle>
          </div>
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span className="hidden sm:inline">{fmt(t.repl.updated, { time: new Date(updatedAt).toLocaleTimeString() })}</span>
            <Button size="icon-sm" variant="ghost" aria-label={t.repl.refresh} onClick={onRefresh}>
              <RefreshCw className={cn(refreshing && "animate-spin")} />
            </Button>
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {d ? (
            <div className="grid gap-x-8 gap-y-1 sm:grid-cols-2">
              <Rows rows={[[h.domainFields.status, d.status], [h.domainFields.name, d.name], [h.domainFields.id, <span className="font-mono">{d.id}</span>]]} />
              <Rows
                rows={[
                  [h.domainFields.mode, d.quorum_mode],
                  [h.domainFields.quorum, d.quorum_name || "–"],
                  [h.domainFields.onRemote, d.on_remote ? h.yes : <span className="text-warning">{h.no}</span>],
                ]}
              />
            </div>
          ) : (
            <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
              <TriangleAlert className="size-4 text-warning" />
              {h.noDomain}
            </p>
          )}
          <Diagram topo={topo} focus={focus} onFocus={setFocus} />
        </CardContent>
      </Card>
      <div className="grid gap-5 lg:grid-cols-3">
        <ArrayCard node={topo.local} edge={topo.edges.quorum_local} keyName="local" edgeKey="quorum_local" focus={focus} />
        <QuorumCard q={topo.quorum} focus={focus} />
        <ArrayCard node={topo.remote} edge={topo.edges.quorum_remote} keyName="remote" edgeKey="quorum_remote" focus={focus} />
        <DetailCard id="replication" focus={focus} title={h.edges.replication} icon={Database} status={rep.status} className="lg:col-span-3">
          {rep.remote_devices?.length ? (
            <ul className="divide-y rounded-lg border text-xs">
              {rep.remote_devices.map((r) => (
                <li key={`${r.side}-${r.esn}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2">
                  <span className="font-medium">{h.rdSide[r.side]}</span>
                  <span>
                    {r.name} <span className="font-mono text-muted-foreground">{r.esn}</span>
                  </span>
                  <StatusBadge status={r.status === "Lien up" && r.health_ok ? "normal" : "abnormal"} />
                  <span className="text-muted-foreground">{fmt(h.rdLinks, { links: r.links, ip: r.ip_links, fc: r.fc_links })}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted-foreground">{rep.summary}</p>
          )}
        </DetailCard>
      </div>
    </div>
  );
}
