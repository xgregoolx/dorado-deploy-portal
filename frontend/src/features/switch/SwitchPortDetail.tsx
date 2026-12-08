import { Cable, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { ReactNode } from "react";
import type { SwitchPort } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ROLE_COLOR, ROLE_SHORT } from "@/features/hardware/palette";
import type { SwitchPortLink } from "./portLinks";

const KIND_LABEL: Record<string, string> = { sfp28: "SFP28", qsfp28: "QSFP28", mgmt: "Management" };

/** Débit lisible à partir du bandwidth NETCONF (bit/s), ex. « 40 Gb/s ». */
function speed(bw: string | null): string | null {
  const n = Number(bw);
  if (!bw || !Number.isFinite(n) || n <= 0) return null;
  if (n >= 1e9) return `${Math.round(n / 1e9)} Gb/s`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} Mb/s`;
  return `${n} b/s`;
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5">
      <dt className="shrink-0 text-xs text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-right text-[13px] [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

/** Panneau flottant (bas droite ordinateur, feuille en bas sur téléphone) qui
 * détaille la configuration d'un port au survol, dans l'esprit de la Dorado. */
export function SwitchPortDetail({
  port, peerLink, link, onClose,
}: {
  port: SwitchPort | null;
  peerLink: boolean;
  link?: SwitchPortLink | undefined;
  onClose: () => void;
}) {
  const role = link?.role ?? null;
  const remote = link?.remote;
  return (
    <AnimatePresence>
      {port && (
        <motion.aside
          initial={{ opacity: 0, y: 24 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 24 }}
          transition={{ type: "spring", stiffness: 420, damping: 34 }}
          className="fixed inset-x-3 bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-40 rounded-xl border bg-card/95 p-4 shadow-2xl backdrop-blur-xl sm:inset-x-auto sm:right-6 sm:bottom-6 sm:w-80"
        >
          <Button variant="ghost" size="icon-sm" className="absolute right-2 top-2" aria-label="Fermer" onClick={onClose}>
            <X />
          </Button>
          <div className="mb-2 flex flex-wrap items-center gap-2 pr-6">
            <Cable className="size-4 text-muted-foreground" />
            <span className="font-mono font-semibold">{port.name}</span>
            {peerLink && <Badge className="bg-amber-500 text-black">peer-link</Badge>}
            {role && <Badge className="text-white" style={{ background: ROLE_COLOR[role] }}>{ROLE_SHORT[role]}</Badge>}
            <Badge variant={port.oper_status === "up" ? "success" : "secondary"}>{port.oper_status === "up" ? "up" : "down"}</Badge>
          </div>
          <dl className="divide-y">
            <Row label="Type">{KIND_LABEL[port.kind] ?? port.kind} · {port.type}</Row>
            {speed(port.bandwidth) && <Row label="Débit">{speed(port.bandwidth)}</Row>}
            <Row label="Admin"><span className="font-mono">{port.admin_status ?? "–"}</span></Row>
            <Row label="Lien physique"><span className="font-mono">{port.physical_status ?? "–"}</span></Row>
            {port.mtu && <Row label="MTU"><span className="font-mono">{port.mtu}</span></Row>}
            <Row label={peerLink ? "Rôle" : "VLAN d'accès"}>
              {peerLink ? (
                <span className="text-amber-600">membre peer-link M-LAG</span>
              ) : port.vlans.length ? (
                <span className="font-mono">{port.vlans.map((v) => v.vlan).join(", ")}</span>
              ) : (
                "–"
              )}
            </Row>
            {!peerLink && port.vlans.length > 0 && (
              <Row label="Tag">
                <span className="font-mono text-xs">{port.vlans.map((v) => `${v.vlan}:${v.tag_mode ?? "?"}`).join(" · ")}</span>
              </Row>
            )}
            {remote && (remote.port || remote.system) && (
              <>
                <Row label="Port distant">
                  <span className="font-mono">{remote.port ?? "–"}</span>
                </Row>
                <Row label="Équipement distant">
                  <span>
                    {remote.system ?? "–"}
                    {remote.bayCode ? ` · ${remote.bayCode}` : ""}
                    {remote.ip ? <span className="font-mono text-xs text-muted-foreground"> ({remote.ip})</span> : null}
                  </span>
                </Row>
              </>
            )}
          </dl>
        </motion.aside>
      )}
    </AnimatePresence>
  );
}
