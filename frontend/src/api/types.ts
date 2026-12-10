/** Réponses de l'API Flask (main.py), décrites telles que le serveur les renvoie. */

export type ReplicationType = "none" | "hypermetro" | "hyperreplication";
/** Réseau de stockage : switchs Huawei gérés par le portail, ou autre constructeur / pas de switch. */
export type NetworkVendor = "huawei" | "other";
export const NETWORK_ROLES = ["management", "iscsi", "nfs", "cifs", "replication"] as const;
export type NetworkRole = (typeof NETWORK_ROLES)[number];
/** Protocoles d'accès des hosts (cf app/project.py ACCESS_PROTOCOLS). */
export const ACCESS_PROTOCOLS = ["iscsi", "nfs", "cifs", "fc"] as const;
export type AccessProtocol = (typeof ACCESS_PROTOCOLS)[number];
export type ReplicationLink = "ip" | "fc";
/** Réseaux qu'une baie peut redéfinir (autre salle / autre sous-réseau), cf app/project.py. */
export const BAY_NETWORK_ROLES = ["iscsi", "nfs", "cifs", "replication"] as const;
export type BayNetworkRole = (typeof BAY_NETWORK_ROLES)[number];
/** Réseaux qui admettent un 2e sous-réseau (deuxième fault domain / fabric), cf app/project.py SUBNET2_ROLES. */
export const SUBNET2_ROLES: readonly string[] = ["iscsi", "replication"];
export interface NetworkInput {
  range: string;
  gateway: string;
  vlan: string;
  /** 2e sous-réseau (FT2) : rôles de SUBNET2_ROLES seulement. */
  ft2?: NetworkInput;
}
/** Adressage : plage où le portail prend les IP, ou adresses imposées saisies dans le projet. */
export type NetworkMode = "range" | "fixed";
/** C et D : baies à quatre contrôleurs (laisser vides sinon). */
export const CONTROLLERS = ["A", "B", "C", "D"] as const;
export type CtrlLetter = (typeof CONTROLLERS)[number];
export type FixedIps = Record<BayNetworkRole, Record<CtrlLetter, string[]>>;

export interface Network {
  range: string;
  gateway: string;
  vlan: string;
  mode?: NetworkMode;
  allocated: number;
  total: number;
  netmask: string | null;
  ft2?: Network;
}

/** Famille déclarée à la création (assistant). Détection en direct = source de
 * vérité une fois connecté (cf app/device_profile.py). */
export type DeviceFamily = "dorado" | "oceanprotect";

export interface ProjectBay {
  id: string;
  code: string;
  site: string;
  ip: string;
  user: string;
  family: DeviceFamily;
  has_password: boolean;
  /** Licence déposée sur le projet : son ESN identifie la baie physique. */
  license?: { file: string; esn: string };
  /** Plages propres à la baie ; range vide = plage commune du projet. */
  networks?: Partial<Record<BayNetworkRole, Network>>;
  /** IP de management imposées pour les contrôleurs A et B ; vide = prise dans la plage. */
  mgmt_ip_a?: string;
  mgmt_ip_b?: string;
  mgmt_ip_c?: string;
  mgmt_ip_d?: string;
  fixed_ips?: Partial<Record<BayNetworkRole, Partial<Record<CtrlLetter, string[]>>>>;
}

export type PreflightLevel = "error" | "warning" | "ok";

export interface PreflightCheck {
  id: string;
  level: PreflightLevel;
  title: string;
  detail: string;
  /** Section de la page Projet où corriger (ancre `section-<id>`). */
  section: string | null;
}

export type DeployStepStatus = "pending" | "running" | "waiting" | "ok" | "error" | "skipped";

export interface DeployStep {
  id: string;
  title: string;
  detail: string;
  status: DeployStepStatus;
  message: string;
  log: string[];
  gate: {
    text: string;
    link: { label: string; href: string } | null;
    fields: { name: string; label: string; type: string }[];
  } | null;
  /** Résultat à ouvrir (rapport d'installation). */
  link?: { label: string; href: string; external?: boolean } | null;
  /** Étapes d'un job lancé par cette étape (HyperMetro), suivies en direct. */
  substeps: { key: string; label: string; status: string; detail: string }[] | null;
}

