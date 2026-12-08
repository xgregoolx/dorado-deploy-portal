import type { PortRole } from "@/api/types";
import { useT } from "@/i18n";
import { DISK_COLOR, type DiskState, ROLE_COLOR } from "./palette";

const DISK_STATES: DiskState[] = ["inPool", "free", "failed", "empty"];

function Swatch({ color, label, outline = false }: { color: string; label: string; outline?: boolean }) {
  return (
    <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
      <span className="size-2.5 rounded-sm" style={outline ? { border: "1px solid currentColor" } : { background: color }} />
      {label}
    </span>
  );
}

export function DiskLegend() {
  const t = useT();
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1">
      {DISK_STATES.map((s) => (
        <Swatch key={s} color={DISK_COLOR[s]} label={t.hardware.legend[s]} outline={s === "empty"} />
      ))}
    </div>
  );
}

export function PortLegend({ roles }: { roles: PortRole[] }) {
  const t = useT();
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1">
      {roles.map((r) => (
        <Swatch key={r} color={ROLE_COLOR[r]} label={t.hardware.roles[r]} />
      ))}
      <Swatch color="#4ee05a" label={t.hardware.legend.linkUp} />
    </div>
  );
}
