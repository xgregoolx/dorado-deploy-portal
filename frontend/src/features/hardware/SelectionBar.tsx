import { Plus, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { Port } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";
import { portShortName } from "./lif-name";

export function SelectionBar({
  ports,
  multi,
  onMultiChange,
  onClear,
  onAssign,
}: {
  ports: Port[];
  multi: boolean;
  onMultiChange: (multi: boolean) => void;
  onClear: () => void;
  onAssign: () => void;
}) {
  const t = useT();
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">{t.assign.selectHint}</p>
        <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
          <Checkbox checked={multi} onCheckedChange={(v) => onMultiChange(v === true)} />
          {t.assign.multi}
        </label>
      </div>
      <AnimatePresence>
        {ports.length > 0 && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            className="overflow-hidden"
          >
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-warning/40 bg-warning/10 p-2.5">
              <span className="text-[13px] font-medium">{fmt(t.assign.selected, { n: ports.length })}</span>
              <div className="flex min-w-0 flex-1 flex-wrap gap-1">
                {ports.map((p) => (
                  <Badge key={p.id} variant="outline" className="font-mono">
                    {portShortName(p)}
                  </Badge>
                ))}
              </div>
              <Button size="sm" variant="ghost" onClick={onClear}>
                <X />
                {t.assign.clear}
              </Button>
              <Button size="sm" onClick={onAssign}>
                <Plus />
                {t.assign.open}
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
