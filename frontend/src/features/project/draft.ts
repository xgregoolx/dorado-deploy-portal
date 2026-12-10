import {
  BAY_NETWORK_ROLES,
  CONTROLLERS,
  NETWORK_ROLES,
  SUBNET2_ROLES,
  type BayNetworkRole,
  type FixedIps,
  type NetworkInput,
  type NetworkMode,
  type NetworkRole,
  type Project,
  type ProjectBay,
  type ProjectInput,
} from "@/api/types";

/** Brouillon du formulaire : ce que POST /api/project attend. */
export type Draft = ProjectInput;

/** Réseau du formulaire ; `withFt2` : avec son 2e sous-réseau (FT2), vide à défaut. */
function netInput(n: Partial<NetworkInput> | undefined, withFt2: boolean): NetworkInput {
  const out: NetworkInput = { range: n?.range ?? "", gateway: n?.gateway ?? "", vlan: n?.vlan ?? "" };
  if (withFt2) out.ft2 = netInput(n?.ft2, false);
  return out;
}

function bayNetworks(src?: Partial<Record<BayNetworkRole, Partial<NetworkInput>>>): Record<BayNetworkRole, NetworkInput> {
  return Object.fromEntries(
    BAY_NETWORK_ROLES.map((role) => [role, netInput(src?.[role], SUBNET2_ROLES.includes(role))]),
  ) as Record<BayNetworkRole, NetworkInput>;
}

function fixedIps(src: ProjectBay["fixed_ips"], clean = false): FixedIps {
  return Object.fromEntries(
    BAY_NETWORK_ROLES.map((role) => [
      role,
      Object.fromEntries(
        CONTROLLERS.map((c) => {
          const list = src?.[role]?.[c] ?? [];
          return [c, clean ? list.map((ip) => ip.trim()).filter(Boolean) : [...list]];
        }),
      ),
    ]),
  ) as FixedIps;
}

const trimNet = (n: NetworkInput): NetworkInput => ({
  range: n.range.trim(),
  gateway: n.gateway.trim(),
  vlan: n.vlan.trim(),
  ...(n.ft2 ? { ft2: trimNet(n.ft2) } : {}),
});

function pad(values: string[], size: number): string[] {
  return Array.from({ length: size }, (_, i) => values[i] ?? "");
}

export function draftFromProject(p: Project): Draft {
  const networks = Object.fromEntries(
    NETWORK_ROLES.map((role) => {
      const n = p.common.networks[role];
      return [role, { ...netInput(n, SUBNET2_ROLES.includes(role)), mode: n.mode ?? "range" }];
    }),
  ) as Record<NetworkRole, NetworkInput & { mode: NetworkMode }>;
  return {
    name: p.name,
    bay_count: p.bay_count,
    replication: p.bay_count < 2 ? "none" : p.replication,
    network: p.network,
    network_params: {
      user: p.network_params.user,
      password: "",
      peer_link: p.network_params.peer_link,
      sw1_ip: p.network_params.sw1_ip ?? "",
      sw2_ip: p.network_params.sw2_ip ?? "",
      two_pairs: Boolean(p.network_params.two_pairs),
      peer_link2: p.network_params.peer_link2 ?? "",
      sw3_ip: p.network_params.sw3_ip ?? "",
      sw4_ip: p.network_params.sw4_ip ?? "",
      interlink: p.network_params.interlink ?? "",
    },
    common: {
      ntp: pad(p.common.ntp, 2),
      dns: pad(p.common.dns, 3),
      timezone: p.common.timezone || "Europe/Paris",
      mtu: p.common.mtu,
      naming_template: p.common.naming_template,
      pool_name: p.common.pool_name,
      pool_raid: p.common.pool_raid,
      protocols: [...p.common.protocols],
      networks,
    },
    bays: p.bays.map((b) => ({ code: b.code, site: b.site, ip: b.ip, user: b.user, password: "", family: b.family, mgmt_ip_a: b.mgmt_ip_a ?? "", mgmt_ip_b: b.mgmt_ip_b ?? "", mgmt_ip_c: b.mgmt_ip_c ?? "", mgmt_ip_d: b.mgmt_ip_d ?? "", networks: bayNetworks(b.networks), fixed_ips: fixedIps(b.fixed_ips) })),
    replication_params: { ...p.replication_params },
  };
}

