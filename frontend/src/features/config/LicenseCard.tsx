import { BadgeCheck, FileKey2, FileUp, KeyRound } from "lucide-react";
import { useRef, useState } from "react";
import { useLicenseImport } from "@/api/queries";
import type { ConfigStatus } from "@/api/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";

type Source = { file: File } | { candidate: string };

export function LicenseCard({ bay, license }: { bay: string; license: ConfigStatus["license"] }) {
  const t = useT();
  const l = t.config.license;
  const mutation = useLicenseImport(bay);
  const input = useRef<HTMLInputElement>(null);
  const [pending, setPending] = useState<Source | null>(null);
  const [status, setStatus] = useState<Status>(null);
  const name = (s: Source) => ("file" in s ? s.file.name : s.candidate);
  const active = license.active;
  const expiry = active?.features.map((f) => f.expires).filter(Boolean).sort()[0];

  const confirm = () => {
    if (!pending) return;
    const file = name(pending);
    mutation.mutate(pending, {
      onSuccess: () => setStatus({ kind: "success", text: fmt(l.done, { file }) }),
      onError: (e) => setStatus({ kind: "error", text: e.message }),
      onSettled: () => setPending(null),
    });
  };

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2">
          <KeyRound className="size-4 text-muted-foreground" />
          {l.title}
        </CardTitle>
        {active ? (
          <Badge variant="success">
            <BadgeCheck />
            {l.active}
          </Badge>
        ) : (
          <Badge variant="warning">{l.none}</Badge>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {active && (
          <div className="text-[13px]">
            <div className="font-mono text-xs text-muted-foreground">{fmt(l.serial, { serial: active.serial, date: active.created })}</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {active.features.map((f) => (
                <Badge key={f.id} variant={f.valid && f.enabled ? "secondary" : "outline"}>
                  {f.name}
                </Badge>
              ))}
            </div>
            <div className="mt-2 text-xs text-muted-foreground">
              {fmt(l.features, { n: active.features.length })}
              {expiry && ` · ${fmt(l.expires, { date: expiry })}`}
            </div>
          </div>
        )}
        <div>
          <div className="mb-2 text-xs font-medium text-muted-foreground">{l.candidates}</div>
          {license.candidates.length ? (
            <ul className="divide-y rounded-lg border">
              {license.candidates.map((c) => (
                <li key={c.path} className="flex items-center gap-2 px-3 py-2">
                  <FileKey2 className="size-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate font-mono text-xs">{c.name}</span>
                  <Button size="sm" variant="outline" onClick={() => setPending({ candidate: c.path })}>
                    {l.import}
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted-foreground">{fmt(l.noCandidate, { esn: license.esn })}</p>
          )}
        </div>
        <input
          ref={input}
          type="file"
          accept=".dat"
          className="sr-only"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) setPending({ file });
            e.target.value = "";
          }}
        />
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm" variant="outline" onClick={() => input.current?.click()}>
            <FileUp />
            {l.upload}
          </Button>
          <StatusMessage status={status} />
        </div>
      </CardContent>
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(o) => !o && setPending(null)}
        title={l.confirmTitle}
        description={pending ? fmt(l.confirm, { file: name(pending), esn: license.esn }) : ""}
        confirmLabel={l.import}
        onConfirm={confirm}
        pending={mutation.isPending}
      />
    </Card>
  );
}
