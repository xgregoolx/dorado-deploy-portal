import { Eraser, PlayCircle, RotateCcw, SearchCheck, TriangleAlert, Zap } from "lucide-react";
import { useState } from "react";
import { useStartJob } from "@/api/queries";
import type { BackupSummary, BayJob, CleanupInput, FactoryResetInput, RestoreInput } from "@/api/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";
import { CheckField, EsnConfirm, esnMatches, TextField } from "./fields";

type Start = ReturnType<typeof useStartJob>;

/** Lance l'opération ; en cas de refus du serveur (ESN, job déjà en cours…), affiche l'erreur. */
function useRunner(start: Start) {
  const [status, setStatus] = useState<Status>(null);
  const run = (request: Parameters<Start["mutate"]>[0]) => {
    setStatus(null);
    start.mutate(request, { onError: (e) => setStatus({ kind: "error", text: e.message }) });
  };
  return { status, run };
}

function Actions({ onCheck, onRun, runLabel, runVariant, disabled, runDisabled, icon: Icon }: {
  onCheck: () => void;
  onRun: () => void;
  runLabel: string;
  runVariant: "default" | "destructive" | "secondary";
  disabled: boolean;
  runDisabled?: boolean;
  icon: typeof Zap;
}) {
  const t = useT();
  return (
    <div className="flex flex-wrap gap-2 sm:col-span-2">
      <Button variant="outline" size="sm" onClick={onCheck} disabled={disabled}>
        <SearchCheck />
        {t.bayops.check}
      </Button>
      <Button variant={runVariant} size="sm" onClick={onRun} disabled={disabled || runDisabled}>
        <Icon />
        {runLabel}
      </Button>
    </div>
  );
}

export function RestoreCard({ start, busy, backups, picked, onPick, ownEsn }: {
  start: Start;
  busy: boolean;
  backups: BackupSummary[];
  picked: string;
  onPick: (id: string) => void;
  ownEsn: string | null;
}) {
  const t = useT();
  const r = t.bayops.restore;
  const [form, setForm] = useState<Omit<RestoreInput, "backup_id">>({ remote_password: "", replacement: false });
  const [confirming, setConfirming] = useState(false);
  const { status, run } = useRunner(start);
  const input: RestoreInput = { backup_id: picked, ...form };

  return (
    <Card id="ops-restore">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <RotateCcw className="size-4 text-muted-foreground" />
          {r.title}
        </CardTitle>
        <CardDescription>{r.hint}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 sm:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-1.5 sm:col-span-2">
          <Label htmlFor="restore-backup">{r.backup}</Label>
          <Select id="restore-backup" value={picked} onChange={(e) => onPick(e.target.value)}>
            {backups.filter((b) => !b.error).map((b) => (
              <option key={b.id} value={b.id}>
                {b.captured_at.replace("T", " ")} · {b.code ?? ""} {b.esn}
                {ownEsn && b.esn !== ownEsn ? ` (${t.bayops.backups.otherBay})` : ""}
              </option>
            ))}
          </Select>
        </div>
        <TextField
          label={r.remotePassword}
          type="password"
          autoComplete="new-password"
          placeholder={r.remotePasswordHint}
          value={form.remote_password}
          onChange={(e) => setForm((f) => ({ ...f, remote_password: e.target.value }))}
        />
        <div className="flex items-end pb-2">
          <CheckField checked={form.replacement} onChange={(v) => setForm((f) => ({ ...f, replacement: v }))}>
            {r.replacement}
          </CheckField>
        </div>
        <Actions
          icon={PlayCircle}
          disabled={busy || !picked}
          runLabel={r.run}
          runVariant="default"
          onCheck={() => run({ op: "restore", input, dryRun: true })}
          onRun={() => setConfirming(true)}
        />
        <StatusMessage status={status} className="sm:col-span-2" />
      </CardContent>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={r.confirmTitle}
        description={fmt(r.confirm, { id: picked })}
        confirmLabel={r.run}
        onConfirm={() => {
          setConfirming(false);
          run({ op: "restore", input, dryRun: false });
        }}
      />
    </Card>
  );
}

function DangerCard({ tone, children }: { tone: "warning" | "destructive"; children: React.ReactNode }) {
  return <Card className={cn("border-t-[3px]", tone === "warning" ? "border-t-warning" : "border-t-destructive")}>{children}</Card>;
}

