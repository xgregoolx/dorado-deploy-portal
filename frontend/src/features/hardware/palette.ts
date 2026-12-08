import type { DiskSlot, PortRole } from "@/api/types";

/** Couleurs des rôles de port (mêmes teintes que l'ancienne vue arrière). */
export const ROLE_COLOR: Record<PortRole, string> = {
  management: "#3b82f6",
  iscsi: "#14b8a6",
  nfs: "#a855f7",
  cifs: "#f97316",
  "nfs+cifs": "#ec4899",
  replication: "#c026d3",
  fc: "#475569",
  service: "#d97706",
  maintenance: "#64748b",
};

/** Libellé court affiché dans une cage SFP (40 unités de large). */
export const ROLE_SHORT: Record<PortRole, string> = {
  management: "MGMT",
  iscsi: "iSCSI",
  nfs: "NFS",
  cifs: "CIFS",
  "nfs+cifs": "N+C",
  replication: "REPL",
  fc: "FC",
  service: "SVC",
  maintenance: "MAINT",
};

export type DiskState = "inPool" | "free" | "failed" | "empty";

export function diskState(disk: DiskSlot | undefined): DiskState {
  if (!disk) return "empty";
  if (!disk.health_ok) return "failed";
  return disk.used ? "inPool" : "free";
}

/** Bandeau de la poignée du tiroir disque, par état. */
export const DISK_COLOR: Record<DiskState, string> = {
  inPool: "#22c55e",
  free: "#60a5fa",
  failed: "#ef4444",
  empty: "transparent",
};

/** Métal du châssis : identique en thème clair et sombre (c'est un objet physique). */
export const METAL = {
  frame: "#4b4e53",
  bezel: "#2a2c30",
  ear: "#3a3d42",
  earLight: "#55595f",
  carrier: "#1d1f22",
  carrierEdge: "#0e0f10",
  handle: "#8b8f96",
  handleLight: "#b7bbc1",
  mesh: "#0a0a0b",
  rear: "#d6d8da",
  rearEdge: "#7c7f83",
  rearSlot: "#e4e5e6",
  rearDark: "#1a1b1d",
  text: "#222",
} as const;
