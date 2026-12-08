import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { del, get, post } from "./client";
import type {
  AssignInput,
  NetworkVendor,
  PreflightResult,
  Deployment,
  InstallReport,
  QuorumHostConfig,
  QuorumHostInput,
  QuorumTest,
  ReplicationJob,
  ReplicationJobKind,
  ReplicationRunInput,
  BackupsResponse,
  BayJob,
  CleanupInput,
  FactoryResetInput,
  RestoreInput,
  BayProgress,
  ConfigStatus,
  HostDecl,
  HostsApplyResponse,
  HostsResponse,
  LunGroupDecl,
  LunsApplyResponse,
  LunsResponse,
  Naming,
  PoolsSummary,
  HardwareLayout,
  HyperMetroTopology,
  HyperReplicationStatus,
  InspectionState,
  InspectionSummary,
  Project,
  ProjectArchive,
  ProjectInput,
  ProjectSwitchResult,
  SwitchInventory,
  SwitchLldp,
  SwitchMacTable,
  SwitchMlag,
  SwitchListItem,
  DeclaredVlan,
} from "./types";

export const keys = {
  project: ["project"] as const,
  progress: (bay: string) => ["progress", bay] as const,
  replication: (kind: string) => ["replication-status", kind] as const,
  archives: ["project-archives"] as const,
  layout: (bay: string) => ["hardware-layout", bay] as const,
};

export function useProject() {
  return useQuery({ queryKey: keys.project, queryFn: () => get<Project>("/api/project") });
}

/** Contrôle avant déploiement, sur le projet enregistré (cf app/preflight.py). */
export function usePreflight() {
  return useQuery({ queryKey: ["preflight"], queryFn: () => get<PreflightResult>("/api/project/preflight") });
}

/** Déroulé de déploiement : interrogé toutes les 2 s tant qu'une étape tourne. */
export function useDeployment() {
  return useQuery({
    queryKey: ["deployment"],
    queryFn: () => get<{ deployment: Deployment | null }>("/api/deploy/state"),
    refetchInterval: (q) => (q.state.data?.deployment?.running ? 2000 : false),
  });
}

export function useReports() {
  return useQuery({ queryKey: ["reports"], queryFn: () => get<InstallReport[]>("/api/reports") });
}

/** Génère un rapport (lecture des baies et switchs : ~30 s). */
export function useGenerateReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<{ id: string; links: number }>("/api/reports"),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["reports"] }),
  });
}

export function useDeployAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ action, inputs }: { action: "start" | "continue" | "skip" | "stop" | "reset"; inputs?: Record<string, string> }) =>
      post<{ deployment: Deployment | null }>(`/api/deploy/${action}`, inputs ? { inputs } : {}),
    onSuccess: (data) => {
      qc.setQueryData(["deployment"], data);
      // les étapes changent le projet (IP des baies) et l'état des baies
      void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "deployment" });
    },
  });
}

/** Dépose (fichier) ou retire (null) la licence d'une baie du projet. */
export function useProjectLicense() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ bay, file }: { bay: string; file: File | null }) => {
      const path = `/api/project/license?bay=${encodeURIComponent(bay)}`;
      if (!file) return del<Project>(path);
      const body = new FormData();
      body.append("file", file);
      return post<Project>(path, body);
    },
    onSuccess: (project) => {
      qc.setQueryData(keys.project, project);
      void qc.invalidateQueries({ queryKey: ["preflight"] });
    },
  });
}

/** Liste des switches du registre (onglet Switchs). */
export function useSwitches() {
  return useQuery({ queryKey: ["switches"], queryFn: () => get<SwitchListItem[]>("/api/switches") });
}

/** Inventaire NETCONF d'un switch (système, ports, VLANs) pour la vue physique. */
export function useSwitchInventory(switchId = "sw1") {
  return useQuery({
    queryKey: ["switch-inventory", switchId],
    queryFn: () => get<SwitchInventory>("/api/switch/inventory", { switch: switchId }),
    staleTime: 15_000,
  });
}

/** Assigne des ports en access sur un VLAN (créé au besoin). Les routes renvoient
 * l'inventaire rafraîchi, qu'on place directement dans le cache. */
export function useAssignSwitchVlan(switchId = "sw1") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { ports: string[]; vlan: number; description?: string }) =>
      post<SwitchInventory>("/api/switch/assign", { switch: switchId, ...input }),
    onSuccess: (inv) => qc.setQueryData(["switch-inventory", switchId], inv),
  });
}

