import { Loader2, TriangleAlert } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useAssignPorts, useNaming, usePools, useProject } from "@/api/queries";
import { ASSIGNABLE_ROLES, type AssignInput, type AssignRole, type BayNetworkRole, type NetworkRole, type Port, type Project } from "@/api/types";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";
import { lifName, portShortName, portSlot } from "./lif-name";

/** Réseau effectif de la baie pour un rôle : sa plage propre si déclarée, sinon la commune ;
 *  ft = 2 : son 2e sous-réseau (cf app/project.py bay_subnets). range vide = non déclaré. */
function bayNetwork(project: Project | undefined, bay: string, role: AssignRole, ft = 1) {
  const own = project?.bays.find((b) => b.id === bay)?.networks?.[role as BayNetworkRole];
  const common = project?.common.networks[role as NetworkRole];
  if (ft === 2) {
    if (own?.ft2?.range) return { poolKey: `${role}#2@${bay}`, gateway: own.ft2.gateway, range: own.ft2.range };
    return { poolKey: `${role}#2`, gateway: common?.ft2?.gateway ?? "", range: common?.ft2?.range ?? "" };
  }
  if (own?.range) return { poolKey: `${role}@${bay}`, gateway: own.gateway, range: own.range };
  return { poolKey: role as string, gateway: common?.gateway ?? "", range: common?.range ?? "" };
}

/** a.b.c.d + n (null si l'IP est invalide ou déborde). */
function addIp(ip: string, n: number): string | null {
  const parts = ip.trim().split(".").map(Number);
  if (parts.length !== 4 || parts.some((x) => !Number.isInteger(x) || x < 0 || x > 255)) return null;
  const v = parts.reduce((acc, x) => acc * 256 + x, 0) + n;
  if (v > 0xffffffff) return null;
  return [24, 16, 8, 0].map((sh) => Math.floor(v / 2 ** sh) % 256).join(".");
}

interface Props {
  bay: string;
  ports: Port[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone: () => void;
}

function Form({ bay, ports, onOpenChange, onDone }: Omit<Props, "open">) {
  const t = useT();
  const a = t.assign;
  const { data: project } = useProject();
  const { data: pools } = usePools();
  const { data: naming } = useNaming(bay);
  const mutation = useAssignPorts(bay);

  const mgmt = ports.every((p) => p.kind === "mgmt");
  const roles: AssignRole[] = mgmt ? ["management"] : [...ASSIGNABLE_ROLES];
  const existing = ports.find((p) => p.role && (roles as string[]).includes(p.role))?.role as AssignRole | undefined;
  const single = ports.length === 1;
  const first = ports[0];

  const [role, setRole] = useState<AssignRole>(existing ?? roles[0] ?? "iscsi");
  // Sous-réseau : 0 = selon l'IP (adresses imposées) ou le premier, 1, 2 = FT2.
  const [ft, setFt] = useState(0);
  const hasFt2 = Boolean(bayNetwork(project, bay, role, 2).range);
  const pool = pools?.[bayNetwork(project, bay, role, ft === 2 ? 2 : 1).poolKey];
  const [name, setName] = useState(() => (first && naming ? first.lif_name || lifName(naming, role, first) : ""));
  const [mask, setMask] = useState(pool?.netmask ?? "255.255.255.0");
  const [gateway, setGateway] = useState(bayNetwork(project, bay, role).gateway);
  const [ip, setIp] = useState("");
  const [mtu, setMtu] = useState(project?.common.mtu ?? 9000);
  const [status, setStatus] = useState<Status>(null);

  const changeNetwork = (nextRole: AssignRole, nextFt: number) => {
    const nextNet = bayNetwork(project, bay, nextRole, nextFt === 2 ? 2 : 1);
    const nextPool = pools?.[nextNet.poolKey];
    if (nextPool?.netmask) setMask(nextPool.netmask);
    setGateway(nextNet.gateway);
  };
  const changeRole = (next: AssignRole) => {
    setRole(next);
    setFt(0);
    if (single && first && naming) setName(first.lif_name || lifName(naming, next, first));
    changeNetwork(next, 0);
  };
  const changeFt = (next: number) => {
    setFt(next);
    changeNetwork(role, next);
  };

  // Plusieurs ports : ceux qui ont déjà une LIF sont ignorés.
  const todo = single ? ports : ports.filter((p) => !p.lif_name);
  const effectiveMask = pool?.netmask ?? mask;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!naming) return;
    const wanted = ip.trim();
    if (wanted && !addIp(wanted, todo.length - 1)) {
      setStatus({ kind: "error", text: `${a.ip} : ${wanted}` });
      return;
    }
    const items: AssignInput[] = todo.map((p, i) => ({
      bay,
      role,
      controller: p.controller ?? "",
      iom: p.iom ?? null,
      port: p.port ?? null,
      name: single ? name.trim() : lifName(naming, role, p),
      mask: effectiveMask,
      gateway: gateway.trim() || null,
      mtu,
      ...(wanted ? { ip: addIp(wanted, i) ?? "" } : {}),
      ...(hasFt2 && ft ? { subnet: ft } : {}),
    }));
    mutation.mutate(
      {
        items,
        onProgress: (done) => {
          const next = items[done];
          setStatus({ kind: "info", text: next ? fmt(a.progress, { done: done + 1, total: items.length, name: next.name }) : t.ops.applying });
        },
      },
      {
        onSuccess: (results) => {
          const errors = results.filter((r) => r.error);
          if (errors.length) {
            setStatus({ kind: "error", text: errors.map((r) => `${r.name} : ${r.error}`).join("\n") });
            return;
          }
          onDone();
          onOpenChange(false);
        },
      },
    );
    setStatus({ kind: "info", text: fmt(a.progress, { done: 1, total: items.length, name: items[0]?.name ?? "" }) });
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle>{single ? a.title : fmt(a.titleMany, { n: ports.length })}</DialogTitle>
        <DialogDescription>
          {single && first
            ? `${fmt(a.port, { ctrl: first.controller ?? "", slot: portSlot(first), port: first.name })}${first.mac ? ` · ${first.mac}` : ""}`
            : a.manyHint}
        </DialogDescription>
      </DialogHeader>

