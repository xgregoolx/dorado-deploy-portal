import { Check, Circle, TriangleAlert } from "lucide-react";
import type { ApplyState } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { useT } from "@/i18n";

const VARIANT = { done: "success", partial: "warning", todo: "secondary" } as const;
const ICON = { done: Check, partial: TriangleAlert, todo: Circle } as const;

export function StateBadge({ state }: { state: ApplyState }) {
  const t = useT();
  const Icon = ICON[state];
  return (
    <Badge variant={VARIANT[state]}>
      <Icon />
      {t.ops.state[state]}
    </Badge>
  );
}
