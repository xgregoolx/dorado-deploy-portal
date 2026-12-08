import { Database, Loader2, Play, Plus, RefreshCw, TriangleAlert } from "lucide-react";
import { AnimatePresence } from "motion/react";
import { useState } from "react";
import { useApplyLuns, useLuns, useSaveLuns } from "@/api/queries";
import type { LunGroupDecl, LunsApplyResponse } from "@/api/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { ResultLog, type ResultEntry } from "@/components/ResultLog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";
import { LunGroupCard } from "./LunGroupCard";
import { emptyGroup, LunGroupEditor } from "./LunGroupEditor";

type ApplyInput = { bays?: string[]; names?: string[] };

export function LunsTab({ bayId }: { bayId: string }) {
  const t = useT();
  const l = t.luns;
  const { data, isPending, error, refetch, isFetching } = useLuns(bayId);
  const save = useSaveLuns();
  const apply = useApplyLuns();
  const [editing, setEditing] = useState<{ group: LunGroupDecl; original: string | null } | null>(null);
  const [editStatus, setEditStatus] = useState<Status>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [results, setResults] = useState<ResultEntry[]>([]);
  // Application à relancer avec allow_pause (groupes de cohérence HyperMetro).
  const [pausePrompt, setPausePrompt] = useState<{ input: ApplyInput; groups: string[] } | null>(null);

  if (isPending) return <Skeleton className="h-72 w-full" />;
  if (error || !data) return <p className="text-sm text-destructive">{error?.message}</p>;

  const code = (id: string) => data.bays.find((b) => b.id === id)?.code ?? id;
  const statusOf = new Map(data.status?.groups.map((s) => [s.name, s]));
  const pool = data.status?.pools[0];

  const persist = (groups: LunGroupDecl[], onDone: () => void) => {
    setEditStatus({ kind: "info", text: t.ops.applying });
    save.mutate(groups, {
      onSuccess: () => {
        setEditStatus(null);
        onDone();
      },
      onError: (e) => setEditStatus({ kind: "error", text: e.message }),
    });
  };

  const showResults = (out: LunsApplyResponse) =>
    setResults(out.results.flatMap((r) => Object.entries(r.bays).map(([bay, log]) => ({ title: `${code(bay)} · ${r.name}`, ...log }))));

  const run = (input: ApplyInput, allowPause = false) => {
    setResults([]);
    apply.mutate(
      { ...input, allow_pause: allowPause },
      {
        onSuccess: (out) => {
          showResults(out);
          const blocked = out.results.filter((r) => Object.values(r.bays).some((x) => x.needs_pause)).map((r) => r.name);
          if (blocked.length && !allowPause) setPausePrompt({ input: { ...input, names: blocked }, groups: blocked });
        },
        onError: (e) => setResults([{ title: t.common.error, actions: [], errors: [e.message] }]),
      },
    );
  };

  const declaredHere = data.lun_groups.some((g) => g.bays.includes(bayId));
  return (
    <div className="flex flex-col gap-5">
      <p className="max-w-3xl text-[13px] leading-relaxed text-muted-foreground">{l.intro}</p>
      {data.status_error && (
        <p className="flex items-start gap-2 text-[13px] text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          {fmt(t.ops.statusError, { error: data.status_error })}
        </p>
      )}
      <Card>
        <CardHeader className="flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>{l.title}</CardTitle>
            {pool && <CardDescription>{fmt(l.poolFree, { name: pool.name, free: pool.free_gib ?? "?" })}</CardDescription>}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="ghost" aria-label={t.common.refresh} onClick={() => void refetch()}>
              <RefreshCw className={cn(isFetching && "animate-spin")} />
            </Button>
            <Button size="sm" variant="outline" onClick={() => setEditing({ group: emptyGroup(data, bayId), original: null })}>
              <Plus />
              {l.add}
            </Button>
            <Button size="sm" onClick={() => run({ bays: [bayId] })} disabled={!declaredHere || apply.isPending}>
              {apply.isPending ? <Loader2 className="animate-spin" /> : <Play />}
              {fmt(t.ops.applyOn, { bays: code(bayId) })}
            </Button>
            {data.bays.length > 1 && (
              <Button size="sm" variant="secondary" onClick={() => run({})} disabled={!data.lun_groups.length || apply.isPending}>
                {fmt(t.ops.applyOn, { bays: data.bays.map((b) => b.code).join(" + ") })}
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {data.lun_groups.length ? (
            <ul className="flex flex-col gap-3">
              <AnimatePresence initial={false}>
                {data.lun_groups.map((g, i) => (
                  <LunGroupCard
                    key={g.name}
                    group={g}
                    status={statusOf.get(g.name)}
                    meta={data}
                    bayId={bayId}
                    index={i}
                    busy={apply.isPending}
                    onApply={() => run({ bays: [bayId], names: [g.name] })}
                    onEdit={() => setEditing({ group: g, original: g.name })}
                    onRemove={() => setRemoving(g.name)}
                  />
                ))}
              </AnimatePresence>
            </ul>
          ) : (
            <p className="text-[13px] text-muted-foreground">{l.none}</p>
          )}
          <ResultLog entries={results} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Database className="size-4 text-muted-foreground" />
            {l.other}
          </CardTitle>
          <CardDescription>{l.otherHint}</CardDescription>
        </CardHeader>
        <CardContent>
          {data.status?.other_luns.length ? (
            <ul className="flex flex-wrap gap-1.5">
              {data.status.other_luns.map((o) => (
                <Badge key={o.id} variant="secondary" className="font-mono">
                  {o.name} · {o.size_gib ?? "?"} {l.gib}
                </Badge>
              ))}
            </ul>
          ) : (
            <p className="text-[13px] text-muted-foreground">{l.otherNone}</p>
          )}
        </CardContent>
      </Card>

      <LunGroupEditor
        group={editing?.group ?? null}
        meta={data}
        onOpenChange={(o) => {
          if (!o) setEditing(null);
          setEditStatus(null);
        }}
        onSave={(group) => {
          if (!editing) return;
          const list = editing.original === null ? [...data.lun_groups, group] : data.lun_groups.map((x) => (x.name === editing.original ? group : x));
          persist(list, () => setEditing(null));
        }}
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
        onConfirm={() => persist(data.lun_groups.filter((x) => x.name !== removing), () => setRemoving(null))}
      >
        <StatusMessage status={editStatus} />
      </ConfirmDialog>
      <ConfirmDialog
        open={pausePrompt !== null}
        onOpenChange={(o) => !o && setPausePrompt(null)}
        title={l.pauseTitle}
        description={fmt(l.pause, { groups: pausePrompt?.groups.join(", ") ?? "" })}
        confirmLabel={t.ops.apply}
        pending={apply.isPending}
        onConfirm={() => {
          if (pausePrompt) run(pausePrompt.input, true);
          setPausePrompt(null);
        }}
      />
    </div>
  );
}
