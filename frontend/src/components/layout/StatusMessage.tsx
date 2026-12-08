import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { cn } from "@/lib/utils";

export type Status = { kind: "info" | "success" | "error"; text: string } | null;

export function StatusMessage({ status, className }: { status: Status; className?: string }) {
  return (
    <AnimatePresence mode="wait">
      {status && (
        <motion.p
          key={status.text}
          role={status.kind === "error" ? "alert" : "status"}
          initial={{ opacity: 0, y: 4 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0 }}
          className={cn(
            "flex items-start gap-1.5 text-[13px] [overflow-wrap:anywhere]",
            status.kind === "error" && "text-destructive",
            status.kind === "success" && "text-success",
            status.kind === "info" && "text-muted-foreground",
            className,
          )}
        >
          {status.kind === "error" && <AlertCircle className="mt-0.5 size-4 shrink-0" />}
          {status.kind === "success" && <CheckCircle2 className="mt-0.5 size-4 shrink-0" />}
          {status.kind === "info" && <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin" />}
          <span>{status.text}</span>
        </motion.p>
      )}
    </AnimatePresence>
  );
}