export function useDeleteSwitchVlan(switchId = "sw1") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vlanId: number) => del<SwitchInventory>(`/api/switch/vlan/${vlanId}?switch=${switchId}`),
    onSuccess: (inv) => qc.setQueryData(["switch-inventory", switchId], inv),
  });
}

/** Inventaire matériel de plusieurs baies (pour corréler le LLDP switch ↔ rôle
 * des ports Dorado). Partage le cache de `useHardwareLayout`. */
export function useBayLayouts(bayIds: string[]): Record<string, HardwareLayout | undefined> {
  const results = useQueries({
    queries: bayIds.map((id) => ({
      queryKey: keys.layout(id),
      queryFn: () => get<HardwareLayout>("/api/hardware/layout", { bay: id }),
      staleTime: 30_000,
      retry: false,
    })),
  });
  const out: Record<string, HardwareLayout | undefined> = {};
  bayIds.forEach((id, i) => {
    out[id] = results[i]?.data;
  });
  return out;
}

/** Voisins LLDP par port (équipement/port distant câblé). */
export function useSwitchLldp(switchId = "sw1") {
  return useQuery({
    queryKey: ["switch-lldp", switchId],
    queryFn: () => get<SwitchLldp>("/api/switch/lldp", { switch: switchId }),
    staleTime: 15_000,
  });
}

/** Table d'adresses MAC (FDB) par port — corrèle les ports Dorado même sans LLDP. */
export function useSwitchMacTable(switchId = "sw1") {
  return useQuery({
    queryKey: ["switch-mac-table", switchId],
    queryFn: () => get<SwitchMacTable>("/api/switch/mac-table", { switch: switchId }),
    staleTime: 15_000,
  });
}

/** État M-LAG (DFS-groups + Eth-Trunks). */
export function useSwitchMlag(switchId = "sw1") {
  return useQuery({
    queryKey: ["switch-mlag", switchId],
    queryFn: () => get<SwitchMlag>("/api/switch/mlag", { switch: switchId }),
    staleTime: 10_000,
  });
}

export type MlagRole = "master" | "backup" | null;

/** Rôle M-LAG (Master/Backup) de chaque baie, dérivé de la priorité DFS-group :
 * la priorité la plus haute est Master, les autres Backup. En cas d'égalité, le
 * départage se fait par System ID côté équipement (non lisible ici) → rôle laissé
 * indéterminé. Partage le cache de `useSwitchMlag` (même queryKey) : pas de
 * requête en double. */
export function useMlagRoles(ids: string[]): Record<string, MlagRole> {
  const results = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["switch-mlag", id],
      queryFn: () => get<SwitchMlag>("/api/switch/mlag", { switch: id }),
      staleTime: 10_000,
    })),
  });
  const prio: Record<string, number | null> = {};
  ids.forEach((id, i) => {
    const g = results[i]?.data?.dfs_groups[0];
    const p = g && g.priority != null ? Number(g.priority) : NaN;
    prio[id] = Number.isFinite(p) ? p : null;
  });
  const vals = Object.values(prio).filter((v): v is number => v != null);
  const max = vals.length ? Math.max(...vals) : null;
  const maxCount = vals.filter((v) => v === max).length;
  const out: Record<string, MlagRole> = {};
  for (const id of ids) {
    const p = prio[id];
    if (p == null || max == null) out[id] = null;
    else if (p === max) out[id] = maxCount === 1 ? "master" : null;
    else out[id] = "backup";
  }
  return out;
}

/** Mutations M-LAG : chaque route renvoie l'état M-LAG rafraîchi. */
export function useMlagAction(switchId = "sw1") {
  const qc = useQueryClient();
  const sync = (m: SwitchMlag) => qc.setQueryData(["switch-mlag", switchId], m);
  return {
    dfsGroup: useMutation({
      mutationFn: (i: { group_id: number; priority?: number }) => post<SwitchMlag>("/api/switch/mlag/dfs-group", { switch: switchId, ...i }),
      onSuccess: sync,
    }),
    peerLink: useMutation({
      mutationFn: (i: { trunk_id: number; members: string[] }) => post<SwitchMlag>("/api/switch/mlag/peer-link", { switch: switchId, ...i }),
      onSuccess: sync,
    }),
    member: useMutation({
      mutationFn: (i: { trunk_id: number; mlag_id: number; members: string[] }) => post<SwitchMlag>("/api/switch/mlag/member", { switch: switchId, ...i }),
      onSuccess: sync,
    }),
    deleteTrunk: useMutation({
      mutationFn: (name: string) => del<SwitchMlag>(`/api/switch/eth-trunk/${name.replace(/\D/g, "")}?switch=${switchId}`),
      onSuccess: sync,
    }),
    deleteDfs: useMutation({
      mutationFn: (id: number) => del<SwitchMlag>(`/api/switch/mlag/dfs-group/${id}?switch=${switchId}`),
      onSuccess: sync,
    }),
  };
}

