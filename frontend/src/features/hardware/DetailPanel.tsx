import { Cable, HardDrive, Loader2, Lock, Trash2, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState, type ReactNode } from "react";
import { useDeleteLif } from "@/api/queries";
import type { DiskSlot, Port, PortLif } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useI18n, useT } from "@/i18n";
import { fmt, formatBytes } from "@/lib/utils";
import { diskState, ROLE_COLOR } from "./palette";

export type Selection = { kind: "disk"; slot: number; disk: DiskSlot | undefined } | { kind: "port"; port: Port } | null;

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5">
      <dt className="shrink-0 text-xs text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-right text-[13px] [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

function DiskDetail({ slot, disk }: { slot: number; disk: DiskSlot | undefined }) {
  const t = useT();
  const { locale } = useI18n();
  const state = diskState(disk);
  const d = t.hardware.disk;
  return (
    <>
      <div className="mb-2 flex items-center gap-2">
        <HardDrive className="size-4 text-muted-foreground" />
        <span className="font-semibold">{fmt(t.hardware.slot, { n: slot })}</span>
        <Badge variant={state === "failed" ? "destructive" : state === "inPool" ? "success" : "secondary"}>{t.hardware.legend[state]}</Badge>
      </div>
      {disk ? (
        <dl className="divide-y">
          <Row label={d.model}><span className="font-mono">{disk.model ?? "–"}</span></Row>
          <Row label={d.capacity}>{formatBytes(disk.capacity_bytes, locale)}</Row>
          <Row label={d.pool}>{disk.used ? disk.pool_name : d.free}</Row>
          <Row label={d.serial}><span className="font-mono text-xs">{disk.serial ?? "–"}</span></Row>
          <Row label={d.health}>{disk.health_ok ? d.healthy : <span className="text-destructive">{d.faulty}</span>}</Row>
        </dl>
      ) : (
        <p className="text-[13px] text-muted-foreground">{t.hardware.emptySlot}</p>
      )}
    </>
  );
}

/** Une LIF du port, avec suppression en deux temps (clic puis confirmation). */
function LifRow({ bay, lif }: { bay: string; lif: PortLif }) {
  const t = useT();
  const pt = t.hardware.port;
  const del = useDeleteLif(bay);
  const [confirming, setConfirming] = useState(false);
  return (
    <li className="py-1.5">
      <div className="flex items-center gap-2">
        <span className="size-2 shrink-0 rounded-full" style={{ background: ROLE_COLOR[lif.role] }} />
        <div className="min-w-0 flex-1">
          <div className="truncate font-mono text-xs" title={lif.name}>{lif.name}</div>
          <div className="text-xs text-muted-foreground">
            {t.hardware.roles[lif.role]}{lif.ip && <> · <span className="font-mono">{lif.ip}</span></>}
          </div>
        </div>
        {lif.deletable ? (
          !confirming && (
            <Button
              variant="ghost"
              size="icon-sm"
              className="text-muted-foreground hover:text-destructive"
              aria-label={fmt(pt.deleteLif, { name: lif.name })}
              title={fmt(pt.deleteLif, { name: lif.name })}
              disabled={del.isPending}
              onClick={() => { del.reset(); setConfirming(true); }}
            >
              <Trash2 />
            </Button>
          )
        ) : (
          <span title={pt.systemLif} aria-label={pt.systemLif} className="shrink-0 text-muted-foreground">
            <Lock className="size-3.5" />
          </span>
        )}
      </div>
      {confirming && (
        <div className="mt-2 rounded-md border border-destructive/40 bg-destructive/5 p-2 text-xs">
          <p className="mb-2">{fmt(pt.confirmDelete, { name: lif.name, ip: lif.ip ?? "–" })}</p>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" disabled={del.isPending} onClick={() => setConfirming(false)}>
              {t.common.cancel}
            </Button>
            <Button
              variant="destructive"
              size="sm"
              disabled={del.isPending}
              onClick={() => del.mutate(lif.name, { onSuccess: () => setConfirming(false) })}
            >
              {del.isPending ? <><Loader2 className="animate-spin" />{pt.deleting}</> : t.common.confirm}
            </Button>
          </div>
        </div>
      )}
      {del.error && <p className="mt-1 text-xs text-destructive [overflow-wrap:anywhere]">{del.error.message}</p>}
    </li>
  );
}

function PortDetail({ bay, port }: { bay: string; port: Port }) {
  const t = useT();
  const pt = t.hardware.port;
  return (
    <>
      <div className="mb-2 flex items-center gap-2">
        <Cable className="size-4 text-muted-foreground" />
        <span className="font-semibold">{fmt(pt.title, { name: port.name })}</span>
        {port.role && (
          <Badge className="text-white" style={{ background: ROLE_COLOR[port.role] }}>
            {t.hardware.roles[port.role]}
          </Badge>
        )}
      </div>
      <dl className="divide-y">
        <Row label={pt.location}><span className="font-mono">{port.location ?? "–"}</span></Row>
        <Row label={pt.role}>{port.role ? t.hardware.roles[port.role] : pt.free}</Row>
        {port.ip && <Row label={pt.ip}><span className="font-mono">{port.ip}</span></Row>}
        {port.lif_name && !port.lifs && <Row label={pt.lif}><span className="font-mono text-xs">{port.lif_name}</span></Row>}
        {port.speed_label && <Row label={pt.speed}>{port.speed_label}</Row>}
        {port.mac && <Row label={pt.mac}><span className="font-mono text-xs">{port.mac}</span></Row>}
        <Row label={pt.link}>
          <span className={port.link_up ? "text-success" : "text-muted-foreground"}>{port.link_up ? pt.up : pt.down}</span>
        </Row>
      </dl>
      {port.lifs && port.lifs.length > 0 && (
        <div className="mt-3 border-t pt-2">
          <div className="text-xs text-muted-foreground">{pt.lifs}</div>
          <ul className="divide-y">
            {port.lifs.map((lif) => <LifRow key={lif.name} bay={bay} lif={lif} />)}
          </ul>
        </div>
      )}
    </>
  );
}

/** Panneau flottant (bas droite sur ordinateur, feuille en bas d'écran sur téléphone). */
export function DetailPanel({ bay, selection, onClose }: { bay: string; selection: Selection; onClose: () => void }) {
  const t = useT();
  const key = !selection ? "none" : selection.kind === "disk" ? `d${selection.slot}` : `p${selection.port.id}`;
  return (
    <AnimatePresence>
      {selection && (
        <motion.aside
          initial={{ opacity: 0, y: 24 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 24 }}
          transition={{ type: "spring", stiffness: 420, damping: 34 }}
          className="fixed inset-x-3 bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-40 rounded-xl border bg-card/95 p-4 shadow-2xl backdrop-blur-xl sm:inset-x-auto sm:right-6 sm:bottom-6 sm:w-80"
        >
          <Button variant="ghost" size="icon-sm" className="absolute right-2 top-2" aria-label={t.app.close} onClick={onClose}>
            <X />
          </Button>
          <AnimatePresence mode="wait" initial={false}>
            <motion.div key={key} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.12 }} className="pr-6">
              {selection.kind === "disk" ? <DiskDetail slot={selection.slot} disk={selection.disk} /> : <PortDetail bay={bay} port={selection.port} />}
            </motion.div>
          </AnimatePresence>
        </motion.aside>
      )}
    </AnimatePresence>
  );
}
