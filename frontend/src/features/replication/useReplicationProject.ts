import { useState } from "react";
import { useProject } from "@/api/queries";

/** Projet et paire de baies choisie (par défaut : baie 1 → baie 2). */
export function useReplicationProject() {
  const { data: project, isPending } = useProject();
  const bays = project ? project.bays.slice(0, project.bay_count) : [];
  const [pair, setPair] = useState<{ local: string; remote: string } | null>(null);
  const current = pair ?? { local: bays[0]?.id ?? "", remote: bays[1]?.id ?? bays[0]?.id ?? "" };
  return { project, isPending, bays, pair: current, setPair };
}
