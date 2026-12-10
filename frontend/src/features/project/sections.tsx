import { useState } from "react";
import { KeyRound } from "lucide-react";
import {
  ACCESS_PROTOCOLS,
  BAY_NETWORK_ROLES,
  CONTROLLERS,
  NETWORK_ROLES,
  SUBNET2_ROLES,
  type AccessProtocol,
  type BayNetworkRole,
  type NetworkInput,
  type NetworkMode,
  type ReplicationLink,
  type ReplicationType,
} from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Segmented } from "@/components/ui/segmented";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";
import type { Draft } from "./draft";
import { namingPreview, networkRelevant } from "./draft";
import { NetworkChoice } from "./NewProjectDialog";
import { Field } from "./Field";
import { Section } from "./Section";

export type Update = (change: (draft: Draft) => void) => void;
interface SectionProps {
  draft: Draft;
  update: Update;
}

export function SiteSection({ draft, update, backupFamily = false }: SectionProps & { backupFamily?: boolean }) {
  const t = useT();
  const single = draft.bay_count < 2;
  const hint = backupFamily ? t.replication.hint.backup : single ? t.replication.hint.single : t.replication.hint[draft.replication];
  return (
    <Section id="site" title={t.project.site.title}>
      <div className="grid gap-5 md:grid-cols-3">
        <Field
          label={t.project.site.name}
          placeholder={t.project.site.namePlaceholder}
          value={draft.name}
          onChange={(e) => update((d) => void (d.name = e.target.value))}
        />
        <div className="flex flex-col gap-1.5">
          <Label>{t.project.site.bayCount}</Label>
          <Segmented
            ariaLabel={t.project.site.bayCount}
            value={String(draft.bay_count) as "1" | "2"}
            onChange={(v) =>
              update((d) => {
                d.bay_count = Number(v);
                if (d.bay_count < 2) d.replication = "none";
              })
            }
            options={[
              { value: "1", label: t.project.site.bays.one },
              { value: "2", label: t.project.site.bays.two },
            ]}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label>{t.project.site.replication}</Label>
          <Segmented<ReplicationType>
            ariaLabel={t.project.site.replication}
            value={draft.replication}
            onChange={(v) => update((d) => void (d.replication = v))}
            options={[
              { value: "none", label: t.replication.none },
              { value: "hypermetro", label: t.replication.hypermetro, disabled: single || backupFamily },
              { value: "hyperreplication", label: t.replication.hyperreplication, disabled: single },
            ]}
          />
          <p className="text-xs text-muted-foreground">{hint}</p>
        </div>
        <NetworkChoice value={draft.network} onChange={(v) => update((d) => void (d.network = v))} />
      </div>
    </Section>
  );
}