export interface Deployment {
  started_at: string;
  finished_at: string | null;
  status: "running" | "waiting" | "error" | "done" | "stopped";
  running: boolean;
  current: number;
  steps: DeployStep[];
}

export interface InstallReport {
  id: string;
  created: string;
  size: number;
}

export interface PreflightResult {
  ready: boolean;
  checks: PreflightCheck[];
  plan: { id: string; title: string; detail: string }[];
}

export interface ReplicationParams {
  quorum_ip: string;
  quorum_name: string;
  domain_name: string;
  remote_user: string;
  ca_cn: string;
  link: ReplicationLink;
}

/** Switchs Huawei : paire 1 (SW1/SW2, salle 1), paire 2 optionnelle (SW3/SW4, salle 2). */
export interface SwitchParams {
  user: string;
  peer_link: string;
  sw1_ip: string;
  sw2_ip: string;
  two_pairs: boolean;
  peer_link2: string;
  sw3_ip: string;
  sw4_ip: string;
  interlink: string;
}

export interface Project {
  name: string;
  bay_count: 1 | 2;
  replication: ReplicationType;
  network: NetworkVendor;
  network_params: SwitchParams & { has_password: boolean };
  common: {
    ntp: string[];
    dns: string[];
    timezone: string;
    mtu: number;
    naming_template: string;
    pool_name: string;
    pool_raid: string;
    protocols: AccessProtocol[];
    networks: Record<NetworkRole, Network>;
  };
  bays: ProjectBay[];
  replication_params: ReplicationParams;
  replication_types: Record<ReplicationType, string>;
}

/** Corps de POST /api/project. */
export interface ProjectInput {
  name: string;
  bay_count: number;
  replication: ReplicationType;
  network: NetworkVendor;
  network_params: SwitchParams & { password: string };
  common: {
    ntp: string[];
    dns: string[];
    timezone: string;
    mtu: number;
    naming_template: string;
    pool_name: string;
    pool_raid: string;
    protocols: AccessProtocol[];
    networks: Record<NetworkRole, NetworkInput & { mode: NetworkMode }>;
  };
  bays: {
    code: string;
    site: string;
    ip: string;
    user: string;
    password: string;
    family?: DeviceFamily;
    mgmt_ip_a: string;
    mgmt_ip_b: string;
    mgmt_ip_c: string;
    mgmt_ip_d: string;
    networks: Record<BayNetworkRole, NetworkInput>;
    fixed_ips: FixedIps;
  }[];
  replication_params: ReplicationParams;
}

export type StepState = "done" | "todo" | "diff" | "unknown";

export interface ProgressStep {
  key: "license" | "pool" | "ntp" | "dns" | "mgmt" | "service" | "replication" | "hosts" | "luns" | string;
  label: string;
  state: StepState;
  detail: string;
}

export interface BayProgress {
  bay: string;
  reachable: boolean;
  error?: string;
  system?: { esn: string; model: string; name: string; version: string; health_ok: boolean };
  steps: ProgressStep[];
}

export type LinkStatus = "normal" | "abnormal" | "unknown";

export interface TopoArray {
  label: string;
  ip: string;
  esn: string | null;
  name: string | null;
  model: string | null;
  version: string | null;
  mgmt_ips: string[];
  status: LinkStatus;
  error: string | null;
  pairs: { total: number; normal: number; health_ok: number } | null;
  consistency_groups: number;
}

export interface QuorumEdge {
  status: LinkStatus;
  summary: string;
  quorum_server?: { id: string; name: string; address: string; status: string };
  links?: { controller: string; port: string; status: string; up: boolean }[];
  sessions?: { local: string; remote_ip: string; remote_port: string; state: string }[];
}

