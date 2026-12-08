import { Loader2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import type { HostDecl, HostsResponse } from "@/api/types";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/i18n";

export function emptyHost(bays: string[]): HostDecl {
  return { name: "", os: "7", access_mode: "1", group: "", initiators: [], bays, preferred_bay: "" };
}

function EditorForm({
  initial,
  meta,
  onSave,
  onCancel,
  pending,
  status,
}: {
  initial: HostDecl;
  meta: HostsResponse;
  onSave: (host: HostDecl) => void;
  onCancel: () => void;
  pending: boolean;
  status: Status;
}) {
  const t = useT();
  const h = t.hosts;
  const modes: Record<string, string> = h.accessModes;
  const [host, setHost] = useState<HostDecl>(initial);
  const [initiators, setInitiators] = useState(initial.initiators.map((i) => i.id).join("\n"));
  const hm = meta.replication === "hypermetro" && meta.bays.length > 1;
  const set = <K extends keyof HostDecl>(key: K, value: HostDecl[K]) => setHost((x) => ({ ...x, [key]: value }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    // Le serveur reconnaît IQN / WWPN et normalise (app/hosts.py parse_initiator).
    const ids = initiators.split(/\s*\n\s*/).map((s) => s.trim()).filter(Boolean);
    onSave({
      ...host,
      name: host.name.trim(),
      group: host.group.trim(),
      initiators: ids.map((id) => ({ kind: /^(iqn|eui|naa)\./i.test(id) ? "iscsi" : "fc", id })),
      preferred_bay: hm && host.bays.includes(host.preferred_bay) ? host.preferred_bay : "",
    });
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" autoComplete="off">
      <DialogHeader>
        <DialogTitle>{initial.name || h.add}</DialogTitle>
        <DialogDescription>{h.intro}</DialogDescription>
      </DialogHeader>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="h-name">{h.name}</Label>
          <Input id="h-name" value={host.name} onChange={(e) => set("name", e.target.value)} placeholder="ESX01" required />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="h-group">
            {h.group} <span className="font-normal">({t.common.optional})</span>
          </Label>
          <Input id="h-group" value={host.group} onChange={(e) => set("group", e.target.value)} placeholder="HG_ESX" />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="h-os">{h.os}</Label>
          <Select id="h-os" value={host.os} onChange={(e) => set("os", e.target.value)}>
            {meta.os_types.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="h-mode">{h.accessMode}</Label>
          <Select id="h-mode" value={host.access_mode} onChange={(e) => set("access_mode", e.target.value)}>
            {meta.access_modes.map(([id, label]) => (
              <option key={id} value={id}>
                {modes[id] ?? label}
              </option>
            ))}
          </Select>
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="h-ini">{h.initiators}</Label>
        <Textarea
          id="h-ini"
          rows={4}
          className="font-mono text-xs"
          value={initiators}
          onChange={(e) => setInitiators(e.target.value)}
          placeholder={"iqn.1998-01.com.vmware:esx01-12345678\n21:00:00:24:ff:12:34:56"}
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1.5 text-[13px] font-medium text-muted-foreground">{h.bays}</legend>
          {meta.bays.map((b) => (
            <label key={b.id} className="flex cursor-pointer items-center gap-2 text-[13px]">
              <Checkbox
                checked={host.bays.includes(b.id)}
                onCheckedChange={(v) => set("bays", v === true ? [...host.bays, b.id] : host.bays.filter((x) => x !== b.id))}
              />
              {b.code}
            </label>
          ))}
        </fieldset>
        {hm && (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="h-pref">{h.preferred}</Label>
            <Select id="h-pref" value={host.preferred_bay} onChange={(e) => set("preferred_bay", e.target.value)}>
              <option value="">{h.noPreference}</option>
              {meta.bays
                .filter((b) => host.bays.includes(b.id))
                .map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.code}
                  </option>
                ))}
            </Select>
            <p className="text-xs text-muted-foreground">{h.preferredHint}</p>
          </div>
        )}
      </div>
      <StatusMessage status={status} />
      <DialogFooter>
        <Button variant="outline" onClick={onCancel}>
          {t.common.cancel}
        </Button>
        <Button type="submit" disabled={pending}>
          {pending && <Loader2 className="animate-spin" />}
          {t.ops.saveToProject}
        </Button>
      </DialogFooter>
    </form>
  );
}

export function HostEditor({
  host,
  meta,
  onOpenChange,
  ...rest
}: {
  host: HostDecl | null;
  meta: HostsResponse;
  onOpenChange: (open: boolean) => void;
  onSave: (host: HostDecl) => void;
  pending: boolean;
  status: Status;
}) {
  const t = useT();
  return (
    <Dialog open={host !== null} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t.app.close} className="max-w-2xl">
        {host && <EditorForm initial={host} meta={meta} onCancel={() => onOpenChange(false)} {...rest} />}
      </DialogContent>
    </Dialog>
  );
}
