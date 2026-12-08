import { HardDrive, LayoutGrid, type LucideIcon, Network, Repeat2, Rocket, ShieldCheck } from "lucide-react";
import type { Project } from "@/api/types";
import type { Messages } from "@/i18n";

export interface NavItem {
  key: string;
  label: string;
  hint?: string;
  icon: LucideIcon;
  /** Route sous /ui. */
  href: string;
}

export function navItems(project: Project | undefined, t: Messages): NavItem[] {
  const items: NavItem[] = [{ key: "project", label: t.nav.project, icon: LayoutGrid, href: "/" }];
  if (!project) return items;
  items.push({ key: "deploy", label: t.nav.deploy, icon: Rocket, href: "/deploy" });
  for (const bay of project.bays.slice(0, project.bay_count)) {
    items.push({ key: bay.id, label: bay.code || bay.id, hint: bay.ip, icon: HardDrive, href: `/bay/${bay.id}` });
  }
  // Switchs Huawei uniquement : avec un autre constructeur, le portail ne les pilote pas.
  if (project.network !== "other") items.push({ key: "switch", label: "Switchs", icon: Network, href: "/switch" });
  if (project.replication !== "none") {
    const hm = project.replication === "hypermetro";
    items.push({
      key: "replication",
      label: hm ? t.nav.hypermetro : t.nav.hyperreplication,
      icon: hm ? ShieldCheck : Repeat2,
      href: `/${project.replication}`,
    });
  }
  return items;
}