export interface HyperMetroTopology {
  domain: {
    id: string;
    name: string;
    status: string;
    status_code: string;
    quorum_mode: string;
    quorum_name: string;
    description: string;
    on_remote: boolean;
    peers: { devESN: string; devId: string; devName: string }[];
  } | null;
  local: TopoArray;
  remote: TopoArray;
  quorum: {
    status: LinkStatus;
    error?: string | null;
    name: string;
    ip: string;
    host: string;
    container: string;
    state: string | null;
    health: string | null;
    started_at: string | null;
    reachable: boolean;
    listen: { ip: string; port: string }[];
    ca?: { cn: string; status: string; fingerprint: string; algorithm: string; validity: string } | null;
    cert?: { name: string; state: string; expires: string } | null;
    whitelist: string[];
    whitelist_enabled: boolean;
    sessions: { local: string; remote_ip: string; remote_port: string; state: string }[];
  };
  edges: {
    replication: {
      status: LinkStatus;
      summary: string;
      remote_devices?: { side: "local" | "remote"; name: string; esn: string; status: string; health_ok: boolean; links: string; ip_links: string; fc_links: string }[];
    };
    quorum_local: QuorumEdge;
    quorum_remote: QuorumEdge;
  };
}

export interface HrSide {
  ip: string;
  label: string;
  reachable: boolean;
  error: string | null;
  esn: string | null;
  name: string | null;
  rep_lifs: string[];
  remote_device: { id: string; name: string; healthy: boolean; link_up: boolean; links: number } | null;
}

export interface HrPair {
  id: string;
  local: string;
  remote: string;
  mode: "sync" | "async";
  period_s: number | null;
  status: string;
  normal: boolean;
  primary: boolean;
  cg: string;
  secondary_access: string;
}

export interface HyperReplicationStatus {
  primary: HrSide;
  secondary: HrSide;
  link: LinkStatus;
  pairs: HrPair[];
  cgs: { id: string; name: string; mode: "sync" | "async"; period_s: number | null; status: string; normal: boolean; pairs: number }[];
}

export interface ProjectArchive {
  id: string;
  name?: string;
  saved_at?: string;
  replication?: ReplicationType;
  bays?: string[];
  hosts?: number;
  lun_groups?: number;
  includes_secrets?: boolean;
  error?: string;
}

export interface ProjectSwitchResult {
  archived: string;
  missing_passwords?: string[];
  project: Project;
}

// ---------------------------------------------------------------------
// Matériel (GET /api/hardware/layout)
// ---------------------------------------------------------------------
export interface DiskSlot {
  id: string;
  element_id: string;
  enclosure: number;
  slot: number;
  used: boolean;
  pool_name: string | null;
  health_ok: boolean;
  model: string | null;
  capacity_bytes: number | null;
  serial: string | null;
}

export type PortShape = "rj45" | "sfp";
export type PortRole = "management" | "iscsi" | "nfs" | "cifs" | "nfs+cifs" | "replication" | "fc" | "service" | "maintenance";

export interface PortLif {
  name: string;
  ip: string | null;
  role: PortRole;
  /** false pour les LIF système (management, maintenance). */
  deletable: boolean;
}

export interface Port {
  id: string;
  element_id?: string;
  controller?: string;
  enclosure?: number;
  iom?: number | null;
  port?: number | null;
  kind?: "iom" | "onboard" | "mgmt";
  name: string;
  location?: string;
  mac?: string;
  protocol?: "eth" | "fc";
  shape?: PortShape;
  speed_label?: string;
  role?: PortRole | null;
  ip?: string | null;
  lif_name?: string | null;
  /** Toutes les LIF portées par ce port (vide pour FC ou port libre). */
  lifs?: PortLif[];
  link_up: boolean;
  assignable: boolean;
}

export interface IomCard {
  name: string;
  model: string | null;
  board_type: string;
  barcode: string;
  description: string;
  health_ok: boolean;
  label: string;
  port_count: number | null;
  medium: string | null;
  speed: string | null;
  proto: string | null;
}

export interface IomSlot {
  slot: number;
  card: IomCard | null;
  ports: Port[];
}

export interface Controller {
  id: string;
  description: string;
  health_ok: boolean;
  bbu: { health_ok: boolean } | null;
  mgmt: Port | null;
  maintenance: { name: string; link_up: boolean; assignable: boolean; shape: PortShape } | null;
  onboard: Port[];
  slots: IomSlot[];
}

export interface Chassis {
  esn: string;
  name: string;
  model: string;
  layout: string;
  controllers: Controller[];
  psus: { name: string; model: string; health_ok: boolean }[];
}

export interface HardwareLayout {
  model: string | null;
  front: DiskSlot[];
  rear: Port[];
  chassis: Chassis;
}