export function BaysSection({ draft, update, hasPassword }: SectionProps & { hasPassword: boolean[] }) {
  const t = useT();
  const mgmtFixed = draft.common.networks.management.mode === "fixed";
  return (
    <Section id="bays" title={t.project.bays.title} description={t.project.bays.hint} delay={0.04}>
      <div className="grid gap-4 md:grid-cols-2">
        {draft.bays.map((bay, i) => {
          const off = i >= draft.bay_count;
          const set = (field: "code" | "site" | "ip" | "user" | "password" | "mgmt_ip_a" | "mgmt_ip_b" | "mgmt_ip_c" | "mgmt_ip_d") => (e: React.ChangeEvent<HTMLInputElement>) =>
            update((d) => {
              const target = d.bays[i];
              if (target) target[field] = e.target.value;
            });
          return (
            <fieldset
              key={i}
              disabled={off}
              className={cn("rounded-lg border bg-muted/30 p-4 transition-opacity", off && "opacity-45")}
            >
              <legend className="flex items-center gap-2 px-1 text-[13px] font-semibold">
                {fmt(t.project.bays.bay, { n: i + 1 })}
                <Badge variant="secondary">{bay.family === "oceanprotect" ? "OceanProtect" : "Dorado"}</Badge>
                {off && <Badge variant="outline">{t.project.bays.inactive}</Badge>}
              </legend>
              <div className="grid grid-cols-2 gap-3">
                <Field label={t.project.bays.code} value={bay.code} onChange={set("code")} />
                <Field label={t.project.bays.site} value={bay.site} onChange={set("site")} />
                <Field label={t.project.bays.ip} value={bay.ip} onChange={set("ip")} mono inputMode="decimal" className="col-span-2" />
                <Field
                  label={t.project.bays.mgmtA}
                  value={bay.mgmt_ip_a}
                  onChange={set("mgmt_ip_a")}
                  placeholder={mgmtFixed ? t.project.bays.mgmtRequired : t.project.bays.mgmtAuto}
                  mono
                  inputMode="decimal"
                />
                <Field
                  label={t.project.bays.mgmtB}
                  value={bay.mgmt_ip_b}
                  onChange={set("mgmt_ip_b")}
                  placeholder={mgmtFixed ? t.project.bays.mgmtRequired : t.project.bays.mgmtAuto}
                  mono
                  inputMode="decimal"
                />
                {(["c", "d"] as const).map((c) => (
                  <Field
                    key={c}
                    label={fmt(t.project.bays.mgmtCD, { ctrl: c.toUpperCase() })}
                    value={bay[`mgmt_ip_${c}`]}
                    onChange={set(`mgmt_ip_${c}`)}
                    placeholder={t.project.bays.mgmtCDHint}
                    mono
                    inputMode="decimal"
                  />
                ))}
                <p className="col-span-2 -mt-1 text-xs text-muted-foreground">{t.project.bays.mgmtHint}</p>
                <Field label={t.project.bays.user} value={bay.user} onChange={set("user")} autoComplete="off" />
                <Field
                  label={
                    <span className="flex items-center gap-1">
                      <KeyRound className="size-3" />
                      {t.project.bays.password}
                    </span>
                  }
                  type="password"
                  autoComplete="new-password"
                  placeholder={hasPassword[i] ? t.project.bays.passwordKept : t.project.bays.passwordRequired}
                  value={bay.password}
                  onChange={set("password")}
                />
              </div>
            </fieldset>
          );
        })}
      </div>
    </Section>
  );
}

/** Fuseaux proposés : liste IANA du navigateur, Europe/Paris en tête (défaut du projet). */
const DEFAULT_TIMEZONE = "Europe/Paris";
function timezones(current: string): string[] {
  let all: string[] = [];
  try {
    all = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? [];
  } catch {
    all = [];
  }
  const rest = [...new Set([...all, "UTC", current])].filter((z) => z && z !== DEFAULT_TIMEZONE).sort();
  return [DEFAULT_TIMEZONE, ...rest];
}

/** Niveaux RAID proposés pour le pool (cf app/base_config.py RAID_CHOICES). */
const POOL_RAIDS = ["2", "5", "11"];

