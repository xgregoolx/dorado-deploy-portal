import type { HardwareLayout, PortRole, SwitchLldp, SwitchMacTable } from "@/api/types";

/** Équipement/port distant câblé sur un port du switch, vu par LLDP (+ corrélation Dorado). */
export interface RemoteEndpoint {
  system: string | null; // nom du voisin (ex. DRD1, SW2, ToR)
  port: string | null; // port distant lisible (ex. CTE0.A.IOM0.P1)
  bayCode: string | null; // code baie si c'est une Dorado du projet
  ip: string | null; // management address annoncée en LLDP
}
export interface SwitchPortLink {
  role: PortRole | null; // rôle Dorado du port distant (iscsi, replication…), si identifié
  remote: RemoteEndpoint;
}

export interface BayRef {
  id: string;
  code: string;
  ip: string;
}

const normMac = (s: string | null | undefined): string => (s ?? "").toLowerCase().replace(/[^0-9a-f]/g, "");
const lc = (s: string | null | undefined): string => (s ?? "").trim().toLowerCase();

interface DoradoPortRef {
  bayCode: string;
  location: string | null;
  role: PortRole | null;
  ip: string;
}

/** Corrèle chaque port du switch avec le port Dorado câblé dessus, pour reporter le
 * code couleur rôle (iSCSI, réplication…) et le port distant. Deux sources :
 *  1. la **table d'adresses MAC** du switch (FDB) — fiable même quand la baie n'émet
 *     pas de LLDP (cas du stockage) : MAC apprise sur le port → port Dorado par MAC ;
 *  2. le **LLDP** quand il est présent — IP de management → baie, et port distant par
 *     MAC (chassis/port) ou nom/location ; il apporte en plus le nom d'équipement. */
export function buildPortLinks(
  lldp: SwitchLldp | undefined,
  macTable: SwitchMacTable | undefined,
  bays: BayRef[],
  layouts: Record<string, HardwareLayout | undefined>,
): Record<string, SwitchPortLink> {
  const out: Record<string, SwitchPortLink> = {};
  // Index des ports Dorado du projet : par MAC et par nom/location.
  const byMac = new Map<string, DoradoPortRef>();
  const byName = new Map<string, DoradoPortRef>();
  for (const bay of bays) {
    for (const p of layouts[bay.id]?.rear ?? []) {
      const ref: DoradoPortRef = { bayCode: bay.code, location: p.location ?? p.name ?? null, role: p.role ?? null, ip: bay.ip };
      const m = normMac(p.mac);
      if (m) byMac.set(m, ref);
      if (p.location) byName.set(lc(p.location), ref);
      if (p.name) byName.set(lc(p.name), ref);
    }
  }

  const portNames = new Set<string>([...Object.keys(lldp ?? {}), ...Object.keys(macTable ?? {})]);
  for (const name of portNames) {
    const n = lldp?.[name];
    // 1) Table MAC : rôle + port Dorado (fonctionne sans LLDP).
    let d: DoradoPortRef | undefined;
    for (const mac of macTable?.[name] ?? []) {
      const hit = byMac.get(normMac(mac));
      if (hit) {
        d = hit;
        break;
      }
    }
    // 2) LLDP : port distant par MAC (chassis/port) ou nom/location.
    if (!d && n) {
      d = byMac.get(normMac(n.port_id)) ?? byMac.get(normMac(n.chassis_id)) ?? byName.get(lc(n.port_id)) ?? byName.get(lc(n.port_description));
    }
    const bayByMgmt = n ? bays.find((b) => b.ip && b.ip === n.mgmt_address) : undefined;
    const role: PortRole | null = d?.role ?? null;
    const port = d?.location ?? (n ? n.port_description || n.port_id : null);
    const bayCode = d?.bayCode ?? bayByMgmt?.code ?? null;
    const ip = d?.ip ?? n?.mgmt_address ?? null;
    const system = n?.system_name ?? bayCode;
    if (role == null && port == null && system == null) continue;
    out[name] = { role, remote: { system, port, bayCode, ip } };
  }
  return out;
}
