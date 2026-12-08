import { CircleCheck, CircleX, Download, ExternalLink, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { inspectionReportUrl } from "@/api/queries";
import type { InspectionSummary, InspectStatus } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { cn, fmt } from "@/lib/utils";

const COUNT_ORDER: InspectStatus[] = ["NOTPASS", "NOCHECK", "WARNING", "PASS", "NOSUPPORT", "DISABLED"];
export const STATUS_VARIANT = {
  PASS: "success",
  NOTPASS: "destructive",
  WARNING: "warning",
  NOCHECK: "destructive",
  NOSUPPORT: "secondary",
  DISABLED: "outline",
} as const satisfies Record<InspectStatus, string>;

/** Vert : bandeau retiré ; orange : 100 % mais appel de fin absent ou refusé ; rouge : non conforme. */
function tone(r: InspectionSummary): "ok" | "warn" | "ko" {
  if (!r.passed) return "ko";
  return r.finish.sent && r.finish.success ? "ok" : "warn";
}

function Verdict({ result }: { result: InspectionSummary }) {
  const t = useT();
  const v = t.inspection.verdict;
  const kind = tone(result);
  const Icon = kind === "ok" ? CircleCheck : kind === "warn" ? TriangleAlert : CircleX;
  let text: string = fmt(v.failed, { rate: result.pass_rate });
  if (kind === "ok") text = v.removed;
  else if (kind === "warn") text = result.finish.requested ? fmt(v.notRemoved, { detail: result.finish.detail }) : v.passed;
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
      <div
        className={cn(
          "flex items-baseline gap-1 text-5xl font-semibold tracking-tight tabular-nums",
          kind === "ok" ? "text-success" : kind === "warn" ? "text-warning" : "text-destructive",
        )}
      >
        {result.pass_rate}
        <span className="text-2xl">%</span>
      </div>
      <div className="min-w-0 flex-1">
        <p className="flex items-start gap-2 text-[15px] font-medium">
          <Icon className={cn("mt-0.5 size-4 shrink-0", kind === "ok" ? "text-success" : kind === "warn" ? "text-warning" : "text-destructive")} />
          <span className="[overflow-wrap:anywhere]">{text}</span>
        </p>
        {result.passed && !result.finish.requested && <p className="mt-1 text-xs text-muted-foreground">{t.inspection.notRequested}</p>}
        <p className="mt-1 text-xs text-muted-foreground">
          {result.device.model} · {result.device.full_version || result.device.version} · {result.started.slice(0, 19).replace("T", " ")} ·{" "}
          {result.peers.length ? fmt(t.inspection.peers, { sn: result.peers.join(", ") }) : t.inspection.noPeer}
        </p>
      </div>
    </div>
  );
}

function ItemList({ title, items, variant }: { title: string; items: { id: string; status?: InspectStatus; message: string }[]; variant: "destructive" | "warning" }) {
  const t = useT();
  if (!items.length) return null;
  return (
    <div>
      <h4 className="mb-2 text-[13px] font-medium">{title}</h4>
      <ul className="divide-y rounded-lg border">
        {items.map((it) => (
          <li key={it.id} className="flex flex-col gap-1 px-3 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={it.status ? STATUS_VARIANT[it.status] : variant}>{t.inspection.status[it.status ?? "WARNING"]}</Badge>
              <span className="font-mono text-xs [overflow-wrap:anywhere]">{it.id}</span>
            </div>
            {it.message && <p className="whitespace-pre-line text-xs text-muted-foreground [overflow-wrap:anywhere]">{it.message}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function InspectionResult({ bay, result }: { bay: string; result: InspectionSummary }) {
  const t = useT();
  const k = t.inspection;
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="flex flex-col gap-5">
      <Verdict result={result} />
      <div className="flex flex-wrap gap-1.5">
        {COUNT_ORDER.filter((s) => result.counts[s]).map((s) => (
          <Badge key={s} variant={STATUS_VARIANT[s]}>
            <span className="tabular-nums">{result.counts[s]}</span> {k.counts[s]}
          </Badge>
        ))}
      </div>
      <ItemList title={fmt(k.blocking, { n: result.blocking.length })} items={result.blocking} variant="destructive" />
      <ItemList title={fmt(k.warnings, { n: result.warnings.length })} items={result.warnings} variant="warning" />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" asChild>
          <a href={inspectionReportUrl(bay, result.id)} target="_blank" rel="noreferrer">
            <ExternalLink />
            {k.report}
          </a>
        </Button>
        <Button size="sm" variant="ghost" asChild>
          <a href={inspectionReportUrl(bay, result.id, true)}>
            <Download />
            {k.download}
          </a>
        </Button>
      </div>
    </motion.div>
  );
}