export function CommonSection({ draft, update }: SectionProps) {
  const t = useT();
  const list = (key: "ntp" | "dns", i: number) => (e: React.ChangeEvent<HTMLInputElement>) =>
    update((d) => void (d.common[key][i] = e.target.value));
  return (
    <Section id="common" title={t.project.common.title} delay={0.08}>
      <div className="grid gap-5 md:grid-cols-3">
        <ProtocolsField draft={draft} update={update} />
        <div className="flex flex-col gap-2">
          <Label>{t.project.common.ntp}</Label>
          {draft.common.ntp.map((v, i) => (
            <Input key={i} value={v} onChange={list("ntp", i)} className="font-mono text-[13px]" placeholder={i === 0 ? "10.0.0.1" : ""} inputMode="decimal" />
          ))}
        </div>
        <div className="flex flex-col gap-2">
          <Label>{t.project.common.dns}</Label>
          {draft.common.dns.map((v, i) => (
            <Input key={i} value={v} onChange={list("dns", i)} className="font-mono text-[13px]" placeholder={i === 0 ? "10.0.0.53" : ""} inputMode="decimal" />
          ))}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="common-tz">{t.project.common.timezone}</Label>
          <Select id="common-tz" className="max-w-64" value={draft.common.timezone} onChange={(e) => update((d) => void (d.common.timezone = e.target.value))}>
            {timezones(draft.common.timezone).map((z) => (
              <option key={z} value={z}>
                {z}
              </option>
            ))}
          </Select>
          <p className="text-xs text-muted-foreground">{t.project.common.timezoneHint}</p>
        </div>
        <Field
          label={t.project.common.mtu}
          hint={t.project.common.mtuHint}
          type="number"
          min={1280}
          max={9000}
          className="max-w-56"
          value={draft.common.mtu}
          onChange={(e) => update((d) => void (d.common.mtu = Number(e.target.value)))}
        />
        <Field
          label={t.project.common.poolName}
          hint={t.project.common.poolHint}
          value={draft.common.pool_name}
          onChange={(e) => update((d) => void (d.common.pool_name = e.target.value))}
          mono
          maxLength={31}
        />
        <div className="flex flex-col gap-1.5 md:col-span-2">
          <Label>{t.project.common.poolRaid}</Label>
          <Segmented<string>
            ariaLabel={t.project.common.poolRaid}
            value={draft.common.pool_raid}
            onChange={(v) => update((d) => void (d.common.pool_raid = v))}
            options={POOL_RAIDS.map((v) => ({ value: v, label: (t.config.pool.raidLabels as Record<string, string>)[v] ?? v }))}
            className="max-w-md"
          />
        </div>
      </div>
    </Section>
  );
}

const PROTOCOL_LABEL: Record<AccessProtocol, string> = { iscsi: "iSCSI", nfs: "NFS", cifs: "CIFS", fc: "FC" };

