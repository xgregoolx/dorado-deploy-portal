import { FileKey2, Loader2, Upload, X } from "lucide-react";
import { useRef, useState } from "react";
import { useProjectLicense } from "@/api/queries";
import type { Project, ProjectBay } from "@/api/types";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { Section } from "./Section";

function LicenseSlot({ bay }: { bay: ProjectBay }) {
  const t = useT();
  const l = t.project.licenses;
  const mutation = useProjectLicense();
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const send = (file: File | null) => {
    setError(null);
    mutation.mutate({ bay: bay.id, file }, { onError: (e) => setError(e.message) });
  };
  return (
    <div className="flex flex-col gap-2 rounded-lg border p-3">
      <div className="flex items-center gap-2">
        <FileKey2 className="size-4 text-muted-foreground" />
        <span className="font-medium">{bay.code || bay.id}</span>
      </div>
      {bay.license ? (
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1 text-[13px]">
            <div className="truncate font-mono text-xs" title={bay.license.file}>{bay.license.file}</div>
            <div className="text-xs text-muted-foreground">
              ESN <span className="font-mono">{bay.license.esn}</span>
            </div>
          </div>
          <Button type="button" variant="ghost" size="icon-sm" aria-label={l.remove} title={l.remove} disabled={mutation.isPending} onClick={() => send(null)}>
            {mutation.isPending ? <Loader2 className="animate-spin" /> : <X />}
          </Button>
        </div>
      ) : (
        <Button type="button" variant="outline" size="sm" className="self-start" disabled={mutation.isPending} onClick={() => input.current?.click()}>
          {mutation.isPending ? <Loader2 className="animate-spin" /> : <Upload />}
          {l.upload}
        </Button>
      )}
      <input
        ref={input}
        type="file"
        accept=".dat"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) send(file);
        }}
      />
      {error && <p className="text-xs text-destructive [overflow-wrap:anywhere]">{error}</p>}
    </div>
  );
}

/** Licences déposées dès la page Projet : une par baie active, l'ESN du
 * fichier sert à reconnaître la baie lorsque les deux répondent sur l'IP d'usine. */
export function LicensesSection({ project }: { project: Project }) {
  const t = useT();
  return (
    <Section id="licenses" title={t.project.licenses.title} description={t.project.licenses.hint} delay={0.06}>
      <div className="grid gap-3 md:grid-cols-2">
        {project.bays.slice(0, project.bay_count).map((bay) => (
          <LicenseSlot key={bay.id} bay={bay} />
        ))}
      </div>
    </Section>
  );
}
