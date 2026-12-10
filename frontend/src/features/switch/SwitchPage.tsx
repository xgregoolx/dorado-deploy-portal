import { useState } from "react";
import { Trash2, X } from "lucide-react";
import {
  type MlagRole, useAssignSwitchVlan, useBayLayouts, useDeleteSwitchVlan, useMlagRoles,
  useProject, useSwitches, useSwitchInventory, useSwitchLldp, useSwitchMacTable, useSwitchMlag, useVlans,
} from "@/api/queries";
import type { PortRole, SwitchPort } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { ROLE_COLOR, ROLE_SHORT } from "@/features/hardware/palette";
import { MlagPanel } from "./MlagPanel";
import { type BayRef, buildPortLinks } from "./portLinks";
import { SwitchFrontView } from "./SwitchFrontView";
import { SwitchPortDetail } from "./SwitchPortDetail";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";

/** Panneau d'un switch : en-tête système, façade fidèle (VID par port, peer-link,
 * détail au survol), sélection de ports et assignation à un VLAN du catalogue. */
const MLAG_ROLE_LABEL: Record<"master" | "backup", string> = { master: "M-LAG Master", backup: "M-LAG Backup" };

function SwitchPanel({ switchId, title, mlagRole }: { switchId: string; title?: string; mlagRole?: MlagRole }) {
  const { data, isLoading, error } = useSwitchInventory(switchId);
  const { data: mlag } = useSwitchMlag(switchId);
  const { data: lldp } = useSwitchLldp(switchId);
  const { data: macTable } = useSwitchMacTable(switchId);
  const { data: project } = useProject();
  const bays: BayRef[] = (project?.bays ?? [])
    .slice(0, project?.bay_count)
    .map((b) => ({ id: b.id, code: b.code || b.id, ip: b.ip ?? "" }));
  const layouts = useBayLayouts(bays.map((b) => b.id));
  const { data: catalog } = useVlans();
  const assign = useAssignSwitchVlan(switchId);
  const removeVlan = useDeleteSwitchVlan(switchId);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [vlan, setVlan] = useState("");
  const [hovered, setHovered] = useState<SwitchPort | null>(null);

  if (isLoading) return <Skeleton className="h-64 w-full" />;
  if (error || !data) {
    return (
      <div className="rounded-lg border border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
        {title ? <span className="font-medium">{title} : </span> : null}
        Inventaire switch indisponible : {error instanceof Error ? error.message : "erreur"}
      </div>
    );
  }

  const s = data.system;
  const facts: [string, string | undefined][] = [
    ["Modèle", s.board_type ?? s.model],
    ["OS", s.os_version],
    ["ESN", s.esn],
    ["Ventilateurs", s.fans != null ? String(s.fans) : undefined],
    ["Alimentations", s.power_supplies != null ? String(s.power_supplies) : undefined],
  ];

  const peerLinkPorts = new Set(mlag?.peer_link_ports ?? []);
  const portLinks = buildPortLinks(lldp, macTable, bays, layouts);
  // Rôles affichés en légende = uniquement ceux portés par un vrai port de façade
  // (une MAC Dorado apprise via le peer-link, côté baie non câblée, est ignorée).
  const rolesPresent = [
    ...new Set(
      data.ports
        .map((p) => portLinks[p.name]?.role)
        .filter((r): r is PortRole => Boolean(r)),
    ),
  ];
  const vlans = catalog ?? [];

  const toggle = (name: string) =>
    setSel((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });

  const vlanNum = Number(vlan);
  const canAssign = sel.size > 0 && Number.isInteger(vlanNum) && vlanNum >= 1 && vlanNum <= 4094;

  const doAssign = () => {
    if (!canAssign) return;
    const name = vlans.find((v) => v.vid === vlanNum)?.name?.trim();
    assign.mutate(
      { ports: [...sel], vlan: vlanNum, ...(name ? { description: name } : {}) },
      { onSuccess: () => setSel(new Set()) },
    );
  };

  return (
    <div className="flex flex-col gap-5">
      <div>
        {title && <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{title}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold tracking-tight">{s.model ?? "Switch"}</h2>
          {mlagRole && (
            <Badge variant={mlagRole === "master" ? "success" : "secondary"}>{MLAG_ROLE_LABEL[mlagRole]}</Badge>
          )}
        </div>
        <p className="text-sm text-muted-foreground">{s.vendor} · {s.running_state}</p>
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 rounded-lg border bg-muted/30 p-4 text-sm sm:grid-cols-3 md:grid-cols-6">
        {facts.map(([k, v]) => (
          <div key={k} className="flex flex-col">
            <dt className="text-xs text-muted-foreground">{k}</dt>
            <dd className="font-mono text-[13px] [overflow-wrap:anywhere]">{v ?? "–"}</dd>
          </div>
        ))}
      </dl>

      <div className="overflow-x-auto rounded-lg border bg-muted/20 p-4">
        <SwitchFrontView
          inventory={data}
          selectedPorts={sel}
          onTogglePort={toggle}
          peerLinkPorts={peerLinkPorts}
          onHoverPort={setHovered}
          portLinks={portLinks}
        />
        <p className="mt-2 text-xs text-muted-foreground">
          Survole un port pour son détail, clique pour le sélectionner puis assigne-le à un VLAN. LED verte = lien up ; chiffre cyan = VID d'accès ; « PL » = peer-link M-LAG ; liseré coloré = rôle du port Dorado distant (corrélé par table MAC / LLDP).
        </p>
        {rolesPresent.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            {rolesPresent.map((r) => (
              <span key={r} className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-sm" style={{ background: ROLE_COLOR[r] }} />
                {ROLE_SHORT[r]}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Barre d'assignation VLAN : VLAN choisi dans le catalogue déclaré */}
      {sel.size > 0 && (
        <div className="flex flex-wrap items-end gap-3 rounded-lg border bg-accent/40 p-3">
          <span className="text-sm font-medium">{sel.size} port{sel.size > 1 ? "s" : ""} sélectionné{sel.size > 1 ? "s" : ""}</span>
          <div className="flex flex-col gap-1">
            <label className="text-xs text-muted-foreground">VLAN</label>
            {vlans.length > 0 ? (
              <Select className="w-64" value={vlan} onChange={(e) => setVlan(e.target.value)}>
                <option value="">— choisir un VLAN —</option>
                {vlans.map((v) => (
                  <option key={v.vid} value={String(v.vid)}>
                    VLAN {v.vid}{v.name ? ` · ${v.name}` : ""}
                  </option>
                ))}
              </Select>
            ) : (
              <span className="text-sm text-muted-foreground">Aucun VLAN déclaré — déclare-les sur la page d'accueil.</span>
            )}
          </div>
          <Button disabled={!canAssign || assign.isPending} onClick={doAssign}>
            {assign.isPending ? "Assignation…" : `Assigner au VLAN ${canAssign ? vlanNum : ""}`}
          </Button>
          <Button variant="ghost" onClick={() => setSel(new Set())}>
            <X className="size-4" /> Vider
          </Button>
          {assign.error && (
            <span className="text-sm text-destructive">{assign.error instanceof Error ? assign.error.message : "échec"}</span>
          )}
        </div>
      )}

      <div>
        <h3 className="mb-2 text-sm font-semibold">VLANs sur le switch ({data.vlans.length})</h3>
        <ul className="divide-y rounded-lg border">
          {data.vlans.map((v) => (
            <li key={v.id} className="flex items-center justify-between px-3 py-2 text-sm">
              <span className="font-mono">VLAN {v.id}{v.description ? ` · ${v.description}` : ""}</span>
              <div className="flex items-center gap-3">
                <span className="text-xs text-muted-foreground">{v.member_ports.length} ports</span>
                {v.id !== "1" && (
                  <Button
                    variant="ghost" size="sm"
                    disabled={removeVlan.isPending}
                    onClick={() => removeVlan.mutate(Number(v.id))}
                    aria-label={`Supprimer VLAN ${v.id}`}
                  >
                    <Trash2 className="size-4 text-destructive" />
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
        {removeVlan.error && (
          <p className="mt-1 text-sm text-destructive">{removeVlan.error instanceof Error ? removeVlan.error.message : "échec suppression"}</p>
        )}
      </div>

      <MlagPanel switchId={switchId} selected={sel} mlagRole={mlagRole ?? null} />

      <SwitchPortDetail
        port={hovered}
        peerLink={hovered ? peerLinkPorts.has(hovered.name) : false}
        link={hovered ? portLinks[hovered.name] : undefined}
        onClose={() => setHovered(null)}
      />
    </div>
  );
}

/** Paire M-LAG d'un switch : 0 pour SW1/SW2 (salle 1), 1 pour SW3/SW4 (salle 2). */
const pairOf = (id: string) => (id === "sw3" || id === "sw4" ? 1 : 0);

/** Onglet Switchs : un panneau par switch du registre (SW1, SW2…), groupés par
 * salle quand le projet a deux paires. Avec un `switchId` (route /switch/:id) on
 * n'affiche que celui-là. */
export function SwitchPage({ switchId }: { switchId?: string }) {
  const t = useT();
  const { data: switches, isLoading, error } = useSwitches();
  // Rôle M-LAG comparé dans chaque paire (même quand un seul panneau est affiché).
  const ids = switches?.map((sw) => sw.id) ?? [];
  const roles0 = useMlagRoles(ids.filter((id) => pairOf(id) === 0));
  const roles1 = useMlagRoles(ids.filter((id) => pairOf(id) === 1));
  const roles: Record<string, MlagRole> = { ...roles0, ...roles1 };

  if (switchId) return <SwitchPanel switchId={switchId} mlagRole={roles[switchId] ?? null} />;

  if (isLoading) return <Skeleton className="h-64 w-full" />;
  if (error || !switches) {
    return (
      <div className="rounded-lg border border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
        Liste des switches indisponible : {error instanceof Error ? error.message : "erreur"}
      </div>
    );
  }
  if (switches.length === 0) {
    return <p className="text-sm text-muted-foreground">Aucun switch enregistré.</p>;
  }

  const groups = [0, 1].map((i) => switches.filter((sw) => pairOf(sw.id) === i)).filter((g) => g.length);
  return (
    <div className="flex flex-col gap-10">
      {groups.map((group, i) => (
        <div key={i} className="flex flex-col gap-10">
          {groups.length > 1 && <h2 className="text-base font-semibold">{fmt(t.project.switches.room, { n: pairOf(group[0]!.id) + 1 })}</h2>}
          {group.map((sw) => (
            <SwitchPanel key={sw.id} switchId={sw.id} title={sw.label} mlagRole={roles[sw.id] ?? null} />
          ))}
        </div>
      ))}
    </div>
  );
}
