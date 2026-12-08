import { useState } from "react";
import { useCancelReplication, useReplicationJob, useRunReplication } from "@/api/queries";
import type { ProjectBay, ReplicationJobKind, ReplicationRunInput } from "@/api/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { JobPanel } from "@/components/job/JobPanel";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";
import { BayPairFields } from "./BayPairFields";
import { RunControls } from "./RunControls";

/**
 * Liaison entre deux baies : HyperMetro (domaine + paramètres quorum fournis par la page) ou
 * HyperReplication (compte, remote device, maillage). Vérifier n'écrit rien.
 */
export function SetupCard({
  kind,
  title,
  description,
  bays,
  pair,
  onPair,
  pairLabels,
  defaults,
  extra,
}: {
  kind: Exclude<ReplicationJobKind, "quorum">;
  title: string;
  description?: string;
  bays: ProjectBay[];
  pair: { local: string; remote: string };
  onPair: (pair: { local: string; remote: string }) => void;
  pairLabels: { local: string; remote: string };
  defaults: { remote_user: string; domain_name?: string };
  /** Paramètres ajoutés à la requête (quorum pour HyperMetro). */
  extra?: Partial<ReplicationRunInput>;
}) {
  const t = useT();
  const job = useReplicationJob(kind);
  const run = useRunReplication(kind);
  const cancel = useCancelReplication(kind);
  const [form, setForm] = useState({ remote_user: defaults.remote_user, domain_name: defaults.domain_name ?? "", remote_password: "" });
  const [status, setStatus] = useState<Status>(null);
  const [confirming, setConfirming] = useState(false);
  const same = pair.local === pair.remote;
  const code = (id: string) => bays.find((b) => b.id === id)?.code ?? id;

  const start = (dryRun: boolean) => {
    setStatus(null);
    const input: ReplicationRunInput = {
      local_bay: pair.local,
      remote_bay: pair.remote,
      remote_user: form.remote_user,
      remote_password: form.remote_password,
      ...(kind === "hypermetro" ? { domain_name: form.domain_name } : {}),
      ...extra,
    };
    run.mutate({ input, dryRun }, { onError: (e) => setStatus({ kind: "error", text: e.message }) });
  };

  return (
    <div className="flex flex-col gap-5">
      <Card>
        <CardHeader>
          <CardTitle>{title}</CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <BayPairFields bays={bays} value={pair} onChange={onPair} labels={pairLabels} />
            {kind === "hypermetro" && (
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor="setup-domain">{t.repl.hm.domainName}</Label>
                <Input id="setup-domain" value={form.domain_name} onChange={(e) => setForm((f) => ({ ...f, domain_name: e.target.value }))} />
              </div>
            )}
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor="setup-user">{t.repl.remoteUser}</Label>
              <Input id="setup-user" value={form.remote_user} onChange={(e) => setForm((f) => ({ ...f, remote_user: e.target.value }))} />
            </div>
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor="setup-pass">{t.repl.remotePassword}</Label>
              <Input id="setup-pass" type="password" autoComplete="new-password" value={form.remote_password} onChange={(e) => setForm((f) => ({ ...f, remote_password: e.target.value }))} />
              <p className="text-xs text-muted-foreground">{t.repl.remotePasswordHint}</p>
            </div>
          </div>
          {same && <p className="text-[13px] text-warning">{t.repl.sameBays}</p>}
          <RunControls
            disabled={same || run.isPending || Boolean(job.data?.running)}
            runDisabled={!form.remote_password}
            onCheck={() => start(true)}
            onRun={() => setConfirming(true)}
          />
          <StatusMessage status={status} />
        </CardContent>
      </Card>
      <JobPanel title={t.repl.lastRun} job={job.data} onCancel={() => cancel.mutate()} cancelPending={cancel.isPending} empty={t.repl.noRun} />
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t.repl.confirmTitle}
        description={fmt(t.repl.confirm, { local: code(pair.local), remote: code(pair.remote) })}
        confirmLabel={t.repl.run}
        onConfirm={() => {
          setConfirming(false);
          start(false);
        }}
      />
    </div>
  );
}
