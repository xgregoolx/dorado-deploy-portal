import { RefreshCw } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useState, useMemo } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useProject, useProjectHasBackupFamily, useSaveProject } from "@/api/queries";
import type { Project } from "@/api/types";
import { PageHeader } from "@/components/layout/PageHeader";
import type { Status } from "@/components/layout/StatusMessage";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";
import { type Draft, draftFromProject, toInput } from "./draft";
import { ProgressCards } from "./ProgressCards";
import { ProjectActions } from "./ProjectActions";
import { LicensesSection } from "./LicensesSection";
import { PreflightSection } from "./PreflightSection";
import { VlansSection } from "./VlansSection";
import { BaysSection, CommonSection, NamingSection, NetworksSection, ReplicationSection, SiteSection, SwitchesSection } from "./sections";

function download(archiveId: string, withSecrets: boolean) {
  const a = document.createElement("a");
  a.href = `/api/project/files/${encodeURIComponent(archiveId)}?secrets=${withSecrets ? "1" : "0"}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function ProjectForm({ project, onSwitched, status, setStatus }: { project: Project; onSwitched: (s: Status) => void; status: Status; setStatus: (s: Status) => void }) {
  const t = useT();
  const save = useSaveProject();
  const [draft, setDraft] = useState<Draft>(() => draftFromProject(project));
  const [withSecrets, setWithSecrets] = useState(false);

  const update = useCallback((change: (d: Draft) => void) => {
    setDraft((d) => {
      const next = structuredClone(d);
      change(next);
      return next;
    });
  }, []);

  // OceanProtect (famille sauvegarde) n'a pas HyperMetro : option masquée, et on
  // repasse un éventuel choix « hypermetro » hérité à « aucune ».
  const backupFamily = useProjectHasBackupFamily(project);
  useEffect(() => {
    if (backupFamily && draft.replication === "hypermetro") update((d) => void (d.replication = "none"));
  }, [backupFamily, draft.replication, update]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setStatus({ kind: "info", text: t.project.actions.saving });
    save.mutate(toInput(draft), {
      onSuccess: ({ project: saved, archiveId }) => {
        setDraft(draftFromProject(saved));
        download(archiveId, withSecrets);
        setStatus({ kind: "success", text: fmt(t.project.actions.saved, { time: new Date().toLocaleTimeString() }) });
      },
      onError: (err) => setStatus({ kind: "error", text: err.message }),
    });
  };

  // Pools communs (par rôle) et pools propres à une baie (« rôle@baie »), 2e sous-réseau « rôle#2 ».
  const usage = {
    ...project.common.networks,
    ...Object.fromEntries(Object.entries(project.common.networks).flatMap(([r, net]) => (net.ft2 ? [[`${r}#2`, net.ft2]] : []))),
    ...Object.fromEntries(
      project.bays.flatMap((b) =>
        Object.entries(b.networks ?? {}).flatMap(([r, net]) => [
          [`${r}@${b.id}`, net],
          ...(net.ft2 ? [[`${r}#2@${b.id}`, net.ft2]] : []),
        ]),
      ),
    ),
  };
  // Modifications non enregistrées : le contrôle porte sur le projet enregistré.
  const dirty = useMemo(() => JSON.stringify(toInput(draft)) !== JSON.stringify(toInput(draftFromProject(project))), [draft, project]);
  const showReplication = draft.bay_count > 1 && draft.replication !== "none";

  return (
    <form onSubmit={submit} autoComplete="off" className="flex flex-col gap-5">
      <SiteSection draft={draft} update={update} backupFamily={backupFamily} />
      <BaysSection draft={draft} update={update} hasPassword={project.bays.map((b) => b.has_password)} />
      <LicensesSection project={project} />
      <CommonSection draft={draft} update={update} />
      <NetworksSection draft={draft} update={update} usage={usage} />
      {draft.network === "huawei" && <SwitchesSection draft={draft} update={update} hasPassword={project.network_params.has_password} />}
      <NamingSection draft={draft} update={update} />
      {showReplication && <ReplicationSection draft={draft} update={update} />}
      <PreflightSection dirty={dirty} />
      <ProjectActions
        saving={save.isPending}
        status={status}
        withSecrets={withSecrets}
        onWithSecretsChange={setWithSecrets}
        onSwitched={onSwitched}
      />
    </form>
  );
}

export function ProjectPage() {
  const t = useT();
  const qc = useQueryClient();
  const { data: project, isPending, error } = useProject();
  const [status, setStatus] = useState<Status>(null);
  // Change à chaque chargement / nouveau projet : le formulaire repart du projet reçu.
  const [generation, setGeneration] = useState(0);

  const onSwitched = (s: Status) => {
    setGeneration((g) => g + 1);
    setStatus(s);
  };

  return (
    <>
      <PageHeader
        title={t.project.title}
        description={t.project.subtitle}
        actions={
          <Button variant="outline" size="sm" onClick={() => void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "project" })}>
            <RefreshCw />
            {t.common.refresh}
          </Button>
        }
      />
      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {isPending || !project ? (
        <div className="grid gap-4 md:grid-cols-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-72" />
          ))}
        </div>
      ) : (
        <>
          <section className="mb-10">
            <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-muted-foreground">{t.project.progress}</h2>
            <ProgressCards key={generation} project={project} />
          </section>
          <ProjectForm key={generation} project={project} onSwitched={onSwitched} status={status} setStatus={setStatus} />
          {project.network !== "other" && (
            <div className="mt-5">
              <VlansSection />
            </div>
          )}
        </>
      )}
    </>
  );
}
