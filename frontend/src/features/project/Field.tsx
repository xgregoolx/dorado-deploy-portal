import { type ComponentProps, type ReactNode, useId } from "react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/** Libellé + champ texte, avec aide facultative. */
export function Field({
  label,
  hint,
  className,
  mono,
  ...input
}: { label: ReactNode; hint?: ReactNode; mono?: boolean } & ComponentProps<typeof Input>) {
  const id = useId();
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} className={cn(mono && "font-mono text-[13px]")} {...input} />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