/** Protocoles d'accès des hosts : pilotent les réseaux demandés et les étapes du déroulé. */
function ProtocolsField({ draft, update }: SectionProps) {
  const t = useT();
  const c = t.project.common;
  const toggle = (proto: AccessProtocol, on: boolean) =>
    update((d) => {
      const set = new Set(d.common.protocols);
      if (on) set.add(proto);
      else set.delete(proto);
      d.common.protocols = ACCESS_PROTOCOLS.filter((x) => set.has(x));
    });
  return (
    <div className="flex flex-col gap-2 md:col-span-3">
      <Label>{c.protocols}</Label>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        {ACCESS_PROTOCOLS.map((proto) => (
          <label key={proto} className="flex cursor-pointer items-center gap-2 text-sm">
            <Checkbox
              checked={draft.common.protocols.includes(proto)}
              onCheckedChange={(v) => toggle(proto, v === true)}
            />
            {PROTOCOL_LABEL[proto]}
          </label>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">
        {draft.common.protocols.length ? (draft.common.protocols.includes("fc") ? c.protocolsFc : c.protocolsHint) : c.protocolsNone}
      </p>
    </div>
  );
}

type Usage = Record<string, { allocated: number; total: number; netmask: string | null } | undefined>;

type NetField = Exclude<keyof NetworkInput, "ft2">;
const emptyNet = (): NetworkInput => ({ range: "", gateway: "", vlan: "" });

interface NetRowProps {
  label: string;
  sub?: boolean;
  net: NetworkInput;
  set: (field: NetField, value: string) => void;
  usage?: Usage[string];
  vlans: boolean;
  mgmt: boolean;
  cols: string;
  rangePlaceholder: string;
  vlanPlaceholder?: string;
}

function NetRow({ label, sub, net, set, usage: u, vlans, mgmt, cols, rangePlaceholder, vlanPlaceholder }: NetRowProps) {
  const t = useT();
  const pct = u && u.total ? (100 * u.allocated) / u.total : 0;
  return (
    <div className={cn("grid grid-cols-2 items-center gap-2 rounded-lg border bg-muted/30 p-3 md:gap-3 md:border-0 md:bg-transparent md:p-1", cols)}>
      <span className={cn("col-span-2 font-mono text-[13px] md:col-span-1", sub ? "pl-3 text-muted-foreground" : "font-medium")}>{label}</span>
      <Input
        aria-label={`${label} · ${t.project.networks.range}`}
        className="col-span-2 font-mono text-[13px] md:col-span-1"
        placeholder={rangePlaceholder}
        value={net.range}
        onChange={(e) => set("range", e.target.value)}
      />
      <Input
        aria-label={`${label} · ${t.project.networks.gateway}`}
        className="font-mono text-[13px]"
        placeholder={t.project.networks.gateway}
        value={net.gateway}
        onChange={(e) => set("gateway", e.target.value)}
      />
      {vlans &&
        (mgmt ? (
          <span className="text-xs text-muted-foreground" title={t.project.networks.vlanMgmt}>–</span>
        ) : (
          <Input
            aria-label={`${label} · VLAN`}
            className="font-mono text-[13px]"
            placeholder={vlanPlaceholder ?? "VLAN"}
            inputMode="numeric"
            value={net.vlan}
            onChange={(e) => set("vlan", e.target.value.replace(/\D/g, "").slice(0, 4))}
          />
        ))}
      <span className="font-mono text-xs text-muted-foreground">{u?.netmask ?? "–"}</span>
      <div className="col-span-2 flex items-center gap-2 md:col-span-1 md:justify-end">
        {u && u.total ? (
          <>
            <div className="h-1 flex-1 overflow-hidden rounded-full bg-muted md:hidden">
              <div className="h-full bg-primary" style={{ width: `${pct}%` }} />
            </div>
            <span className="text-xs tabular-nums text-muted-foreground">
              {u.allocated} / {u.total}
            </span>
          </>
        ) : (
          <span className="text-xs text-muted-foreground">–</span>
        )}
      </div>
    </div>
  );
}

export function NetworksSection({ draft, update, usage }: SectionProps & { usage: Usage }) {
  const t = useT();
  const n = t.project.networks;
  // Switchs Huawei : VLAN où le déroulé met les ports Dorado de chaque réseau.
  const vlans = draft.network === "huawei";
  const cols = vlans ? "md:grid-cols-[8rem_1fr_11rem_5rem_8rem_6rem]" : "md:grid-cols-[8rem_1fr_11rem_8rem_6rem]";
  const bays = draft.bays.slice(0, draft.bay_count);
  // Plage par baie (salles / sites sur des sous-réseaux différents) : ouverte si déjà renseignée.
  const [perBay, setPerBay] = useState<Partial<Record<BayNetworkRole, boolean>>>(() =>
    Object.fromEntries(BAY_NETWORK_ROLES.map((r) => [r, bays.some((b) => b.networks[r].range)])),
  );
  const togglePerBay = (role: BayNetworkRole, on: boolean) => {
    setPerBay((p) => ({ ...p, [role]: on }));
    if (!on)
      update((d) =>
        d.bays.forEach((b) => void (b.networks[role] = SUBNET2_ROLES.includes(role) ? { ...emptyNet(), ft2: emptyNet() } : emptyNet())),
      );
  };
  // 2e sous-réseau (FT2, deuxième fault domain) : ouvert si déjà renseigné.
  const [ft2, setFt2] = useState<Partial<Record<string, boolean>>>(() =>
    Object.fromEntries(
      SUBNET2_ROLES.map((r) => [
        r,
        Boolean(draft.common.networks[r as BayNetworkRole].ft2?.range) || bays.some((b) => b.networks[r as BayNetworkRole].ft2?.range),
      ]),
    ),
  );
  const toggleFt2 = (role: BayNetworkRole, on: boolean) => {
    setFt2((p) => ({ ...p, [role]: on }));
    if (!on)
      update((d) => {
        d.common.networks[role].ft2 = emptyNet();
        d.bays.forEach((b) => void (b.networks[role].ft2 = emptyNet()));
      });
  };
  return (
    <Section id="networks" title={n.title} description={n.hint + (vlans ? ` ${n.vlanHint}` : "")} delay={0.12}>
      <div className={cn("hidden gap-3 px-1 pb-2 text-xs font-medium text-muted-foreground md:grid", cols)}>
        <span>{n.role}</span>
        <span>{n.range}</span>
        <span>{n.gateway}</span>
        {vlans && <span>VLAN</span>}
        <span>{n.netmask}</span>
        <span className="text-right">{n.allocated}</span>
      </div>
      <div className="flex flex-col gap-3 md:gap-2">
        {NETWORK_ROLES.filter((role) => networkRelevant(draft, role) || draft.common.networks[role].range).map((role) => {
          const bayRole = (BAY_NETWORK_ROLES as readonly string[]).includes(role) ? (role as BayNetworkRole) : null;
          const split = bayRole !== null && bays.length > 1 && Boolean(perBay[bayRole]);
          const fixed = draft.common.networks[role].mode === "fixed";
          const withFt2 = bayRole !== null && SUBNET2_ROLES.includes(role) && Boolean(ft2[role]);
          return (
            <div key={role} className="flex flex-col gap-2 md:gap-1">
              <NetRow
                label={role}
                net={draft.common.networks[role]}
                set={(field, value) => update((d) => void (d.common.networks[role][field] = value))}
                usage={usage[role]}
                vlans={vlans}
                mgmt={role === "management"}
                cols={cols}
                rangePlaceholder={fixed ? n.subnet : split ? n.commonUnused : n.undefined}
              />
              {withFt2 && (
                <NetRow
                  sub
                  label="↳ FT2"
                  net={draft.common.networks[role].ft2 ?? emptyNet()}
                  set={(field, value) => update((d) => void ((d.common.networks[role].ft2 ??= emptyNet())[field] = value))}
                  usage={usage[`${role}#2`]}
                  vlans={vlans}
                  mgmt={false}
                  cols={cols}
                  rangePlaceholder={fixed ? n.subnet2 : split ? n.commonUnused : n.undefined}
                  vlanPlaceholder={draft.common.networks[role].vlan || "VLAN"}
                />
              )}
              <div className="flex flex-wrap items-center gap-x-5 gap-y-2 px-1 md:pl-[8.75rem]">
                <Segmented<NetworkMode>
                  ariaLabel={`${role} · ${n.mode}`}
                  className="w-auto min-w-64 max-w-sm"
                  value={draft.common.networks[role].mode}
                  onChange={(v) => update((d) => void (d.common.networks[role].mode = v))}
                  options={[
                    { value: "range", label: n.modeRange },
                    { value: "fixed", label: n.modeFixed },
                  ]}
                />
                {bayRole && bays.length > 1 && (
                  <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
                    <Checkbox checked={split} onCheckedChange={(v) => togglePerBay(bayRole, v === true)} />
                    {n.perBay}
                  </label>
                )}
                {bayRole && SUBNET2_ROLES.includes(role) && (
                  <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground" title={n.ft2Hint}>
                    <Checkbox checked={withFt2} onCheckedChange={(v) => toggleFt2(bayRole, v === true)} />
                    {n.ft2}
                  </label>
                )}
              </div>
              {withFt2 && <p className="px-1 text-xs text-muted-foreground md:pl-[8.75rem]">{n.ft2Hint}</p>}
              {fixed && (
                <p className="px-1 text-xs text-muted-foreground md:pl-[8.75rem]">
                  {role === "management" ? n.fixedMgmtHint : n.fixedHint}
                </p>
              )}
              {split &&
                bays.map((b, i) => (
                  <div key={i} className="contents">
                    <NetRow
                      sub
                      label={`↳ ${b.code || `#${i + 1}`}`}
                      net={b.networks[bayRole]}
                      set={(field, value) => update((d) => void (d.bays[i]!.networks[bayRole][field] = value))}
                      usage={usage[`${bayRole}@baie${i + 1}`]}
                      vlans={vlans}
                      mgmt={false}
                      cols={cols}
                      rangePlaceholder={n.useCommon}
                      vlanPlaceholder={draft.common.networks[role].vlan || "VLAN"}
                    />
                    {withFt2 && (
                      <NetRow
                        sub
                        label={`↳ ${b.code || `#${i + 1}`} FT2`}
                        net={b.networks[bayRole].ft2 ?? emptyNet()}
                        set={(field, value) => update((d) => void ((d.bays[i]!.networks[bayRole].ft2 ??= emptyNet())[field] = value))}
                        usage={usage[`${bayRole}#2@baie${i + 1}`]}
                        vlans={vlans}
                        mgmt={false}
                        cols={cols}
                        rangePlaceholder={n.useCommonFt2}
                        vlanPlaceholder={draft.common.networks[role].ft2?.vlan || draft.common.networks[role].vlan || "VLAN"}
                      />
                    )}
                  </div>
                ))}
              {fixed &&
                bayRole &&
                bays.map((b, i) => (
                  <div key={`fixed-${i}`} className="grid items-start gap-2 px-1 md:grid-cols-[8rem_1fr] md:gap-3">
                    <span className="pl-3 pt-2 font-mono text-[13px] text-muted-foreground">↳ {b.code || `#${i + 1}`}</span>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {CONTROLLERS.map((c) => (
                        <Input
                          key={c}
                          aria-label={`${role} · ${b.code} · ${fmt(n.ctrlIps, { ctrl: c })}`}
                          className="font-mono text-[13px]"
                          inputMode="decimal"
                          placeholder={fmt(c === "C" || c === "D" ? n.ctrlIpsOpt : n.ctrlIps, { ctrl: c })}
                          value={b.fixed_ips[bayRole][c].join(", ")}
                          onChange={(e) =>
                            update((d) => void (d.bays[i]!.fixed_ips[bayRole][c] = e.target.value.split(/[\s,;]+/)))
                          }
                        />
                      ))}
                    </div>
                  </div>
                ))}
            </div>
          );
        })}
      </div>
    </Section>
  );
}

export function NamingSection({ draft, update }: SectionProps) {
  const t = useT();
  const preview = namingPreview(draft);
  return (
    <Section id="naming" title={t.project.naming.title} description={t.project.naming.hint} delay={0.16}>
      <Input
        aria-label={t.project.naming.title}
        className="font-mono text-[13px]"
        value={draft.common.naming_template}
        onChange={(e) => update((d) => void (d.common.naming_template = e.target.value))}
      />
      <div className="mt-4 overflow-hidden rounded-lg border">
        <div className="border-b bg-muted/40 px-3 py-1.5 text-xs font-medium text-muted-foreground">{t.project.naming.preview}</div>
        <ul className="divide-y">
          {preview.map((s, i) => (
            <li key={i} className="flex flex-col gap-0.5 px-3 py-2 sm:flex-row sm:items-center sm:gap-3">
              <span className="w-56 shrink-0 text-xs text-muted-foreground">
                {s.bay} · {s.description}
              </span>
              <span className="font-mono text-[13px] font-medium [overflow-wrap:anywhere]">{s.name}</span>
            </li>
          ))}
        </ul>
      </div>
    </Section>
  );
}

export function ReplicationSection({ draft, update }: SectionProps) {
  const t = useT();
  const hm = draft.replication === "hypermetro";
  const p = t.project.replicationParams;
  const set = (key: Exclude<keyof Draft["replication_params"], "link">) => (e: React.ChangeEvent<HTMLInputElement>) =>
    update((d) => void (d.replication_params[key] = e.target.value));
  return (
    <Section id="replication" title={p.title} description={p.hint} delay={0.2}>
      <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3">
        <div className="flex flex-col gap-1.5 sm:col-span-2 md:col-span-3">
          <Label>{p.link}</Label>
          <Segmented<ReplicationLink>
            ariaLabel={p.link}
            value={draft.replication_params.link}
            onChange={(v) => update((d) => void (d.replication_params.link = v))}
            options={[
              { value: "ip", label: p.linkIp },
              { value: "fc", label: p.linkFc },
            ]}
            className="max-w-md"
          />
          <p className="text-xs text-muted-foreground">{draft.replication_params.link === "fc" ? p.linkFcHint : p.linkIpHint}</p>
        </div>
        <Field label={p.remoteUser} value={draft.replication_params.remote_user} onChange={set("remote_user")} />
        {hm && (
          <>
            <Field label={p.domainName} value={draft.replication_params.domain_name} onChange={set("domain_name")} />
            <Field label={p.quorumIp} value={draft.replication_params.quorum_ip} onChange={set("quorum_ip")} mono inputMode="decimal" />
            <Field label={p.quorumName} value={draft.replication_params.quorum_name} onChange={set("quorum_name")} />
            <Field label={p.caCn} value={draft.replication_params.ca_cn} onChange={set("ca_cn")} />
          </>
        )}
      </div>
    </Section>
  );
}

/** Switchs Huawei : compte créé à l'amorçage console, paire M-LAG de chaque salle
 *  (deux paires avec deux baies) et lien inter-salles. */
export function SwitchesSection({ draft, update, hasPassword }: SectionProps & { hasPassword: boolean }) {
  const t = useT();
  const s = t.project.switches;
  type Text = "user" | "password" | "peer_link" | "peer_link2" | "interlink" | "sw1_ip" | "sw2_ip" | "sw3_ip" | "sw4_ip";
  const set = (field: Text) => (e: React.ChangeEvent<HTMLInputElement>) => update((d) => void (d.network_params[field] = e.target.value));
  const two = draft.bay_count > 1 && draft.network_params.two_pairs;
  const ipPlaceholder = draft.common.networks.management.mode === "fixed" ? t.project.bays.mgmtRequired : s.ipAuto;
  const room = (i: number) => {
    const bay = draft.bays[i];
    const where = [bay?.code, bay?.site].filter(Boolean).join(" · ");
    return fmt(s.room, { n: i + 1 }) + (where ? ` (${where})` : "");
  };
  const pair = (i: number) => {
    const [a, b] = i === 0 ? (["sw1_ip", "sw2_ip"] as const) : (["sw3_ip", "sw4_ip"] as const);
    const peer = i === 0 ? "peer_link" : "peer_link2";
    return (
      <fieldset key={i} className="grid gap-4 rounded-lg border p-3 md:grid-cols-3">
        {two && <legend className="px-1 text-[13px] font-medium text-muted-foreground">{room(i)}</legend>}
        <Field label={s.peerLink} hint={s.peerLinkHint} value={draft.network_params[peer]} onChange={set(peer)} mono />
        <Field label={fmt(s.swIp, { sw: `SW${i * 2 + 1}` })} hint={s.ipHint} placeholder={ipPlaceholder} inputMode="decimal"
          value={draft.network_params[a]} onChange={set(a)} mono />
        <Field label={fmt(s.swIp, { sw: `SW${i * 2 + 2}` })} hint={s.ipHint} placeholder={ipPlaceholder} inputMode="decimal"
          value={draft.network_params[b]} onChange={set(b)} mono />
      </fieldset>
    );
  };
  return (
    <Section id="switches" title={s.title} description={s.hint} delay={0.1}>
      <div className="flex flex-col gap-4">
        <div className="grid gap-4 md:grid-cols-3">
          <Field label={s.user} hint={s.userHint} value={draft.network_params.user} onChange={set("user")} autoComplete="off" />
          <Field
            label={
              <span className="flex items-center gap-1">
                <KeyRound className="size-3" />
                {s.password}
              </span>
            }
            hint={s.passwordHint}
            type="password"
            autoComplete="new-password"
            placeholder={hasPassword ? t.project.bays.passwordKept : t.project.bays.passwordRequired}
            value={draft.network_params.password}
            onChange={set("password")}
          />
          {draft.bay_count > 1 && (
            <div className="flex flex-col gap-1.5">
              <label className="flex cursor-pointer items-center gap-2 pt-6 text-[13px]">
                <Checkbox checked={draft.network_params.two_pairs} onCheckedChange={(v) => update((d) => void (d.network_params.two_pairs = v === true))} />
                {s.twoPairs}
              </label>
              <p className="text-xs text-muted-foreground">{s.twoPairsHint}</p>
            </div>
          )}
        </div>
        {pair(0)}
        {two && pair(1)}
        {two && (
          <div className="grid gap-4 md:grid-cols-3">
            <Field label={s.interlink} hint={s.interlinkHint} value={draft.network_params.interlink} onChange={set("interlink")} mono placeholder="100GE1/0/3,100GE1/0/4" />
          </div>
        )}
      </div>
    </Section>
  );
}