// ---------------------------------------------------------------------
// Configuration de base (GET /api/config/status)
// ---------------------------------------------------------------------
export interface LicenseFeature {
  id: string;
  name: string;
  enabled: boolean;
  valid: boolean;
  expires: string;
}

export interface ConfigStatus {
  system: { esn: string; model: string; name: string; version: string };
  license: {
    esn: string;
    staged: boolean;
    active: { created: string; serial: string; features: LicenseFeature[] } | null;
    candidates: { name: string; path: string }[];
  };
  pool: {
    disks: { total: number; free: number; by_type: { label: string; total: number; free: number }[] };
    pools: { id: string; name: string; raid: string; total_tb: number; free_tb: number; used_pct: string; health_ok: boolean; online: boolean }[];
    raid_choices: { value: string; label: string }[];
  };
  ntp: { enabled: boolean; servers: string[]; sync_period: string };
  dns: { servers: string[] };
}

// ---------------------------------------------------------------------
// Attribution des LIF (GET /api/pools, /api/naming ; POST /api/hardware/assign)
// ---------------------------------------------------------------------
export interface PoolSummary {
  range: string;
  allocated: number;
  total: number;
  netmask: string | null;
  /** Réseau en adresses imposées : IP prises dans les listes du projet. */
  fixed?: boolean;
}
export type PoolsSummary = Partial<Record<string, PoolSummary>>;

export interface Naming {
  site: string;
  bay: string;
  template: string;
}

export const ASSIGNABLE_ROLES = ["iscsi", "nfs", "cifs", "replication"] as const;
export type AssignRole = (typeof ASSIGNABLE_ROLES)[number] | "management";

export interface AssignInput {
  bay: string;
  role: AssignRole;
  controller: string;
  iom: number | null;
  port: number | null;
  name: string;
  mask: string;
  gateway: string | null;
  mtu: number;
  /** IP imposée (dans la plage) ; absente = première IP libre. */
  ip?: string;
  /** Sous-réseau voulu (1, ou 2 = FT2) ; absent = selon l'IP (sinon le premier). */
  subnet?: number;
}

// ---------------------------------------------------------------------
// Hosts (GET/POST /api/hosts, POST /api/hosts/apply)
// ---------------------------------------------------------------------
export type InitiatorKind = "iscsi" | "fc";

export interface HostDecl {
  name: string;
  os: string;
  access_mode: string;
  group: string;
  initiators: { kind: InitiatorKind; id: string }[];
  bays: string[];
  preferred_bay: string;
}

export type ApplyState = "done" | "partial" | "todo";
export type InitiatorState = "ok" | "free" | "absent" | "other";

export interface HostStatus {
  name: string;
  exists: boolean;
  id: string | null;
  mismatch: string[];
  initiators: { kind: InitiatorKind; id: string; state: InitiatorState; owner: string; online: boolean }[];
  state: ApplyState;
  conflict: boolean;
}

export interface HostsResponse {
  hosts: HostDecl[];
  replication: ReplicationType;
  bays: { id: string; code: string }[];
  os_types: [string, string][];
  access_modes: [string, string][];
  status?: {
    hosts: HostStatus[];
    other_hosts: { id: string; name: string; os: string }[];
    free_initiators: { kind: InitiatorKind; id: string; online: boolean }[];
  };
  status_error?: string;
}

export interface ApplyLog {
  actions: string[];
  errors: string[];
  needs_pause?: boolean;
}

export interface HostsApplyResponse {
  bay: string;
  results: ({ name: string } & ApplyLog)[];
}

// ---------------------------------------------------------------------
// LUN (GET/POST /api/luns, POST /api/luns/apply)
// ---------------------------------------------------------------------
export type RepMode = "" | "sync" | "async";

export interface LunGroupDecl {
  name: string;
  host_group: string;
  hypermetro: boolean;
  rep_mode: RepMode;
  rpo_s: number | null;
  map_secondary: boolean;
  consistency_group: string;
  bays: string[];
  luns: { name: string; size_gib: number }[];
}

export interface LunPair {
  kind: "HM" | "HR";
  id: string;
  status: string;
  normal: boolean;
  cg: string;
  mode?: "sync" | "async";
  mode_ok?: boolean;
  primary?: boolean;
  period_s?: number | null;
}

