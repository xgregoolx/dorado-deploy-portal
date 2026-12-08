import { RefreshCw, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useHardwareLayout, useNaming, usePools } from "@/api/queries";
import type { DiskSlot, Port, PortRole } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useI18n, useT } from "@/i18n";
import { cn, fmt, formatBytes } from "@/lib/utils";
import { DetailPanel, type Selection } from "./DetailPanel";
import { FrontView } from "./FrontView";
import { DiskLegend, PortLegend } from "./Legend";
import { diskState } from "./palette";
import { AssignDialog } from "./AssignDialog";
import { RearView } from "./RearView";
import { SelectionBar } from "./SelectionBar";

/** Le dessin garde une largeur minimale sur téléphone et défile horizontalement. */
function Drawing({ children, minWidth }: { children: React.ReactNode; minWidth: number }) {
  return (
    <div className="-mx-5 overflow-x-auto px-5 pb-1 [scrollbar-width:thin]">
      <div style={{ minWidth }}>{children}</div>
    </div>
  );
}

export function HardwareTab({ bayId }: { bayId: string }) {
  const t = useT();
  const { locale } = useI18n();
  const { data, isPending, error, refetch, isFetching } = useHardwareLayout(bayId);
  const [selected, setSelected] = useState<Selection>(null);
  const [hovered, setHovered] = useState<Selection>(null);
  // Ports choisis pour créer des LIF (ids) ; `multi` : un clic ajoute au lieu de remplacer (téléphone).
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [multi, setMulti] = useState(false);
  const [assigning, setAssigning] = useState(false);
  // Préchargés : la boîte d'attribution s'ouvre pré-remplie.
  usePools();
  useNaming(bayId);

  if (isPending) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="aspect-[1540/278] w-full" />
        <Skeleton className="aspect-[1180/216] w-full" />
      </div>
    );
  }
  if (error || !data) {
    return (
      <Card className="flex items-start gap-3 p-5 text-sm text-destructive">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" />
        <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">{error?.message}</div>
        <Button variant="outline" size="sm" onClick={() => void refetch()}>
          {t.common.retry}
        </Button>
      </Card>
    );
  }

  const disks = data.front;
  const used = disks.filter((d) => d.used).length;
  const capacity = disks.reduce((s, d) => s + (d.capacity_bytes ?? 0), 0);
  const roles = [...new Set(data.rear.map((p) => p.role).filter((r): r is PortRole => Boolean(r)))];
  // Le port sélectionné est relu dans les données fraîches (ex. après suppression d'une LIF).
  const fresh = (s: Selection): Selection => {
    if (s?.kind !== "port") return s;
    const port = data.chassis.controllers
      .flatMap((c) => [...(c.mgmt ? [c.mgmt] : []), ...c.onboard, ...c.slots.flatMap((sl) => sl.ports)])
      .find((p) => p.id === s.port.id);
    return port ? { kind: "port", port } : s;
  };
  const shown = fresh(hovered ?? selected);

  const slotLabel = (slot: number, disk: DiskSlot | undefined) =>
    `${fmt(t.hardware.slot, { n: slot })} · ${t.hardware.legend[diskState(disk)]}${disk ? ` · ${disk.model ?? ""} ${formatBytes(disk.capacity_bytes, locale)}` : ""}`;
  const portLabel = (p: Port) => `${p.location ?? p.name}${p.role ? ` · ${t.hardware.roles[p.role]}` : ""}${p.ip ? ` · ${p.ip}` : ""}`;
  const selectDisk = (slot: number) => {
    const disk = disks.find((d) => d.slot === slot);
    setSelected((s) => (s?.kind === "disk" && s.slot === slot ? null : { kind: "disk", slot, disk }));
  };
  const allPorts = data.chassis.controllers.flatMap((c) => [...(c.mgmt ? [c.mgmt] : []), ...c.onboard, ...c.slots.flatMap((s) => s.ports)]);
  const pickedPorts = allPorts.filter((p) => picked.has(p.id));
  const selectPort = (port: Port, additive: boolean) => {
    setSelected({ kind: "port", port });
    if (!port.assignable) return;
    setPicked((current) => {
      const next = new Set(additive || multi ? current : []);
      if (current.has(port.id) && (additive || multi || current.size === 1)) next.delete(port.id);
      else next.add(port.id);
      return next;
    });
  };

  return (
    <div className="flex min-w-0 flex-col gap-5">
        <Card>
          <CardHeader className="flex-row items-start justify-between gap-3">
            <div>
              <CardTitle>{t.hardware.front}</CardTitle>
              <CardDescription>
                {data.chassis.model} · {fmt(t.hardware.disks, { used, total: disks.length })} · {formatBytes(capacity, locale)}
              </CardDescription>
            </div>
            <Button variant="ghost" size="icon-sm" aria-label={t.common.refresh} onClick={() => void refetch()}>
              <RefreshCw className={cn(isFetching && "animate-spin")} />
            </Button>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <Drawing minWidth={640}>
              <FrontView
                model={data.chassis.layout || data.model}
                disks={disks}
                selectedSlot={selected?.kind === "disk" ? selected.slot : null}
                onSelect={selectDisk}
                onHover={(slot) => setHovered(slot === null ? null : { kind: "disk", slot, disk: disks.find((d) => d.slot === slot) })}
                slotLabel={slotLabel}
              />
            </Drawing>
            <DiskLegend />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.hardware.rear}</CardTitle>
            <CardDescription>
              {data.chassis.name} · <span className="font-mono">{data.chassis.esn}</span>
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <Drawing minWidth={720}>
              <RearView
                chassis={data.chassis}
                focusedId={selected?.kind === "port" ? selected.port.id : null}
                selectedIds={picked}
                onSelect={selectPort}
                onHover={(port) => setHovered(port ? { kind: "port", port } : null)}
                portLabel={portLabel}
              />
            </Drawing>
            <PortLegend roles={roles} />
            <SelectionBar ports={pickedPorts} multi={multi} onMultiChange={setMulti} onClear={() => setPicked(new Set())} onAssign={() => setAssigning(true)} />
          </CardContent>
        </Card>
      <p className="text-xs text-muted-foreground">{t.hardware.port.select}</p>
      <AssignDialog bay={bayId} ports={pickedPorts} open={assigning} onOpenChange={setAssigning} onDone={() => setPicked(new Set())} />
      <DetailPanel bay={bayId} selection={shown} onClose={() => { setSelected(null); setHovered(null); }} />
    </div>
  );
}
