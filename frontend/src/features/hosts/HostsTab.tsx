import { Cable, Loader2, Play, Plus, RefreshCw, Server, TriangleAlert } from "lucide-react";
import { AnimatePresence } from "motion/react";
import { useState } from "react";
import { useApplyHosts, useHosts, useSaveHosts } from "@/api/queries";
import type { HostDecl } from "@/api/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { ResultLog, type ResultEntry } from "@/components/ResultLog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { formatInitiator } from "@/lib/initiators";
import { cn, fmt } from "@/lib/utils";
import { HostCard } from "./HostCard";
import { emptyHost, HostEditor } from "./HostEditor";

export function HostsTab({ bayId }: { bayId: string }) {
  const t = useT();
  const h = t.hosts;
  const { data, isPending, error, refetch, isFetching } = useHosts(bayId);
  const save = useSaveHosts();
  const apply = useApplyHosts();
  // `original` : nom avant modification (null pour un nouveau host).
  const [editing, setEditing] = useState<{ host: HostDecl; original: string | null } | null>(null);
  const [editStatus, setEditStatus] = useState<Status>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [results, setResults] = useState<ResultEntry[]>([]);

  if (isPending) return <Skeleton className="h-72 w-full" />;
  if (error || !data) return <p className="text-sm text-destructive">{error?.message}</p>;

  const code = (id: string) => data.bays.find((b) => b.id === id)?.code ?? id;
  const here = code(bayId);
  const statusOf = new Map(data.status?.hosts.map((s) => [s.name, s]));
  const hm = data.replication === "hypermetro" && data.bays.length > 1;

  const persist = (hosts: HostDecl[], onDone?: () => void) => {
    setEditStatus({ kind: "info", text: t.ops.applying });
    save.mutate(hosts, {
      onSuccess: () => {
        setEditStatus(null);
        onDone?.();
      },
      onError: (e) => setEditStatus({ kind: "error", text: e.message }),
    });
  };

  const saveHost = (host: HostDecl) => {
    if (!editing) return;
    const list = editing.original === null ? [...data.hosts, host] : data.hosts.map((x) => (x.name === editing.original ? host : x));
    persist(list, () => setEditing(null));
  };

  const run = (bays: string[], names?: string[]) => {
    setResults([]);
    apply.mutate(names ? { bays, names } : { bays }, {
      onSuccess: (out) =>
        setResults(out.flatMap((r) => r.results.map((x) => ({ title: `${code(r.bay)} · ${x.name}`, actions: x.actions, errors: x.errors })))),
      onError: (e) => setResults([{ title: t.common.error, actions: [], errors: [e.message] }]),
    });
  };

  const declaredHere = data.hosts.some((x) => x.bays.includes(bayId));
  return (
    <div className="flex flex-col gap-5">
      <p className="max-w-3xl text-[13px] leading-relaxed text-muted-foreground">
        {h.intro} {hm && h.introHm}
      </p>
      {data.status_error && (
        <p className="flex items-start gap-2 text-[13px] text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          {fmt(t.ops.statusError, { error: data.status_error })}
        </p>
      )}
      <Card>
        <CardHeader className="flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle>{h.title}</CardTitle>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="ghost" aria-label={t.common.refresh} onClick={() => void refetch()}>
              <RefreshCw className={cn(isFetching && "animate-spin")} />
            </Button>
            <Button size="sm" variant="outline" onClick={() => setEditing({ host: emptyHost(data.bays.map((b) => b.id)), original: null })}>
              <Plus />
              {h.add}
            </Button>
            <Button size="sm" onClick={() => run([bayId])} disabled={!declaredHere || apply.isPending}>
              {apply.isPending ? <Loader2 className="animate-spin" /> : <Play />}
              {fmt(t.ops.applyOn, { bays: here })}
            </Button>
            {data.bays.length > 1 && (
              <Button size="sm" variant="secondary" onClick={() => run(data.bays.map((b) => b.id))} disabled={!data.hosts.length || apply.isPending}>
                {fmt(t.ops.applyOn, { bays: data.bays.map((b) => b.code).join(" + ") })}
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {data.hosts.length ? (
            <ul className="flex flex-col gap-3">
              <AnimatePresence initial={false}>
                {data.hosts.map((host, i) => (
                  <HostCard
                    key={host.name}
                    host={host}
                    status={statusOf.get(host.name)}
                    meta={data}
                    bayId={bayId}
                    index={i}
                    busy={apply.isPending}
                    onApply={() => run([bayId], [host.name])}
                    onEdit={() => setEditing({ host, original: host.name })}
                    onRemove={() => setRemoving(host.name)}
                  />
                ))}
              </AnimatePresence>
            </ul>
          ) : (
            <p className="text-[13px] text-muted-foreground">{h.none}</p>
          )}
          <ResultLog entries={results} />
        </CardContent>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Cable className="size-4 text-muted-foreground" />
              {h.free}
            </CardTitle>
            <CardDescription>{h.freeHint}</CardDescription>
          </CardHeader>
          <CardContent>
            {data.status?.free_initiators.length ? (
              <ul className="divide-y rounded-lg border">
                {data.status.free_initiators.map((ini) => (
                  <li key={ini.id} className="flex items-center gap-2 px-3 py-2 text-xs">
                    <Badge variant="outline" className="uppercase">
                      {ini.kind}
                    </Badge>
                    <span className="min-w-0 flex-1 font-mono [overflow-wrap:anywhere]">{formatInitiator(ini.kind, ini.id)}</span>
                    {ini.online && <span className="size-1.5 rounded-full bg-success" title={h.online} />}
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setEditing({ host: { ...emptyHost([bayId]), initiators: [{ kind: ini.kind, id: ini.id }] }, original: null })}
                    >
                      <Plus />
                      {h.useInitiator}
                    </Button>
                    {data.hosts.length > 0 && (
                      <Select
                        className="w-36"
                        aria-label={h.attachTo}
                        value=""
                        disabled={save.isPending}
                        onChange={(e) =>
                          persist(
                            data.hosts.map((x) =>
                              x.name === e.target.value ? { ...x, initiators: [...x.initiators, { kind: ini.kind, id: ini.id }] } : x,
                            ),
                          )
                        }
                      >
                        <option value="">{h.attachTo}</option>
                        {data.hosts.map((x) => (
                          <option key={x.name} value={x.name}>
                            {x.name}
                          </option>
                        ))}
                      </Select>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[13px] text-muted-foreground">{h.freeNone}</p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Server className="size-4 text-muted-foreground" />
              {h.other}
            </CardTitle>
            <CardDescription>{h.otherHint}</CardDescription>
          </CardHeader>
          <CardContent>
            {data.status?.other_hosts.length ? (
              <ul className="flex flex-wrap gap-1.5">
                {data.status.other_hosts.map((o) => (
                  <Badge key={o.id} variant="secondary">
                    {o.name}
                  </Badge>
                ))}
              </ul>
            ) : (
              <p className="text-[13px] text-muted-foreground">{h.otherNone}</p>
            )}
          </CardContent>
        </Card>
      </div>

      <HostEditor
        host={editing?.host ?? null}
        meta={data}
        onOpenChange={(o) => {
          if (!o) setEditing(null);
          setEditStatus(null);
        }}
        onSave={saveHost}
        pending={save.isPending}
        status={editStatus}
      />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(o) => {
          if (!o) setRemoving(null);
          setEditStatus(null);
        }}
        title={t.ops.remove}
        description={fmt(t.ops.removeConfirm, { name: removing ?? "" })}
        confirmLabel={t.ops.remove}
        destructive
        pending={save.isPending}
        onConfirm={() => persist(data.hosts.filter((x) => x.name !== removing), () => setRemoving(null))}
      >
        <StatusMessage status={editStatus} />
      </ConfirmDialog>
    </div>
  );
}
