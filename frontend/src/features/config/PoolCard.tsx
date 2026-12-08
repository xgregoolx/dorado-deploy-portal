import { Database, Loader2 } from "lucide-react";
import { useState } from "react";
import { useCreatePool, useProject } from "@/api/queries";
import type { ConfigStatus } from "@/api/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/select";
import { useI18n } from "@/i18n";
import { fmt, formatBytes } from "@/lib/utils";

export function PoolCard({ bay, pool }: { bay: string; pool: ConfigStatus["pool"] }) {
  const { t, locale } = useI18n();
  const p = t.config.pool;
  const raidLabels: Record<string, string> = p.raidLabels;
  const mutation = useCreatePool(bay);
  // Pré-rempli avec le pool prévu dans le projet (variables communes).
  const { data: project } = useProject();
  const [name, setName] = useState(project?.common.pool_name ?? "StoragePool001");
  const [raid, setRaid] = useState(project?.common.pool_raid ?? "5");
  const [confirming, setConfirming] = useState(false);
  const [status, setStatus] = useState<Status>(null);
  const tb = (v: number) => formatBytes(v * 1e12, locale);

  const create = () => {
    setConfirming(false);
    setStatus({ kind: "info", text: p.creating });
    mutation.mutate(
      { name: name.trim(), raid_level: raid },
      {
        onSuccess: () => setStatus({ kind: "success", text: fmt(p.done, { name }) }),
        onError: (e) => setStatus({ kind: "error", text: e.message }),
      },
    );
  };

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2">
          <Database className="size-4 text-muted-foreground" />
          {p.title}
        </CardTitle>
        <Badge variant="outline">{fmt(p.disks, { free: pool.disks.free, total: pool.disks.total })}</Badge>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap gap-1.5">
          {pool.disks.by_type.map((d) => (
            <Badge key={d.label} variant="secondary">
              {d.total} × {d.label}
            </Badge>
          ))}
        </div>
        {pool.pools.length ? (
          <ul className="flex flex-col gap-3">
            {pool.pools.map((pl) => (
              <li key={pl.id} className="rounded-lg border p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{pl.name}</span>
                  <Badge variant={pl.health_ok ? "success" : "destructive"}>{pl.raid}</Badge>
                </div>
                <Progress value={Number(pl.used_pct) || 0} className="mt-3" />
                <div className="mt-1.5 text-xs text-muted-foreground">{fmt(p.capacity, { free: tb(pl.free_tb), total: tb(pl.total_tb) })}</div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[13px] text-muted-foreground">{p.none}</p>
        )}
        {pool.disks.free > 0 ? (
          <div className="grid gap-3 sm:grid-cols-[1fr_12rem_auto] sm:items-end">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="pool-name">{p.name}</Label>
              <Input id="pool-name" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="pool-raid">{p.raid}</Label>
              <Select id="pool-raid" value={raid} onChange={(e) => setRaid(e.target.value)}>
                {pool.raid_choices.map((c) => (
                  <option key={c.value} value={c.value}>
                    {raidLabels[c.value] ?? c.label}
                  </option>
                ))}
              </Select>
            </div>
            <Button onClick={() => setConfirming(true)} disabled={!name.trim() || mutation.isPending}>
              {mutation.isPending && <Loader2 className="animate-spin" />}
              {p.create}
            </Button>
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">{p.noFreeDisk}</p>
        )}
        <StatusMessage status={status} />
      </CardContent>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={p.confirmTitle}
        description={fmt(p.confirm, { name, raid: raidLabels[raid] ?? raid, n: pool.disks.free })}
        confirmLabel={p.create}
        onConfirm={create}
      />
    </Card>
  );
}
