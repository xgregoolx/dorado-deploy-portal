import { Pencil, Play, Server, Star, Trash2 } from "lucide-react";
import { motion } from "motion/react";
import type { HostDecl, HostStatus, HostsResponse, InitiatorState } from "@/api/types";
import { StateBadge } from "@/components/StateBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { formatInitiator } from "@/lib/initiators";
import { cn, fmt } from "@/lib/utils";

const INI_VARIANT: Record<InitiatorState, "success" | "warning" | "secondary" | "destructive"> = {
  ok: "success",
  free: "warning",
  absent: "secondary",
  other: "destructive",
};

export function HostCard({
  host,
  status,
  meta,
  bayId,
  index,
  busy,
  onApply,
  onEdit,
  onRemove,
}: {
  host: HostDecl;
  status: HostStatus | undefined;
  meta: HostsResponse;
  bayId: string;
  index: number;
  busy: boolean;
  onApply: () => void;
  onEdit: () => void;
  onRemove: () => void;
}) {
  const t = useT();
  const h = t.hosts;
  const os = meta.os_types.find(([id]) => id === host.os)?.[1] ?? host.os;
  const modes: Record<string, string> = h.accessModes;
  const code = (id: string) => meta.bays.find((b) => b.id === id)?.code ?? id;
  const targeted = host.bays.includes(bayId);
  const iniStatus = new Map(status?.initiators.map((i) => [i.id, i]));

  return (
    <motion.li
      layout
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0 }}
      transition={{ delay: index * 0.03 }}
      className={cn("rounded-xl border bg-card p-4", !targeted && "opacity-60")}
    >
      <div className="flex flex-wrap items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
          <Server className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">{host.name}</span>
            {host.group && <Badge variant="secondary">{host.group}</Badge>}
            {targeted && status && <StateBadge state={status.state} />}
          </div>
          <div className="mt-0.5 text-xs text-muted-foreground">
            {os} · {modes[host.access_mode] ?? host.access_mode}
          </div>
        </div>
        <div className="flex items-center gap-1">
          {targeted && (
            <Button size="sm" variant="outline" onClick={onApply} disabled={busy}>
              <Play />
              {t.ops.applyHere}
            </Button>
          )}
          <Button size="icon-sm" variant="ghost" aria-label={t.ops.edit} onClick={onEdit}>
            <Pencil />
          </Button>
          <Button size="icon-sm" variant="ghost" aria-label={t.ops.remove} onClick={onRemove}>
            <Trash2 />
          </Button>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-1.5">
        {host.bays.map((b) => (
          <Badge key={b} variant="outline">
            {host.preferred_bay === b && <Star className="fill-current text-warning" />}
            {code(b)}
          </Badge>
        ))}
      </div>
      {host.initiators.length > 0 && (
        <ul className="mt-3 flex flex-col gap-1.5">
          {host.initiators.map((ini) => {
            const s = iniStatus.get(ini.id);
            return (
              <li key={ini.id} className="flex flex-wrap items-center gap-2 text-xs">
                <Badge variant="outline" className="uppercase">
                  {ini.kind}
                </Badge>
                <span className="min-w-0 font-mono [overflow-wrap:anywhere]">{formatInitiator(ini.kind, ini.id)}</span>
                {targeted && s && (
                  <Badge variant={INI_VARIANT[s.state]}>{fmt(h.initiatorState[s.state], { owner: s.owner })}</Badge>
                )}
                {s?.online && <span className="size-1.5 rounded-full bg-success" title={h.online} />}
              </li>
            );
          })}
        </ul>
      )}
      {targeted && status && status.mismatch.length > 0 && (
        <p className="mt-2 text-xs text-warning">{fmt(h.mismatch, { items: status.mismatch.join(", ") })}</p>
      )}
    </motion.li>
  );
}