/** Catalogue de VLANs déclarés (page d'accueil), partagé avec la page switch. */
export function useVlans() {
  return useQuery({ queryKey: ["vlans"], queryFn: () => get<DeclaredVlan[]>("/api/vlans") });
}

export function useUpsertVlan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { vid: number; name: string }) => post<DeclaredVlan[]>("/api/vlans", v),
    onSuccess: (list) => qc.setQueryData(["vlans"], list),
  });
}

export function useDeleteDeclaredVlan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vid: number) => del<DeclaredVlan[]>(`/api/vlans/${vid}`),
    onSuccess: (list) => qc.setQueryData(["vlans"], list),
  });
}

export function useBayProgress(bayId: string, enabled = true) {
  return useQuery({
    queryKey: keys.progress(bayId),
    queryFn: () => get<BayProgress>("/api/project/progress", { bay: bayId }),
    enabled,
    staleTime: 30_000,
  });
}

/** Famille « sauvegarde » (OceanProtect), détectée depuis le modèle comme côté
 * portail (`app/device_profile.py` : productModeString contient « OceanProtect »).
 * Cette famille n'a pas de licence HyperMetro : l'option est masquée. */
export function isBackupFamily(model: string | null | undefined): boolean {
  return !!model && model.toLowerCase().includes("oceanprotect");
}

/** Vrai si une des baies actives du projet est une OceanProtect (donc HyperMetro
 * non disponible). S'appuie sur le modèle déjà relevé par la progression des baies
 * (mêmes requêtes que les cartes de progression : pas d'appel réseau en plus). */
export function useProjectHasBackupFamily(project: Project): boolean {
  const b0 = project.bays[0];
  const b1 = project.bays[1];
  const p0 = useBayProgress(b0?.id ?? "__none0", !!b0);
  const p1 = useBayProgress(b1?.id ?? "__none1", !!b1 && project.bay_count > 1);
  // Famille déclarée à la création (assistant) OU détectée en direct : l'une
  // suffit à masquer HyperMetro, y compris avant toute connexion.
  const declared = project.bays.slice(0, project.bay_count).some((b) => b.family === "oceanprotect");
  return declared || isBackupFamily(p0.data?.system?.model) || isBackupFamily(p1.data?.system?.model);
}

export function useHyperMetroTopology(project: Project | undefined) {
  const [local, remote] = project?.bays ?? [];
  return useQuery({
    queryKey: keys.replication("hypermetro"),
    queryFn: () =>
      get<HyperMetroTopology>("/api/hypermetro/topology", {
        local_bay: local?.id ?? "",
        remote_bay: remote?.id ?? "",
        quorum_ip: project?.replication_params.quorum_ip ?? "",
      }),
    enabled: project?.replication === "hypermetro" && Boolean(local && remote),
    staleTime: 30_000,
  });
}

export function useHyperReplicationStatus(project: Project | undefined) {
  const [primary, secondary] = project?.bays ?? [];
  return useQuery({
    queryKey: keys.replication("hyperreplication"),
    queryFn: () =>
      get<HyperReplicationStatus>("/api/hyperreplication/status", {
        primary: primary?.id ?? "",
        secondary: secondary?.id ?? "",
      }),
    enabled: project?.replication === "hyperreplication" && Boolean(primary && secondary),
    staleTime: 30_000,
  });
}

export function useArchives(enabled: boolean) {
  return useQuery({ queryKey: keys.archives, queryFn: () => get<ProjectArchive[]>("/api/project/files"), enabled });
}

