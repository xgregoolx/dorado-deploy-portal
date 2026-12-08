import { Loader2 } from "lucide-react";
import { useState } from "react";
import type { NetworkVendor } from "@/api/types";
import { Label } from "@/components/ui/label";
import { Segmented } from "@/components/ui/segmented";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { DEFAULT_TOPOLOGY, TOPOLOGY_ICON, TOPOLOGY_IDS, type TopologyId } from "./topologies";

/** Réseau de stockage : switchs Huawei (pilotés par le portail) ou autre constructeur. */
export function NetworkChoice({ value, onChange }: { value: NetworkVendor; onChange: (v: NetworkVendor) => void }) {
  const t = useT();
  const n = t.project.network;
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{n.label}</Label>
      <Segmented<NetworkVendor>
        ariaLabel={n.label}
        value={value}
        onChange={onChange}
        options={[
          { value: "huawei", label: n.huawei },
          { value: "other", label: n.other },
        ]}
      />
      <p className="text-xs text-muted-foreground">{n.hint[value]}</p>
    </div>
  );
}

/** Assistant « nouveau projet » : on choisit la nature du projet (preset de
 * topologie), qui pré-remplit nombre de baies, familles (DRD/OP), réplication. */
export function NewProjectDialog({
  open,
  onOpenChange,
  onConfirm,
  pending,
  status,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: (topology: TopologyId, network: NetworkVendor) => void;
  pending: boolean;
  status: Status;
}) {
  const t = useT();
  const [topology, setTopology] = useState<TopologyId>(DEFAULT_TOPOLOGY);
  const [network, setNetwork] = useState<NetworkVendor>("huawei");

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t.app.close} className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t.project.actions.newConfirmTitle}</DialogTitle>
          <DialogDescription>{t.project.wizard.subtitle}</DialogDescription>
        </DialogHeader>

        <div
          role="radiogroup"
          aria-label={t.project.wizard.subtitle}
          className="grid max-h-[50vh] gap-2 overflow-y-auto py-1 sm:grid-cols-2"
        >
          {TOPOLOGY_IDS.map((id) => {
            const Icon = TOPOLOGY_ICON[id];
            const meta = t.project.topologies[id];
            const selected = topology === id;
            return (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => setTopology(id)}
                className={cn(
                  "flex items-start gap-3 rounded-lg border p-3 text-left transition-colors",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
                  selected ? "border-primary bg-primary/5" : "border-border hover:bg-muted/50",
                )}
              >
                <Icon className={cn("mt-0.5 size-5 shrink-0", selected ? "text-primary" : "text-muted-foreground")} />
                <span className="flex flex-col gap-0.5">
                  <span className="text-sm font-medium">{meta.title}</span>
                  <span className="text-xs text-muted-foreground">{meta.desc}</span>
                </span>
              </button>
            );
          })}
        </div>

        <NetworkChoice value={network} onChange={setNetwork} />

        <StatusMessage status={status} />
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            {t.common.cancel}
          </Button>
          <Button variant="destructive" onClick={() => onConfirm(topology, network)} disabled={pending}>
            {pending && <Loader2 className="animate-spin" />}
            {t.project.actions.new}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
