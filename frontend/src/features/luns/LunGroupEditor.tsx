import { ListPlus, Loader2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import type { LunGroupDecl, LunsResponse, RepMode } from "@/api/types";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/i18n";
import { formatLuns, generateSeries, parseLuns } from "./lun-text";

export function emptyGroup(meta: LunsResponse, bayId: string): LunGroupDecl {
  const hm = meta.replication === "hypermetro" && meta.bays.length > 1;
  return {
    name: "",
    host_group: "",
    hypermetro: hm,
    rep_mode: "",
    rpo_s: null,
    map_secondary: false,
    consistency_group: "",
    bays: hm ? meta.bays.map((b) => b.id) : [bayId],
    luns: [],
  };
}

function EditorForm({
  initial,
  meta,
  onSave,
  onCancel,
  pending,
  status,
}: {
  initial: LunGroupDecl;
  meta: LunsResponse;
  onSave: (group: LunGroupDecl) => void;
  onCancel: () => void;
  pending: boolean;
  status: Status;
}) {
  const t = useT();
  const l = t.luns;
  const hmPossible = meta.replication === "hypermetro" && meta.bays.length > 1;
  const hrPossible = meta.replication === "hyperreplication" && meta.bays.length > 1;
  const [g, setG] = useState<LunGroupDecl>(initial);
  const [lunText, setLunText] = useState(formatLuns(initial.luns));
  const [useCg, setUseCg] = useState(Boolean(initial.consistency_group));
  const [series, setSeries] = useState({ prefix: "", count: 4, size: 1024 });
  const set = <K extends keyof LunGroupDecl>(key: K, value: LunGroupDecl[K]) => setG((x) => ({ ...x, [key]: value }));
  const replicated = g.hypermetro || Boolean(g.rep_mode);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSave({
      ...g,
      name: g.name.trim(),
      host_group: g.host_group.trim(),
      rpo_s: g.rep_mode === "async" ? g.rpo_s ?? 60 : null,
      map_secondary: Boolean(g.rep_mode) && g.map_secondary,
      consistency_group: replicated && useCg ? g.consistency_group.trim() : "",
      // Groupe répliqué : toujours les deux baies (le serveur l'impose aussi).
      bays: replicated ? meta.bays.map((b) => b.id) : g.bays,
      luns: parseLuns(lunText),
    });
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" autoComplete="off">
      <DialogHeader>
        <DialogTitle>{initial.name || l.add}</DialogTitle>
        <DialogDescription>{l.intro}</DialogDescription>
      </DialogHeader>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="lg-name">{l.name}</Label>
          <Input id="lg-name" value={g.name} onChange={(e) => set("name", e.target.value)} placeholder="LG_ESX" required />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="lg-hg">{l.hostGroup}</Label>
          <Input id="lg-hg" list="lg-host-groups" value={g.host_group} onChange={(e) => set("host_group", e.target.value)} placeholder={l.hostGroupHint} />
          <datalist id="lg-host-groups">
            {meta.host_groups.map((hg) => (
              <option key={hg} value={hg} />
            ))}
          </datalist>
        </div>
      </div>

      {(hmPossible || hrPossible) && (
        <fieldset className="flex flex-col gap-2.5 rounded-lg border p-3">
          <legend className="px-1 text-[13px] font-medium text-muted-foreground">{l.replication}</legend>
          {hmPossible && (
            <label className="flex cursor-pointer items-center gap-2 text-[13px]">
              <Checkbox checked={g.hypermetro} onCheckedChange={(v) => set("hypermetro", v === true)} />
              {l.hypermetro}
            </label>
          )}
          {hrPossible && (
            <>
              <Select aria-label={l.replication} value={g.rep_mode} onChange={(e) => set("rep_mode", e.target.value as RepMode)}>
                <option value="">{l.repMode.none}</option>
                <option value="sync">{l.repMode.sync}</option>
                <option value="async">{l.repMode.async}</option>
              </Select>
              {g.rep_mode === "async" && (
                <div className="flex items-center gap-2">
                  <Label htmlFor="lg-rpo">{l.rpo}</Label>
                  <Input id="lg-rpo" type="number" min={3} max={86400} className="w-28" value={g.rpo_s ?? 60} onChange={(e) => set("rpo_s", Number(e.target.value))} />
                </div>
              )}
              {g.rep_mode && (
                <label className="flex cursor-pointer items-center gap-2 text-[13px]">
                  <Checkbox checked={g.map_secondary} onCheckedChange={(v) => set("map_secondary", v === true)} />
                  {l.mapSecondary}
                </label>
              )}
            </>
          )}
          {replicated && (
            <div className="flex flex-col gap-1.5">
              <label className="flex cursor-pointer items-center gap-2 text-[13px]">
                <Checkbox checked={useCg} onCheckedChange={(v) => setUseCg(v === true)} />
                {l.useCg}
              </label>
              {useCg && (
                <Input aria-label={l.cgName} value={g.consistency_group} onChange={(e) => set("consistency_group", e.target.value)} placeholder="CG_ESX" />
              )}
              <p className="text-xs text-muted-foreground">{l.cgHint}</p>
            </div>
          )}
        </fieldset>
      )}

      {!replicated && meta.bays.length > 1 && (
        <fieldset className="flex flex-wrap gap-4">
          <legend className="mb-1.5 text-[13px] font-medium text-muted-foreground">{l.bays}</legend>
          {meta.bays.map((b) => (
            <label key={b.id} className="flex cursor-pointer items-center gap-2 text-[13px]">
              <Checkbox checked={g.bays.includes(b.id)} onCheckedChange={(v) => set("bays", v === true ? [...g.bays, b.id] : g.bays.filter((x) => x !== b.id))} />
              {b.code}
            </label>
          ))}
        </fieldset>
      )}

      <div className="flex flex-col gap-1.5">
        <Label htmlFor="lg-luns">{l.lunsField}</Label>
        <Textarea id="lg-luns" rows={6} className="font-mono text-xs" value={lunText} onChange={(e) => setLunText(e.target.value)} placeholder={"LUN_ESX_01 1024\nLUN_ESX_02 1024"} />
      </div>
      <div className="rounded-lg border bg-muted/30 p-3">
        <div className="mb-2 text-xs font-medium text-muted-foreground">{l.generate}</div>
        <div className="flex flex-wrap items-end gap-2">
          <div className="flex flex-col gap-1">
            <Label htmlFor="lg-prefix" className="text-xs">{l.prefix}</Label>
            <Input id="lg-prefix" className="w-36" value={series.prefix} onChange={(e) => setSeries((s) => ({ ...s, prefix: e.target.value }))} placeholder="LUN_ESX_" />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="lg-count" className="text-xs">{l.count}</Label>
            <Input id="lg-count" type="number" min={1} max={512} className="w-20" value={series.count} onChange={(e) => setSeries((s) => ({ ...s, count: Number(e.target.value) }))} />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="lg-size" className="text-xs">{l.size}</Label>
            <Input id="lg-size" type="number" min={1} className="w-24" value={series.size} onChange={(e) => setSeries((s) => ({ ...s, size: Number(e.target.value) }))} />
          </div>
          <Button
            variant="outline"
            size="sm"
            disabled={!series.prefix.trim() || series.count < 1 || series.size < 1}
            onClick={() => setLunText((text) => generateSeries(text, series.prefix.trim(), series.count, series.size))}
          >
            <ListPlus />
            {l.addSeries}
          </Button>
        </div>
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

export function LunGroupEditor({
  group,
  meta,
  onOpenChange,
  ...rest
}: {
  group: LunGroupDecl | null;
  meta: LunsResponse;
  onOpenChange: (open: boolean) => void;
  onSave: (group: LunGroupDecl) => void;
  pending: boolean;
  status: Status;
}) {
  const t = useT();
  return (
    <Dialog open={group !== null} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t.app.close} className="max-w-2xl">
        {group && <EditorForm initial={group} meta={meta} onCancel={() => onOpenChange(false)} {...rest} />}
      </DialogContent>
    </Dialog>
  );
}
