import { FileJson, FileUp, Download, Loader2 } from "lucide-react";
import { motion } from "motion/react";
import { useRef } from "react";
import { useArchives } from "@/api/queries";
import type { ProjectArchive } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onLoad: (source: { archiveId: string } | { file: File }) => void;
  pending: boolean;
  status: Status;
}

function ArchiveRow({ archive, onLoad, disabled }: { archive: ProjectArchive; onLoad: () => void; disabled: boolean }) {
  const t = useT();
  if (archive.error) return <li className="px-3 py-2 text-xs text-destructive">{archive.id} : {archive.error}</li>;
  return (
    <li className="flex items-center gap-3 px-3 py-2.5">
      <FileJson className="size-4 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[13px] font-medium">{archive.name || t.project.load.unnamed}</span>
          {archive.replication && <Badge variant="secondary">{t.replication[archive.replication]}</Badge>}
        </div>
        <div className="truncate text-xs text-muted-foreground">
          {(archive.saved_at ?? "").replace("T", " ")} · {(archive.bays ?? []).join(", ")} ·{" "}
          {fmt(t.project.load.summary, { hosts: archive.hosts ?? 0, groups: archive.lun_groups ?? 0 })}
        </div>
      </div>
      <Button variant="ghost" size="icon-sm" asChild>
        <a href={`/api/project/files/${encodeURIComponent(archive.id)}`} aria-label={t.common.file} title={t.common.file}>
          <Download />
        </a>
      </Button>
      <Button size="sm" variant="outline" onClick={onLoad} disabled={disabled}>
        {t.project.load.load}
      </Button>
    </li>
  );
}

export function LoadProjectDialog({ open, onOpenChange, onLoad, pending, status }: Props) {
  const t = useT();
  const archives = useArchives(open);
  const fileInput = useRef<HTMLInputElement>(null);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t.app.close} className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t.project.load.title}</DialogTitle>
          <DialogDescription>{t.project.load.hint}</DialogDescription>
        </DialogHeader>

        <div>
          <h3 className="mb-2 text-[13px] font-medium">{t.project.load.fromFile}</h3>
          <input
            ref={fileInput}
            type="file"
            accept=".json,application/json"
            className="sr-only"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) onLoad({ file });
              e.target.value = "";
            }}
          />
          <button
            type="button"
            disabled={pending}
            onClick={() => fileInput.current?.click()}
            className="flex w-full items-center justify-center gap-2 rounded-lg border border-dashed py-5 text-[13px] text-muted-foreground transition-colors hover:border-ring/50 hover:bg-accent/50 hover:text-foreground disabled:opacity-50"
          >
            {pending ? <Loader2 className="size-4 animate-spin" /> : <FileUp className="size-4" />}
            {t.project.load.chooseFile}
          </button>
        </div>

        <div>
          <h3 className="mb-2 text-[13px] font-medium">{t.project.load.archives}</h3>
          <div className="max-h-80 overflow-y-auto rounded-lg border">
            {archives.isPending ? (
              <div className="space-y-2 p-3">
                <Skeleton className="h-9 w-full" />
                <Skeleton className="h-9 w-full" />
              </div>
            ) : archives.data?.length ? (
              <motion.ul className="divide-y" initial="hidden" animate="show" variants={{ show: { transition: { staggerChildren: 0.03 } } }}>
                {archives.data.map((a) => (
                  <motion.div key={a.id} variants={{ hidden: { opacity: 0, y: 4 }, show: { opacity: 1, y: 0 } }}>
                    <ArchiveRow archive={a} disabled={pending} onLoad={() => onLoad({ archiveId: a.id })} />
                  </motion.div>
                ))}
              </motion.ul>
            ) : (
              <p className="p-3 text-[13px] text-muted-foreground">{t.project.load.noArchive}</p>
            )}
          </div>
        </div>
        <StatusMessage status={status} />
      </DialogContent>
    </Dialog>
  );
}