export function CleanupCard({ start, busy, esn }: { start: Start; busy: boolean; esn: string | null }) {
  const t = useT();
  const c = t.bayops.cleanup;
  const [form, setForm] = useState<CleanupInput>({ delete_pool: false, confirm_esn: "" });
  const [confirming, setConfirming] = useState(false);
  const { status, run } = useRunner(start);
  return (
    <DangerCard tone="warning">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Eraser className="size-4 text-warning" />
          {c.title}
        </CardTitle>
        <CardDescription>{c.hint}</CardDescription>
        <p className="flex items-start gap-1.5 text-xs font-medium text-warning">
          <TriangleAlert className="mt-px size-3.5 shrink-0" />
          {c.warning}
        </p>
      </CardHeader>
      <CardContent className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <CheckField checked={form.delete_pool} onChange={(v) => setForm((f) => ({ ...f, delete_pool: v }))}>
            {c.deletePool}
          </CheckField>
        </div>
        <EsnConfirm esn={esn} value={form.confirm_esn} onChange={(v) => setForm((f) => ({ ...f, confirm_esn: v }))} />
        <Actions
          icon={Eraser}
          disabled={busy}
          runDisabled={!esnMatches(esn, form.confirm_esn)}
          runLabel={c.run}
          runVariant="secondary"
          onCheck={() => run({ op: "cleanup", input: form, dryRun: true })}
          onRun={() => setConfirming(true)}
        />
        <StatusMessage status={status} className="sm:col-span-2" />
      </CardContent>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={c.confirmTitle}
        description={c.confirm}
        confirmLabel={c.run}
        destructive
        onConfirm={() => {
          setConfirming(false);
          run({ op: "cleanup", input: form, dryRun: false });
        }}
      />
    </DangerCard>
  );
}

/** Un retour usine réel arrêté après l'effacement peut reprendre au rallumage. */
export function canResume(job: BayJob | null | undefined): boolean {
  if (!job || job.kind !== "factory_reset" || job.dry_run || job.running) return false;
  const cli = job.steps.find((s) => s.key === "cli_reset");
  return cli?.status === "ok" && job.steps.some((s) => s.status === "error");
}

export function FactoryCard({ start, busy, esn, job }: { start: Start; busy: boolean; esn: string | null; job: BayJob | null | undefined }) {
  const t = useT();
  const f = t.bayops.factory;
  const [form, setForm] = useState<FactoryResetInput>({ ibmc_user: "", ibmc_password: "", auto_restore: true, remote_password: "", confirm_esn: "" });
  const [confirming, setConfirming] = useState(false);
  const { status, run } = useRunner(start);
  const set = <K extends keyof FactoryResetInput>(k: K, v: FactoryResetInput[K]) => setForm((x) => ({ ...x, [k]: v }));
  const resumable = canResume(job);

  return (
    <DangerCard tone="destructive">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Zap className="size-4 text-destructive" />
          {f.title}
        </CardTitle>
        <CardDescription>{f.hint}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 sm:grid-cols-2">
        <TextField label={f.ibmcUser} placeholder="admin" autoComplete="off" value={form.ibmc_user} onChange={(e) => set("ibmc_user", e.target.value)} />
        <TextField
          label={f.ibmcPassword}
          type="password"
          autoComplete="new-password"
          placeholder={f.ibmcPasswordHint}
          value={form.ibmc_password}
          onChange={(e) => set("ibmc_password", e.target.value)}
        />
        <div className="sm:col-span-2">
          <CheckField checked={form.auto_restore} onChange={(v) => set("auto_restore", v)}>
            {f.autoRestore}
          </CheckField>
        </div>
        {form.auto_restore && (
          <TextField
            label={t.bayops.restore.remotePassword}
            className="sm:col-span-2"
            type="password"
            autoComplete="new-password"
            placeholder={t.bayops.restore.remotePasswordHint}
            value={form.remote_password}
            onChange={(e) => set("remote_password", e.target.value)}
          />
        )}
        <EsnConfirm esn={esn} value={form.confirm_esn} onChange={(v) => set("confirm_esn", v)} />
        <Actions
          icon={Zap}
          disabled={busy}
          runDisabled={!esnMatches(esn, form.confirm_esn)}
          runLabel={f.run}
          runVariant="destructive"
          onCheck={() => run({ op: "factory-reset", input: form, dryRun: true })}
          onRun={() => setConfirming(true)}
        />
        {resumable && (
          <div className="flex flex-col gap-1 sm:col-span-2">
            <Button
              variant="destructive-outline"
              size="sm"
              className="self-start"
              disabled={busy}
              onClick={() => run({ op: "factory-reset", input: { ...form, resume: true }, dryRun: false })}
            >
              <PlayCircle />
              {f.resume}
            </Button>
            <p className="text-xs text-muted-foreground">{f.resumeHint}</p>
          </div>
        )}
        <StatusMessage status={status} className="sm:col-span-2" />
      </CardContent>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={f.confirmTitle}
        description={f.confirm}
        confirmLabel={f.run}
        destructive
        onConfirm={() => {
          setConfirming(false);
          run({ op: "factory-reset", input: form, dryRun: false });
        }}
      />
    </DangerCard>
  );
}