export interface LunGroupStatus {
  name: string;
  group_exists: boolean;
  luns: { name: string; size_gib: number; exists: boolean; real_gib: number | null; size_ok: boolean; in_group: boolean; wwn: string; pair: LunPair | null }[];
  host_group: string;
  host_group_exists: boolean;
  mapped: boolean;
  map_required: boolean;
  role: string;
  consistency_group: { name: string; exists: boolean; status: string | null; normal: boolean; pairs_in: number } | null;
  state: ApplyState;
}

export interface LunsResponse {
  lun_groups: LunGroupDecl[];
  replication: ReplicationType;
  bays: { id: string; code: string }[];
  host_groups: string[];
  status?: {
    groups: LunGroupStatus[];
    pools: { id: string; name: string; free_gib: number | null }[];
    other_luns: { name: string; size_gib: number | null; id: string }[];
    host_groups?: string[];
  };
  status_error?: string;
}

export interface LunsApplyResponse {
  results: { name: string; bays: Record<string, ApplyLog> }[];
}

// ---------------------------------------------------------------------
// Sauvegarde, restauration, nettoyage, retour usine (/api/bay-ops/*)
// ---------------------------------------------------------------------
export interface BackupSummary {
  id: string;
  error?: string;
  captured_at: string;
  esn: string;
  model: string;
  version: string;
  code: string | null;
  mgmt: Record<string, string>;
  license: boolean;
  pool: string | null;
  lifs: number;
  hosts: number;
  lun_groups: number;
  luns: number;
  remote_devices: number;
  hypermetro_domain: string | null;
}

export interface BackupsResponse {
  esn: string | null;
  backups: BackupSummary[];
  all: BackupSummary[];
}

export type JobStepStatus = "pending" | "running" | "ok" | "todo" | "warn" | "error";

export interface JobStep {
  key: string;
  label: string;
  status: JobStepStatus;
  detail: string;
  log: string[];
  /** Étapes d'un job lancé par cette étape (restauration, workflow de réplication). */
  substeps?: JobStep[];
}

export type BayJobKind = "restore" | "cleanup" | "factory_reset";

export interface BayJob {
  kind: BayJobKind;
  bay: string;
  running: boolean;
  dry_run: boolean;
  started_at: string | null;
  finished_at: string | null;
  options: Record<string, unknown>;
  steps: JobStep[];
  result: Record<string, unknown> | null;
  from_file?: boolean;
}

export interface RestoreInput {
  backup_id: string;
  remote_password: string;
  replacement: boolean;
}

export interface CleanupInput {
  delete_pool: boolean;
  confirm_esn: string;
}

export interface FactoryResetInput {
  ibmc_user: string;
  ibmc_password: string;
  auto_restore: boolean;
  remote_password: string;
  confirm_esn: string;
  resume?: boolean;
}

// ---------------------------------------------------------------------
// HyperMetro / HyperReplication / quorum (/api/hypermetro, /api/hyperreplication, /api/quorum)
// ---------------------------------------------------------------------
export type ReplicationJobKind = "hypermetro" | "hyperreplication" | "quorum";

export interface ReplicationJob {
  kind: ReplicationJobKind;
  running: boolean;
  dry_run: boolean;
  started_at: string | null;
  finished_at: string | null;
  params: Record<string, string>;
  steps: JobStep[];
  from_file?: boolean;
}

export interface QuorumHostConfig {
  quorum_mode: "local" | "ssh";
  quorum_ssh_host: string;
  quorum_ssh_port: string;
  quorum_ssh_user: string;
  quorum_dir: string;
  quorum_sudo: "0" | "1";
  has_quorum_ssh_password: boolean;
  has_quorum_ssh_key: boolean;
}

export interface QuorumHostInput {
  quorum_mode: "local" | "ssh";
  quorum_ssh_host: string;
  quorum_ssh_port: string;
  quorum_ssh_user: string;
  quorum_dir: string;
  quorum_sudo: boolean;
  quorum_ssh_password?: string;
  quorum_ssh_key?: string;
  clear_quorum_ssh_password?: boolean;
  clear_quorum_ssh_key?: boolean;
}

