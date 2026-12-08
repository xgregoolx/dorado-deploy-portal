import { type ComponentProps, type ReactNode, useId } from "react";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

export function TextField({ label, className, ...input }: { label: ReactNode } & ComponentProps<typeof Input>) {
  const id = useId();
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} {...input} />
    </div>
  );
}

export function CheckField({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 text-[13px]">
      <Checkbox className="mt-0.5" checked={checked} onCheckedChange={(v) => onChange(v === true)} />
      <span>{children}</span>
    </label>
  );
}

/** Saisie de l'ESN avant une opération destructive : doit être recopié à l'identique. */
export function EsnConfirm({ esn, value, onChange }: { esn: string | null; value: string; onChange: (v: string) => void }) {
  const t = useT();
  const ok = Boolean(esn) && value.trim() === esn;
  return (
    <TextField
      label={
        <span className="flex flex-wrap items-center gap-x-2">
          {t.bayops.confirmEsn}
          {esn && <span className="select-all font-mono font-normal text-foreground">{esn}</span>}
        </span>
      }
      className="sm:col-span-2"
      autoComplete="off"
      spellCheck={false}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-invalid={value.length > 0 && !ok}
      style={{ fontFamily: "var(--font-mono)" }}
    />
  );
}

export function esnMatches(esn: string | null, value: string): boolean {
  return Boolean(esn) && value.trim() === esn;
}
