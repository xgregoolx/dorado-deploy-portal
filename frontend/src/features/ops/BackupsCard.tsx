import { Archive, Check, Download, FileUp, Loader2, Save } from "lucide-react";
import { motion } from "motion/react";
import { useRef, useState } from "react";
import { useBackupNow, useUploadBackup } from "@/api/queries";
import type { BackupSummary, BackupsResponse } from "@/api/types";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";

/** L'id contient « ESN/fichier » : le « / » reste tel quel dans l'URL (route <path:>). */
export function backupUrl(id: string): string {
  return `/api/bay-ops/backup/${id.split("/").map(encodeURIComponent).join("/")}`;
}

function BackupRow({ b, ownEsn, picked, onPick }: { b: BackupSummary; ownEsn: string | null; picked: boolean; onPick: () => void }) {
  const t = useT();
  const k = t.bayops.backups;
  if (b.error) return <li className="px-3 py-2 text-xs text-destructive">{b.id} : {b.error}</li>;
  const replication = b.hypermetro_domain ? `HyperMetro ${b.hypermetro_domain}` : b.remote_devices ? t.progress.remoteDevice : null;
  return (
    <li className={cn("flex flex-col gap-2 px-3 py-3 sm:flex-row sm:items-center", picked && "bg-primary/5")}>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] font-medium tabular-nums">{b.captured_at.replace("T", " ")}</span>
          {b.code && <Badge variant="secondary">{b.code}</Badge>}
          <span className="font-mono text-xs text-muted-foreground">{b.esn}</span>
          {ownEsn && b.esn !== ownEsn && <Badge variant="warning">{k.otherBay}</Badge>}
          {replication && <Badge>{replication}</Badge>}
        </div>
        <div className="mt-1 text-xs text-muted-foreground">
          MGMT {Object.values(b.mgmt).join(", ")} · {b.license ? k.license : <span className="text-warning">{k.noLicense}</span>} · pool {b.pool ?? "–"} ·{" "}
          {fmt(k.content, { lifs: b.lifs, hosts: b.hosts, groups: b.lun_groups, luns: b.luns })}
        </div>
      </div>
      <div className="flex shrink-0 gap-1.5">
        <Button size="sm" variant={picked ? "secondary" : "outline"} onClick={onPick}>
          {picked && <Check />}
          {k.pick}
        </Button>
        <Button size="icon-sm" variant="ghost" asChild>
          <a href={backupUrl(b.id)} aria-label={k.download} title={k.download}>
            <Download />
          </a>
        </Button>
      </div>
    </li>
  );
}

export function BackupsCard({
  bay,
  data,
  picked,
  onPick,
  busy,
}: {
  bay: string;
  data: BackupsResponse;
  picked: string;
  onPick: (id: string) => void;
  busy: boolean;
}) {
  const t = useT();
  const k = t.bayops.backups;
  const backupNow = useBackupNow(bay);
  const upload = useUploadBackup();
  const input = useRef<HTMLInputElement>(null);
  const [showAll, setShowAll] = useState(false);
  const [status, setStatus] = useState<Status>(null);
  const list = showAll ? data.all : data.backups;

  return (
    <Card>
      <CardHeader className="flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <CardTitle className="flex items-center gap-2">
          <Archive className="size-4 text-muted-foreground" />
          {k.title}
        </CardTitle>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
            <Checkbox checked={showAll} onCheckedChange={(v) => setShowAll(v === true)} />
            {k.showAll}
          </label>
          <input
            ref={input}
            type="file"
            accept=".json,application/json"
            className="sr-only"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (!file) return;
              upload.mutate(file, {
                onSuccess: ({ id }) => {
                  setShowAll(true);
                  onPick(id);
                  setStatus({ kind: "success", text: fmt(k.imported, { id }) });
                },
                onError: (err) => setStatus({ kind: "error", text: err.message }),
              });
            }}
          />
          <Button size="sm" variant="outline" onClick={() => input.current?.click()} disabled={upload.isPending}>
            <FileUp />
            {k.import}
          </Button>
          <Button
            size="sm"
            disabled={backupNow.isPending || busy}
            onClick={() =>
              backupNow.mutate(undefined, {
                onSuccess: ({ id }) => {
                  onPick(id);
                  setStatus({ kind: "success", text: fmt(k.saved, { id }) });
                },
                onError: (err) => setStatus({ kind: "error", text: err.message }),
              })
            }
          >
            {backupNow.isPending ? <Loader2 className="animate-spin" /> : <Save />}
            {k.now}
          </Button>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <StatusMessage status={status} />
        {list.length ? (
          <motion.ul layout className="max-h-[28rem] divide-y overflow-y-auto rounded-lg border">
            {list.map((b) => (
              <BackupRow key={b.id} b={b} ownEsn={data.esn} picked={picked === b.id} onPick={() => onPick(b.id)} />
            ))}
          </motion.ul>
        ) : (
          <p className="text-[13px] text-muted-foreground">{showAll ? k.noneAll : k.none}</p>
        )}
      </CardContent>
    </Card>
  );
}