export interface QuorumTest {
  host: string;
  docker?: string;
  container?: string;
  state?: string | null;
  health?: string | null;
  error?: string;
}

export interface ReplicationRunInput {
  local_bay: string;
  remote_bay: string;
  remote_user: string;
  remote_password: string;
  domain_name?: string;
  quorum_ip?: string;
  quorum_name?: string;
  ca_cn?: string;
}

// ---------------------------------------------------------------------
// Inspection de mise en service (app/inspection.py)
// ---------------------------------------------------------------------
export type InspectStatus = "PASS" | "NOTPASS" | "WARNING" | "NOCHECK" | "NOSUPPORT" | "DISABLED";

export interface InspectionSummary {
  id: string;
  started: string;
  ended: string;
  device: { host: string; model: string; serial: string; version: string; hotpatch: string; full_version: string; system_name: string };
  peers: string[];
  pass_rate: number;
  passed: boolean;
  finish: { requested: boolean; sent: boolean; success: boolean; detail: string };
  counts: Record<InspectStatus, number>;
  blocking: { id: string; status: InspectStatus; message: string }[];
  warnings: { id: string; message: string }[];
}

export interface InspectionState {
  bay: string;
  running: boolean;
  finish_requested?: boolean;
  peers?: string[];
  available_peers: string[];
  started_at?: string | null;
  finished_at?: string | null;
  progress: { done: number; total: number; item: string } | null;
  result: InspectionSummary | null;
  error: string | null;
}

// --- Switch réseau Huawei (NETCONF) : inventaire pour la vue physique ---
export interface SwitchPortVlan {
  vlan: string;
  tag_mode: string;
  access_type: string;
}
export type SwitchPortKind = "sfp28" | "qsfp28" | "mgmt";
export interface SwitchPort {
  name: string;
  type: string;
  kind: SwitchPortKind;
  index: number | null;
  admin_status: string;
  oper_status: string | null;
  physical_status: string | null;
  mtu: string | null;
  bandwidth: string | null;
  vlans: SwitchPortVlan[];
}
export interface SwitchVlanMember {
  interface: string;
  access_type: string | null;
  tag_mode: string | null;
}
export interface SwitchVlan {
  id: string;
  description: string | null;
  type: string | null;
  member_ports: SwitchVlanMember[];
}
export interface SwitchSystem {
  model?: string;
  board_type?: string;
  os_version?: string;
  esn?: string;
  vendor?: string;
  running_state?: string;
  role?: string;
  fans?: number;
  power_supplies?: number;
}
export interface SwitchInventory {
  system: SwitchSystem;
  modules: SwitchModules;
  ports: SwitchPort[];
  vlans: SwitchVlan[];
}

export interface SwitchPsuBay { slot: number | null; present: boolean; state: string | null; model?: string | null; }
export interface SwitchFanBay { slot: number | null; present: boolean; state: string | null; }
export interface SwitchModules { power_supplies: SwitchPsuBay[]; fans: SwitchFanBay[]; }

/** Voisin LLDP d'un port du switch : équipement/port distant câblé dessus. */
export interface SwitchLldpNeighbor {
  chassis_id: string | null;
  port_id: string | null;
  port_id_subtype: string | null;
  port_description: string | null;
  system_name: string | null;
  mgmt_address: string | null;
}
export type SwitchLldp = Record<string, SwitchLldpNeighbor>;

/** Table d'adresses MAC (FDB) : port local → MAC apprises (corrélation sans LLDP). */
export type SwitchMacTable = Record<string, string[]>;

// --- M-LAG / peer-link ---
export interface SwitchDfsGroup { group_id: string; priority: string | null; }
export interface SwitchEthTrunk { name: string; admin_status: string; oper_status: string | null; }
export interface SwitchMlag { dfs_groups: SwitchDfsGroup[]; eth_trunks: SwitchEthTrunk[]; peer_link_ports: string[]; }

/** Catalogue de VLANs déclarés au niveau projet (page d'accueil), VID + nom. */
export interface DeclaredVlan { vid: number; name: string; }

/** Entrée du registre des switches (sans mot de passe), pour l'onglet Switchs. */
export interface SwitchListItem { id: string; host: string; label: string; }
