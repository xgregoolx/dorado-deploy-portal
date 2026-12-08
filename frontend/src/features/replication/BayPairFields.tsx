import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import type { ProjectBay } from "@/api/types";

/** Choix des deux baies d'une liaison (locale/distante ou primaire/secondaire). */
export function BayPairFields({
  bays,
  value,
  onChange,
  labels,
}: {
  bays: ProjectBay[];
  value: { local: string; remote: string };
  onChange: (value: { local: string; remote: string }) => void;
  labels: { local: string; remote: string };
}) {
  return (
    <>
      {(["local", "remote"] as const).map((side) => (
        <div key={side} className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={`pair-${side}`}>{labels[side]}</Label>
          <Select id={`pair-${side}`} value={value[side]} onChange={(e) => onChange({ ...value, [side]: e.target.value })}>
            {bays.map((b) => (
              <option key={b.id} value={b.id}>
                {b.code} ({b.ip})
              </option>
            ))}
          </Select>
        </div>
      ))}
    </>
  );
}