      <div className="flex flex-col gap-1.5">
        <Label htmlFor="assign-role">{a.role}</Label>
        <Select id="assign-role" value={role} onChange={(e) => changeRole(e.target.value as AssignRole)}>
          {roles.map((r) => (
            <option key={r} value={r}>
              {t.hardware.roles[r]}
            </option>
          ))}
        </Select>
        <p className={`text-xs ${pool ? "text-muted-foreground" : "text-warning"}`}>
          {pool ? fmt(a.pool, { role, allocated: pool.allocated, total: pool.total }) : fmt(a.noPool, { role })}
        </p>
      </div>

      {hasFt2 && (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="assign-subnet">{a.subnet}</Label>
          <Select id="assign-subnet" value={String(ft)} onChange={(e) => changeFt(Number(e.target.value))}>
            <option value="0">{a.subnetAuto}</option>
            <option value="1">FT1 · {bayNetwork(project, bay, role, 1).range}</option>
            <option value="2">FT2 · {bayNetwork(project, bay, role, 2).range}</option>
          </Select>
          {ft === 0 && <p className="text-xs text-muted-foreground">{a.subnetAutoHint}</p>}
        </div>
      )}

      {single ? (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="assign-name">{a.name}</Label>
          <Input id="assign-name" className="font-mono text-[13px]" value={name} onChange={(e) => setName(e.target.value)} required />
        </div>
      ) : (
        <div>
          <div className="mb-1.5 text-[13px] font-medium text-muted-foreground">{a.names}</div>
          <ul className="max-h-36 overflow-y-auto rounded-lg border bg-muted/30 p-2 font-mono text-xs">
            {ports.map((p) => (
              <li key={p.id} className="flex justify-between gap-3 py-0.5">
                <span className="text-muted-foreground">{portShortName(p)}</span>
                <span className={p.lif_name ? "text-muted-foreground line-through" : ""}>
                  {p.lif_name ? `${p.lif_name} (${a.already})` : naming ? lifName(naming, role, p) : "…"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-col gap-1.5">
        <Label htmlFor="assign-ip">
          {single ? a.ip : a.firstIp} <span className="font-normal text-muted-foreground">({t.common.optional})</span>
        </Label>
        <Input id="assign-ip" className="font-mono text-[13px]" inputMode="decimal" placeholder={pool?.fixed ? a.ipDeclared : a.ipAuto} value={ip} onChange={(e) => setIp(e.target.value)} />
        <p className="text-xs text-muted-foreground">{single ? a.ipHint : a.firstIpHint}</p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="assign-mask">
            {a.mask}
            {pool?.netmask && <span className="ml-1 font-normal text-muted-foreground">({a.maskFromPool})</span>}
          </Label>
          <Input id="assign-mask" className="font-mono text-[13px]" value={effectiveMask} readOnly={Boolean(pool?.netmask)} onChange={(e) => setMask(e.target.value)} required />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="assign-gw">
            {a.gateway} <span className="font-normal text-muted-foreground">({t.common.optional})</span>
          </Label>
          <Input id="assign-gw" className="font-mono text-[13px]" value={gateway} onChange={(e) => setGateway(e.target.value)} />
        </div>
        {!mgmt && (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="assign-mtu">{a.mtu}</Label>
            <Input id="assign-mtu" type="number" min={1280} max={9000} value={mtu} onChange={(e) => setMtu(Number(e.target.value))} required />
          </div>
        )}
      </div>

      <StatusMessage status={status} className="whitespace-pre-wrap" />
      <DialogFooter>
        <Button variant="outline" onClick={() => onOpenChange(false)}>
          {t.app.close}
        </Button>
        <Button type="submit" disabled={mutation.isPending || !todo.length || !pool || !naming}>
          {mutation.isPending && <Loader2 className="animate-spin" />}
          {a.submit}
        </Button>
      </DialogFooter>
    </form>
  );
}

export function AssignDialog({ open, onOpenChange, ...props }: Props) {
  const t = useT();
  const mixed = props.ports.some((p) => p.kind === "mgmt") && !props.ports.every((p) => p.kind === "mgmt");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t.app.close} className="max-w-xl">
        {mixed ? (
          <>
            <DialogHeader>
              <DialogTitle>{t.assign.title}</DialogTitle>
              <DialogDescription className="flex items-start gap-2 text-warning">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                {t.assign.mgmtAlone}
              </DialogDescription>
            </DialogHeader>
          </>
        ) : (
          open && <Form {...props} onOpenChange={onOpenChange} />
        )}
      </DialogContent>
    </Dialog>
  );
}
