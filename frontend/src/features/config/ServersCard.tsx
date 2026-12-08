import { Check, Clock, Globe, Loader2, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useSetServers } from "@/api/queries";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";

const same = (a: string[], b: string[]) => a.length === b.length && a.every((v, i) => v === b[i]);

/** NTP (2 serveurs) ou DNS (3 serveurs) : état de la baie, valeur du projet, application. */
export function ServersCard({
  bay,
  kind,
  current,
  project,
  disabled,
}: {
  bay: string;
  kind: "ntp" | "dns";
  current: string[];
  project: string[];
  /** NTP : désactivé sur la baie malgré des serveurs déclarés. */
  disabled?: boolean;
}) {
  const t = useT();
  const labels = t.config[kind];
  const size = kind === "ntp" ? 2 : 3;
  const initial = project.length ? project : current;
  const [values, setValues] = useState<string[]>(() => Array.from({ length: size }, (_, i) => initial[i] ?? ""));
  const [status, setStatus] = useState<Status>(null);
  const mutation = useSetServers(bay, kind);
  const matches = project.length > 0 && same(current, project) && !disabled;

  const apply = () => {
    setStatus({ kind: "info", text: t.ops.applying });
    mutation.mutate(values.map((v) => v.trim()).filter(Boolean), {
      onSuccess: () => setStatus({ kind: "success", text: labels.done }),
      onError: (e) => setStatus({ kind: "error", text: e.message }),
    });
  };

  const Icon = kind === "ntp" ? Clock : Globe;
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2">
          <Icon className="size-4 text-muted-foreground" />
          {labels.title}
        </CardTitle>
        {project.length > 0 &&
          (matches ? (
            <Badge variant="success">
              <Check />
              {t.config.matches}
            </Badge>
          ) : (
            <Badge variant="warning">
              <TriangleAlert />
              {t.config.differs}
            </Badge>
          ))}
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
          <dt className="text-muted-foreground">{labels.current}</dt>
          <dd className="font-mono">
            {current.join(", ") || t.config.empty}
            {disabled && <span className="ml-2 font-sans text-xs text-warning">({t.config.ntp.disabled})</span>}
          </dd>
          <dt className="text-muted-foreground">{t.nav.project}</dt>
          <dd className="font-mono">{project.join(", ") || t.config.empty}</dd>
        </dl>
        <div className="grid gap-2 sm:grid-cols-3">
          {values.map((v, i) => (
            <Input
              key={i}
              aria-label={`${labels.title} ${i + 1}`}
              className="font-mono text-[13px]"
              inputMode="decimal"
              value={v}
              onChange={(e) => setValues((vs) => vs.map((x, j) => (j === i ? e.target.value : x)))}
            />
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm" onClick={apply} disabled={mutation.isPending}>
            {mutation.isPending && <Loader2 className="animate-spin" />}
            {labels.apply}
          </Button>
          <StatusMessage status={status} />
        </div>
      </CardContent>
    </Card>
  );
}
