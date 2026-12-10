import { Check, HardDrive, Link2, Pencil, Play, Repeat2, ShieldCheck, Trash2, TriangleAlert, X } from "lucide-react";
import { motion } from "motion/react";
import type { LunGroupDecl, LunGroupStatus, LunsResponse } from "@/api/types";
import { StateBadge } from "@/components/StateBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";
import { formatSize } from "./lun-text";

function Flag({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className={cn("inline-flex items-center gap-0.5", ok ? "text-success" : "text-muted-foreground")} title={label}>
      {ok ? <Check className="size-3" /> : <X className="size-3" />}
    </span>
  );
}

export function LunGroupCard({
  group,
  status,
  meta,
  bayId,
  index,
  busy,
  onApply,
  onEdit,
  onRemove,
}: {
  group: LunGroupDecl;
  status: LunGroupStatus | undefined;
  meta: LunsResponse;
  bayId: string;
  index: number;
  busy: boolean;
  onApply: () => void;
  onEdit: () => void;
  onRemove: () => void;
}) {
  const t = useT();
  const l = t.luns;
  const code = (id: string) => meta.bays.find((b) => b.id === id)?.code ?? id;
  const targeted = group.bays.includes(bayId);
  const total = group.luns.reduce((s, x) => s + x.size_gib, 0);
  const lunStatus = new Map(status?.luns.map((x) => [x.name, x]));
  const RepIcon = group.hypermetro ? ShieldCheck : Repeat2;
  const repLabel = group.hypermetro ? t.replication.hypermetro : group.rep_mode ? l.repMode[group.rep_mode] : "";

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
          <HardDrive className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">{group.name}</span>
            {repLabel && (
              <Badge>
                <RepIcon />
                {repLabel}
                {group.rep_mode === "async" && group.rpo_s ? ` · ${group.rpo_s}s` : ""}
              </Badge>
            )}
            {status?.role && <Badge variant="outline">{status.role === "primaire" ? l.primary : l.secondary}</Badge>}
            {targeted && status && <StateBadge state={status.state} />}
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
            <span>{fmt(l.lunsCount, { n: group.luns.length, size: formatSize(total, { gib: l.gib, tib: l.tib }) })}</span>
            <span>·</span>
            <span className="inline-flex items-center gap-1">
              <Link2 className="size-3" />
              {group.host_group || l.noMapping}
              {targeted && status && status.map_required && <span className={status.mapped ? "text-success" : "text-warning"}>({status.mapped ? l.mapped : l.notMapped})</span>}
            </span>
            <span>·</span>
            <span>{group.bays.map(code).join(" + ")}</span>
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

      <ul className="mt-3 grid gap-1 sm:grid-cols-2">
        {group.luns.map((lun) => {
          const s = lunStatus.get(lun.name);
          return (
            <li key={lun.name} className="flex flex-wrap items-center gap-2 rounded-md bg-muted/40 px-2.5 py-1.5 text-xs">
              <span className="font-mono font-medium">{lun.name}</span>
              <span className="text-muted-foreground">{formatSize(lun.size_gib, { gib: l.gib, tib: l.tib })}</span>
              {targeted && s && (
                <span className="ml-auto flex items-center gap-2">
                  <Flag ok={s.exists && s.size_ok} label={s.exists ? `${s.real_gib} ${l.gib}` : t.ops.state.todo} />
                  <Flag ok={s.in_group} label={group.name} />
                  {(group.hypermetro || group.rep_mode) &&
                    (s.pair ? (
                      <Badge variant={s.pair.normal ? "success" : "warning"}>{fmt(l.pair, { kind: s.pair.kind, status: s.pair.status })}</Badge>
                    ) : (
                      <Badge variant="secondary">{l.noPair}</Badge>
                    ))}
                </span>
              )}
            </li>
          );
        })}
      </ul>

      {targeted && status?.consistency_group && (
        <p className={cn("mt-2 flex items-center gap-1.5 text-xs", status.consistency_group.normal ? "text-success" : "text-warning")}>
          {!status.consistency_group.normal && <TriangleAlert className="size-3.5" />}
          {fmt(l.cg, {
            name: status.consistency_group.name,
            status: status.consistency_group.exists ? `${status.consistency_group.status ?? ""} · ${status.consistency_group.pairs_in}/${group.luns.length}` : t.ops.state.todo,
          })}
        </p>
      )}
    </motion.li>
  );
}