/** Réseau IP utile au projet : management, protocole IP coché, réplication sur lien IP. */
export function networkRelevant(d: Draft, role: NetworkRole): boolean {
  if (role === "management") return true;
  if (role === "replication") return d.replication !== "none" && d.replication_params.link === "ip";
  return (d.common.protocols as string[]).includes(role);
}

/** Valeurs envoyées : champs rognés, listes NTP/DNS sans trous. */
export function toInput(d: Draft): ProjectInput {
  const trim = (s: string) => s.trim();
  return {
    ...d,
    name: d.name.trim(),
    network_params: {
      ...d.network_params,
      user: d.network_params.user.trim(),
      peer_link: d.network_params.peer_link.trim(),
      sw1_ip: d.network_params.sw1_ip.trim(),
      sw2_ip: d.network_params.sw2_ip.trim(),
      two_pairs: d.bay_count > 1 && d.network_params.two_pairs,
      peer_link2: d.network_params.peer_link2.trim(),
      sw3_ip: d.network_params.sw3_ip.trim(),
      sw4_ip: d.network_params.sw4_ip.trim(),
      interlink: d.network_params.interlink.trim(),
    },
    common: {
      ...d.common,
      ntp: d.common.ntp.map(trim).filter(Boolean),
      dns: d.common.dns.map(trim).filter(Boolean),
      timezone: d.common.timezone.trim(),
      naming_template: d.common.naming_template.trim(),
      pool_name: d.common.pool_name.trim(),
      networks: Object.fromEntries(
        Object.entries(d.common.networks).map(([role, n]) => [role, { ...trimNet(n), mode: n.mode }]),
      ) as Draft["common"]["networks"],
    },
    bays: d.bays.map((b) => ({
      code: b.code.trim(),
      site: b.site.trim(),
      ip: b.ip.trim(),
      user: b.user.trim(),
      password: b.password,
      ...(b.family ? { family: b.family } : {}),
      mgmt_ip_a: b.mgmt_ip_a.trim(),
      mgmt_ip_b: b.mgmt_ip_b.trim(),
      mgmt_ip_c: b.mgmt_ip_c.trim(),
      mgmt_ip_d: b.mgmt_ip_d.trim(),
      networks: bayNetworks(Object.fromEntries(Object.entries(b.networks).map(([r, n]) => [r, trimNet(n)]))),
      fixed_ips: fixedIps(b.fixed_ips, true),
    })),
  };
}

const SAMPLES = [
  { role: "iscsi", ctrl: "A", port: "P0", iom: "0" },
  { role: "replication", ctrl: "B", port: "P1", iom: "1" },
] as const;

export interface NamingSample {
  bay: string;
  description: string;
  name: string;
}

/** Même substitution que le serveur (app/naming.py) sur deux ports d'exemple par baie. */
export function namingPreview(d: Draft): NamingSample[] {
  return d.bays.slice(0, d.bay_count).flatMap((bay, i) =>
    SAMPLES.map((s) => {
      const tokens: Record<string, string> = {
        SITE: bay.site,
        BAY: bay.code,
        role: s.role,
        ROLE: s.role.toUpperCase(),
        ctrl: s.ctrl.toLowerCase(),
        CTRL: s.ctrl,
        port: s.port,
        PORTNUM: s.port.slice(1),
        iom: s.iom,
        IOM: s.iom,
      };
      return {
        bay: bay.code || `#${i + 1}`,
        description: `${s.role} · ${s.ctrl} · IOM${s.iom}.${s.port}`,
        name: d.common.naming_template.replace(/\{(\w+)\}/g, (m, k: string) => tokens[k] ?? m),
      };
    }),
  );
}
