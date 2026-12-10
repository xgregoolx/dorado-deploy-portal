/** Vues matérielles du rapport d'installation (DAT).
 *
 * Bundle autonome (IIFE) inliné par app/install_report.py dans le HTML du
 * rapport : il réutilise les composants des pages Stockage et Réseau pour que le
 * DAT montre exactement le même dessin. Les données sont lues dans
 * <script type="application/json" id="hw-data"> et chaque vue est rendue dans
 * l'élément <div data-hw="bay:<id>"> ou <div data-hw="switch:<id>">. */
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { Chassis, Port, PortRole, SwitchInventory } from "@/api/types";
import { ROLE_COLOR, ROLE_SHORT } from "@/features/hardware/palette";
import { RearView } from "@/features/hardware/RearView";
import { SwitchFrontView } from "@/features/switch/SwitchFrontView";
import type { SwitchPortLink } from "@/features/switch/portLinks";

interface ReportHw {
  bays: { id: string; chassis: Chassis }[];
  switches: { id: string; inventory: SwitchInventory; peer_link_ports: string[]; links: Record<string, { role: PortRole | null; remote: string }> }[];
}

const ROLE_LABEL: Partial<Record<PortRole, string>> = { replication: "Réplication", management: "Management", maintenance: "Maintenance" };
const noop = () => {};

function legend(roles: PortRole[], extra: [string, string][]) {
  const items: [string, string][] = [...roles.map((r): [string, string] => [ROLE_COLOR[r], ROLE_LABEL[r] ?? ROLE_SHORT[r]]), ...extra];
  return `<div class="hw-legend">${items.map(([c, l]) => `<span><i style="background:${c}"></i>${l}</span>`).join("")}</div>`;
}

function render() {
  const el = document.getElementById("hw-data");
  if (!el?.textContent) return;
  const data = JSON.parse(el.textContent) as ReportHw;

  for (const bay of data.bays) {
    const target = document.querySelector(`[data-hw="bay:${bay.id}"]`);
    if (!target) continue;
    const ports = bay.chassis.controllers.flatMap((c) => [...c.onboard, ...c.slots.flatMap((s) => s.ports)]);
    const roles = [...new Set(ports.map((p) => p.role).filter((r): r is PortRole => Boolean(r)))];
    const svg = renderToStaticMarkup(
      h(RearView, {
        chassis: bay.chassis, focusedId: null, selectedIds: new Set<string>(), onSelect: noop, onHover: noop,
        portLabel: (p: Port) => `${p.location ?? p.name}${p.role ? ` · ${ROLE_SHORT[p.role]}` : ""}${p.ip ? ` · ${p.ip}` : ""}`,
      }),
    );
    target.innerHTML = svg + legend(roles, [["#4ee05a", "lien up"]]);
  }

  for (const sw of data.switches) {
    const target = document.querySelector(`[data-hw="switch:${sw.id}"]`);
    if (!target) continue;
    const portLinks: Record<string, SwitchPortLink> = {};
    for (const [port, l] of Object.entries(sw.links)) {
      portLinks[port] = { role: l.role, remote: { system: null, port: l.remote, bayCode: null, ip: null } };
    }
    const roles = [...new Set(Object.values(sw.links).map((l) => l.role).filter((r): r is PortRole => Boolean(r)))];
    const svg = renderToStaticMarkup(
      h(SwitchFrontView, { inventory: sw.inventory, peerLinkPorts: new Set(sw.peer_link_ports), portLinks }),
    );
    target.innerHTML = svg + legend(roles, []);
  }
}

render();
