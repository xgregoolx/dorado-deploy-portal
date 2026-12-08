import { PlayCircle, SearchCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";

export function RunControls({ onCheck, onRun, disabled, runDisabled }: { onCheck: () => void; onRun: () => void; disabled: boolean; runDisabled: boolean }) {
  const t = useT();
  return (
    <div className="flex flex-wrap gap-2">
      <Button variant="outline" size="sm" onClick={onCheck} disabled={disabled}>
        <SearchCheck />
        {t.repl.check}
      </Button>
      <Button size="sm" onClick={onRun} disabled={disabled || runDisabled}>
        <PlayCircle />
        {t.repl.run}
      </Button>
    </div>
  );
}
