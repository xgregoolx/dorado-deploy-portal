import { FileUp, Loader2, PlugZap, Save, Server } from "lucide-react";
import { useRef, useState } from "react";
import { useCancelReplication, useQuorumHost, useReplicationJob, useRunReplication, useSaveQuorumHost, useTestQuorum } from "@/api/queries";
import type { QuorumHostConfig, QuorumHostInput } from "@/api/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { JobPanel } from "@/components/job/JobPanel";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Segmented } from "@/components/ui/segmented";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";

export interface QuorumParams {
  quorum_ip: string;
  quorum_name: string;
  ca_cn: string;
}

function Field({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
    </div>
  );
}

function HostForm({
  config,
  params,
  onParams,
  bays,
}: {
  config: QuorumHostConfig;
  params: QuorumParams;
  onParams: (p: QuorumParams) => void;
  bays: { local: string; remote: string };
}) {
  const t = useT();
  const h = t.repl.hm;
  const save = useSaveQuorumHost();
  const test = useTestQuorum();
  const job = useReplicationJob("quorum");
  const run = useRunReplication("quorum");
  const cancel = useCancelReplication("quorum");
  const keyFile = useRef<HTMLInputElement>(null);
  const [form, setForm] = useState({
    quorum_mode: config.quorum_mode,
    quorum_ssh_host: config.quorum_ssh_host,
    quorum_ssh_port: config.quorum_ssh_port,
    quorum_ssh_user: config.quorum_ssh_user,
    quorum_dir: config.quorum_dir,
    quorum_sudo: config.quorum_sudo === "1",
  });
  const [auth, setAuth] = useState<"password" | "key">(config.has_quorum_ssh_key ? "key" : "password");
  const [secret, setSecret] = useState({ password: "", key: "" });
  const [status, setStatus] = useState<Status>(null);
  const [confirming, setConfirming] = useState(false);
  const ssh = form.quorum_mode === "ssh";
  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => setForm((f) => ({ ...f, [k]: v }));

  const body = (): QuorumHostInput => ({
    ...form,
    ...(secret.password ? { quorum_ssh_password: secret.password } : {}),
    ...(secret.key ? { quorum_ssh_key: secret.key } : {}),
  });
  const persist = () => save.mutateAsync(body()).then((cfg) => (setSecret({ password: "", key: "" }), cfg));
  const fail = (e: unknown) => setStatus({ kind: "error", text: e instanceof Error ? e.message : String(e) });

  const onSave = () => {
    setStatus({ kind: "info", text: t.ops.applying });
    persist().then(() => setStatus({ kind: "success", text: h.saved }), fail);
  };
  const onTest = () => {
    setStatus({ kind: "info", text: t.ops.applying });
    persist()
      .then(() => test.mutateAsync())
      .then((r) =>
        setStatus(
          r.error
            ? { kind: "error", text: `${r.host} : ${r.error}` }
            : { kind: "success", text: fmt(h.testOk, { host: r.host, docker: r.docker ?? "?", container: r.container ?? "", state: r.state ? `${r.state}${r.health ? ` (${r.health})` : ""}` : h.notInstalled }) },
        ),
      )
      .catch(fail);
  };
  const onInstall = () => {
    setConfirming(false);
    setStatus(null);
    persist()
      .then(() => run.mutateAsync({ input: { local_bay: bays.local, remote_bay: bays.remote, quorum_ip: params.quorum_ip, ca_cn: params.ca_cn }, dryRun: false }))
      .catch(fail);
  };
  const where = ssh ? `${form.quorum_ssh_user}@${form.quorum_ssh_host}` : h.modes.local;
  const busy = save.isPending || test.isPending || run.isPending || Boolean(job.data?.running);

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Field id="q-ip" label={h.quorumIp}>
          <Input id="q-ip" className="font-mono text-[13px]" inputMode="decimal" value={params.quorum_ip} onChange={(e) => onParams({ ...params, quorum_ip: e.target.value })} />
        </Field>
        <Field id="q-name" label={h.quorumName}>
          <Input id="q-name" value={params.quorum_name} onChange={(e) => onParams({ ...params, quorum_name: e.target.value })} />
        </Field>
        <Field id="q-ca" label={h.caCn}>
          <Input id="q-ca" value={params.ca_cn} onChange={(e) => onParams({ ...params, ca_cn: e.target.value })} />
        </Field>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label>{h.mode}</Label>
        <Segmented<"local" | "ssh">
          ariaLabel={h.mode}
          className="max-w-md"
          value={form.quorum_mode}
          onChange={(v) => set("quorum_mode", v)}
          options={[
            { value: "local", label: h.modes.local },
            { value: "ssh", label: h.modes.ssh },
          ]}
        />
      </div>
      {ssh && (
        <div className="grid gap-3 rounded-lg border bg-muted/30 p-3 sm:grid-cols-4">
          <Field id="q-host" label={h.host}>
            <Input id="q-host" className="font-mono text-[13px]" value={form.quorum_ssh_host} onChange={(e) => set("quorum_ssh_host", e.target.value)} placeholder="10.0.30.10" />
          </Field>
          <Field id="q-port" label={h.port}>
            <Input id="q-port" type="number" min={1} max={65535} value={form.quorum_ssh_port} onChange={(e) => set("quorum_ssh_port", e.target.value)} />
          </Field>
          <Field id="q-user" label={h.user}>
            <Input id="q-user" autoComplete="off" value={form.quorum_ssh_user} onChange={(e) => set("quorum_ssh_user", e.target.value)} />
          </Field>
          <Field id="q-dir" label={h.dir}>
            <Input id="q-dir" className="font-mono text-xs" value={form.quorum_dir} onChange={(e) => set("quorum_dir", e.target.value)} />
          </Field>
          <div className="flex flex-col gap-1.5 sm:col-span-4">
            <Label>{h.auth}</Label>
            <Segmented<"password" | "key">
              ariaLabel={h.auth}
              className="max-w-xs"
              value={auth}
              onChange={setAuth}
              options={[
                { value: "password", label: h.auths.password },
                { value: "key", label: h.auths.key },
              ]}
            />
          </div>
          {auth === "password" ? (
            <Field id="q-pass" label={h.password}>
              <Input
                id="q-pass"
                type="password"
                autoComplete="new-password"
                placeholder={config.has_quorum_ssh_password ? h.secretKept : ""}
                value={secret.password}
                onChange={(e) => setSecret((s) => ({ ...s, password: e.target.value }))}
              />
            </Field>
          ) : (
            <div className="flex flex-col gap-1.5 sm:col-span-4">
              <Label htmlFor="q-key">{h.key}</Label>
              <Textarea
                id="q-key"
                rows={3}
                className="font-mono text-xs"
                placeholder={config.has_quorum_ssh_key ? h.secretKept : "-----BEGIN OPENSSH PRIVATE KEY-----"}
                value={secret.key}
                onChange={(e) => setSecret((s) => ({ ...s, key: e.target.value }))}
              />
              <input
                ref={keyFile}
                type="file"
                className="sr-only"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (file) void file.text().then((key) => setSecret((s) => ({ ...s, key })));
                }}
              />
              <Button size="sm" variant="outline" className="self-start" onClick={() => keyFile.current?.click()}>
                <FileUp />
                {h.keyFile}
              </Button>
            </div>
          )}
          <label className="flex cursor-pointer items-center gap-2 text-[13px] sm:col-span-4">
            <Checkbox checked={form.quorum_sudo} onCheckedChange={(v) => set("quorum_sudo", v === true)} />
            {h.sudo}
          </label>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={onSave} disabled={busy}>
          <Save />
          {h.save}
        </Button>
        <Button size="sm" variant="outline" onClick={onTest} disabled={busy}>
          {test.isPending ? <Loader2 className="animate-spin" /> : <PlugZap />}
          {h.test}
        </Button>
        <Button size="sm" onClick={() => setConfirming(true)} disabled={busy || !params.quorum_ip}>
          <Server />
          {h.install}
        </Button>
      </div>
      <StatusMessage status={status} />
      {(job.data || run.isPending) && (
        <JobPanel title={h.quorumTitle} job={job.data} onCancel={() => cancel.mutate()} cancelPending={cancel.isPending} empty={t.repl.noRun} />
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={h.installConfirmTitle}
        description={fmt(h.installConfirm, { where, ip: params.quorum_ip })}
        confirmLabel={h.install}
        onConfirm={onInstall}
      />
    </div>
  );
}

export function QuorumHostCard(props: { params: QuorumParams; onParams: (p: QuorumParams) => void; bays: { local: string; remote: string } }) {
  const t = useT();
  const { data } = useQuorumHost();
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t.repl.hm.quorumTitle}</CardTitle>
        <CardDescription>{t.repl.hm.quorumHint}</CardDescription>
      </CardHeader>
      <CardContent>{data ? <HostForm config={data} {...props} /> : <Loader2 className="size-4 animate-spin text-muted-foreground" />}</CardContent>
    </Card>
  );
}