export function useHardwareLayout(bayId: string) {
  return useQuery({
    queryKey: keys.layout(bayId),
    queryFn: () => get<HardwareLayout>("/api/hardware/layout", { bay: bayId }),
    staleTime: 60_000,
  });
}

/** Enregistre le projet, l'archive sur le portail et renvoie l'id de l'archive. */
export function useSaveProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: ProjectInput) => {
      const project = await post<Project>("/api/project", input);
      const { id } = await post<{ id: string }>("/api/project/files");
      return { project, archiveId: id };
    },
    onSuccess: ({ project }) => {
      qc.setQueryData(keys.project, project);
      void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "project" });
    },
  });
}

/** Charger un projet (archive du portail ou fichier) ou repartir de zéro. */
export function useSwitchProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (source: { archiveId: string } | { file: File } | { topology: string; network: NetworkVendor }) => {
      if ("topology" in source) return post<ProjectSwitchResult>("/api/project/new", { topology: source.topology, network: source.network });
      if ("file" in source) {
        const body = new FormData();
        body.append("file", source.file);
        return post<ProjectSwitchResult>("/api/project/load", body);
      }
      return post<ProjectSwitchResult>("/api/project/load", { id: source.archiveId });
    },
    onSuccess: (result) => {
      qc.setQueryData(keys.project, result.project);
      void qc.invalidateQueries();
    },
  });
}

// ---------------------------------------------------------------------
// Phase 2 : configuration, attribution des LIF, hosts, LUN
// ---------------------------------------------------------------------
export const bayKeys = {
  config: (bay: string) => ["config", bay] as const,
  pools: ["pools"] as const,
  naming: (bay: string) => ["naming", bay] as const,
  hosts: (bay: string) => ["hosts", bay] as const,
  luns: (bay: string) => ["luns", bay] as const,
};

export function useConfigStatus(bay: string) {
  return useQuery({ queryKey: bayKeys.config(bay), queryFn: () => get<ConfigStatus>("/api/config/status", { bay }) });
}

/** Après une écriture sur la baie : relire ce qui dépend d'elle. */
function useBayInvalidation(bay: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: bayKeys.config(bay) }),
      qc.invalidateQueries({ queryKey: keys.progress(bay) }),
      qc.invalidateQueries({ queryKey: keys.layout(bay) }),
      qc.invalidateQueries({ queryKey: bayKeys.pools }),
      qc.invalidateQueries({ queryKey: keys.project }),
    ]);
}

export function useLicenseImport(bay: string) {
  const invalidate = useBayInvalidation(bay);
  return useMutation({
    mutationFn: (source: { file: File } | { candidate: string }) => {
      const body = new FormData();
      if ("file" in source) body.append("file", source.file);
      else body.append("candidate", source.candidate);
      return post<{ ok: true; file: string }>(`/api/config/license?${new URLSearchParams({ bay })}`, body);
    },
    onSuccess: () => invalidate(),
  });
}

export function useCreatePool(bay: string) {
  const invalidate = useBayInvalidation(bay);
  return useMutation({
    mutationFn: (input: { name: string; raid_level: string }) => post<{ ok: true }>("/api/config/pool", { bay, ...input }),
    onSuccess: () => invalidate(),
  });
}

export function useSetServers(bay: string, kind: "ntp" | "dns") {
  const invalidate = useBayInvalidation(bay);
  return useMutation({
    mutationFn: (servers: string[]) => post<{ ok: true }>(`/api/config/${kind}`, { bay, servers }),
    onSuccess: () => invalidate(),
  });
}

export function usePools() {
  return useQuery({ queryKey: bayKeys.pools, queryFn: () => get<PoolsSummary>("/api/pools") });
}

export function useNaming(bay: string) {
  return useQuery({ queryKey: bayKeys.naming(bay), queryFn: () => get<Naming>("/api/naming", { bay }) });
}

/** Une LIF par port, dans l'ordre ; continue après une erreur et renvoie le bilan. */
export function useAssignPorts(bay: string) {
  const invalidate = useBayInvalidation(bay);
  return useMutation({
    mutationFn: async ({ items, onProgress }: { items: AssignInput[]; onProgress: (done: number) => void }) => {
      const results: { name: string; ip?: string; error?: string }[] = [];
      for (const [i, item] of items.entries()) {
        try {
          const r = await post<{ ok: true; ip: string }>("/api/hardware/assign", item);
          results.push({ name: item.name, ip: r.ip });
        } catch (e) {
          results.push({ name: item.name, error: e instanceof Error ? e.message : String(e) });
        }
        onProgress(i + 1);
      }
      return results;
    },
    onSettled: () => invalidate(),
  });
}

