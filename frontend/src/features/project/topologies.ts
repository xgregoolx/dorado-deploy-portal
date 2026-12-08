import { Copy, DatabaseBackup, HardDrive, Repeat2, ShieldCheck, type LucideIcon } from "lucide-react";

/** Presets de l'assistant « nouveau projet ». Les ids correspondent à
 * `TOPOLOGIES` côté portail (app/project.py), qui construit les baies (nombre,
 * familles, préfixes DRD/OP, réplication). Ici : uniquement la présentation. */
export const TOPOLOGY_IDS = [
  "dorado_single",
  "dorado_hypermetro",
  "dorado_hyperreplication",
  "dorado_backup",
  "oceanprotect_single",
  "oceanprotect_replication",
] as const;

export type TopologyId = (typeof TOPOLOGY_IDS)[number];

export const TOPOLOGY_ICON: Record<TopologyId, LucideIcon> = {
  dorado_single: HardDrive,
  dorado_hypermetro: ShieldCheck,
  dorado_hyperreplication: Repeat2,
  dorado_backup: DatabaseBackup,
  oceanprotect_single: DatabaseBackup,
  oceanprotect_replication: Copy,
};

export const DEFAULT_TOPOLOGY: TopologyId = "dorado_single";