/** Supprime une LIF (par NAME) sur la baie ; l'IP est rendue au pool côté serveur. */
export function useDeleteLif(bay: string) {
  const invalidate = useBayInvalidation(bay);
  return useMutation({
    mutationFn: (name: string) => post<{ ok: true; name: string; ip: string | null }>("/api/hardware/lif/delete", { bay, name }),
    onSettled: () => invalidate(),
  });
}

export function useHosts(bay: string) {
  return useQuery({ queryKey: bayKeys.hosts(bay), queryFn: () => get<HostsResponse>("/api/hosts", { bay }) });
}

export function useSaveHosts() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (hosts: HostDecl[]) => post<{ hosts: HostDecl[] }>("/api/hosts", { hosts }),
    onSuccess: () => qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "hosts" || q.queryKey[0] === "luns" || q.queryKey[0] === "progress" }),
  });
}

export function useApplyHosts() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ bays, names }: { bays: string[]; names?: string[] }) => {
      const out: HostsApplyResponse[] = [];
      for (const bay of bays) out.push(await post<HostsApplyResponse>("/api/hosts/apply", names ? { bay, names } : { bay }));
      return out;
    },
    onSettled: () => qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "hosts" || q.queryKey[0] === "progress" }),
  });
}

export function useLuns(bay: string) {
  return useQuery({ queryKey: bayKeys.luns(bay), queryFn: () => get<LunsResponse>("/api/luns", { bay }) });
}

export function useSaveLuns() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (lun_groups: LunGroupDecl[]) => post<{ lun_groups: LunGroupDecl[] }>("/api/luns", { lun_groups }),
    onSuccess: () => qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "luns" || q.queryKey[0] === "progress" }),
  });
}

export function useApplyLuns() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { bays?: string[]; names?: string[]; allow_pause?: boolean }) => post<LunsApplyResponse>("/api/luns/apply", input),
    onSettled: () => qc.invalidateQueries({ predicate: (q) => ["luns", "progress", "replication-status"].includes(String(q.queryKey[0])) }),
  });
}

// ---------------------------------------------------------------------
// Phase 3 : sauvegarde et reset
// ---------------------------------------------------------------------
export const opsKeys = {
  backups: (bay: string) => ["backups", bay] as const,
  job: (bay: string) => ["bay-job", bay] as const,
};

export function useBackups(bay: string) {
  return useQuery({ queryKey: opsKeys.backups(bay), queryFn: () => get<BackupsResponse>("/api/bay-ops/backups", { bay }) });
}

/** État du dernier job de la baie, relu toutes les 3 s tant qu'il tourne. */
export function useBayJob(bay: string) {
  return useQuery({
    queryKey: opsKeys.job(bay),
    queryFn: () => get<{ job: BayJob | null }>("/api/bay-ops/state", { bay }).then((r) => r.job),
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
}

export function useBackupNow(bay: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<{ id: string }>("/api/bay-ops/backup", { bay }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["backups"] }),
  });
}

export function useUploadBackup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return post<{ id: string }>("/api/bay-ops/backup/upload", body);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["backups"] }),
  });
}

type JobRequest =
  | { op: "restore"; input: RestoreInput }
  | { op: "cleanup"; input: CleanupInput }
  | { op: "factory-reset"; input: FactoryResetInput };

/** Lance un job (ou sa vérification, dry_run) ; le suivi passe par useBayJob. */
export function useStartJob(bay: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ op, input, dryRun }: JobRequest & { dryRun: boolean }) =>
      post<BayJob>(`/api/bay-ops/${op}`, { bay, dry_run: dryRun, ...input }),
    onSuccess: (job) => qc.setQueryData(opsKeys.job(bay), job),
  });
}

export function useCancelJob(bay: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<{ cancelled: boolean }>("/api/bay-ops/cancel"),
    onSettled: () => qc.invalidateQueries({ queryKey: opsKeys.job(bay) }),
  });
}

// ---------------------------------------------------------------------
// Phase 4 : HyperMetro, HyperReplication, quorum
// ---------------------------------------------------------------------
const JOB_STATE_URL: Record<ReplicationJobKind, string> = {
  hypermetro: "/api/hypermetro/state",
  hyperreplication: "/api/hyperreplication/state",
  quorum: "/api/quorum/state",
};
const JOB_RUN_URL: Record<ReplicationJobKind, string> = {
  hypermetro: "/api/hypermetro/run",
  hyperreplication: "/api/hyperreplication/run",
  quorum: "/api/quorum/run",
};

/** Dernier job de réplication du type demandé, relu toutes les 3 s tant qu'il tourne. */
export function useReplicationJob(kind: ReplicationJobKind) {
  return useQuery({
    queryKey: ["replication-job", kind] as const,
    queryFn: () => get<{ job: ReplicationJob | null }>(JOB_STATE_URL[kind]).then((r) => r.job),
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
}

export function useRunReplication(kind: ReplicationJobKind) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ input, dryRun }: { input: Partial<ReplicationRunInput> & Pick<ReplicationRunInput, "local_bay" | "remote_bay">; dryRun: boolean }) =>
      post<ReplicationJob>(JOB_RUN_URL[kind], { ...input, dry_run: dryRun }),
    onSuccess: (job) => qc.setQueryData(["replication-job", kind], job),
  });
}

export function useCancelReplication(kind: ReplicationJobKind) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<{ cancelled: boolean }>("/api/hypermetro/cancel"),
    onSettled: () => qc.invalidateQueries({ queryKey: ["replication-job", kind] }),
  });
}

export function useQuorumHost() {
  return useQuery({ queryKey: ["quorum-host"], queryFn: () => get<QuorumHostConfig>("/api/quorum/host") });
}

export function useSaveQuorumHost() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: QuorumHostInput) => post<QuorumHostConfig>("/api/quorum/host", input),
    onSuccess: (cfg) => qc.setQueryData(["quorum-host"], cfg),
  });
}

/** Le serveur renvoie 502 avec le détail : on garde le corps pour l'afficher. */
export function useTestQuorum() {
  return useMutation({
    mutationFn: async () => {
      const res = await fetch("/api/quorum/test", { method: "POST" });
      return (await res.json()) as QuorumTest;
    },
  });
}

export function useFullTopology(local: string, remote: string, quorumIp: string, enabled: boolean) {
  return useQuery({
    queryKey: ["replication-status", "hypermetro", local, remote, quorumIp] as const,
    queryFn: () => get<HyperMetroTopology>("/api/hypermetro/topology", { local_bay: local, remote_bay: remote, quorum_ip: quorumIp }),
    enabled,
  });
}

export function useHrStatus(primary: string, secondary: string, enabled: boolean) {
  return useQuery({
    queryKey: ["replication-status", "hyperreplication", primary, secondary] as const,
    queryFn: () => get<HyperReplicationStatus>("/api/hyperreplication/status", { primary, secondary }),
    enabled,
  });
}

// ---------------------------------------------------------------------
// Inspection de mise en service
// ---------------------------------------------------------------------
const inspectKeys = {
  state: (bay: string) => ["inspection-state", bay] as const,
  history: (bay: string) => ["inspection-history", bay] as const,
};

/** État de l'inspection de la baie, relu toutes les 2 s tant qu'elle tourne. */
export function useInspectionState(bay: string) {
  return useQuery({
    queryKey: inspectKeys.state(bay),
    queryFn: () => get<InspectionState>("/api/inspection/state", { bay }),
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  });
}

export function useInspectionHistory(bay: string) {
  return useQuery({
    queryKey: inspectKeys.history(bay),
    queryFn: () => get<{ inspections: InspectionSummary[] }>("/api/inspection/history", { bay }).then((r) => r.inspections),
  });
}

export function useStartInspection(bay: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { finish: boolean; with_peer: boolean }) => post<InspectionState>("/api/inspection/start", { bay, ...input }),
    onSuccess: () => qc.invalidateQueries({ queryKey: inspectKeys.state(bay) }),
  });
}

export function useCancelInspection(bay: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<{ cancelled: boolean }>("/api/inspection/cancel", { bay }),
    onSettled: () => qc.invalidateQueries({ queryKey: inspectKeys.state(bay) }),
  });
}

export function inspectionReportUrl(bay: string, id: string, download = false): string {
  return `/api/inspection/${encodeURIComponent(bay)}/${encodeURIComponent(id)}/report${download ? "?download=1" : ""}`;
}
