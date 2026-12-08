import { FilePlus2, FolderOpen, Loader2, Save } from "lucide-react";
import { useState } from "react";
import { useSwitchProject } from "@/api/queries";
import type { ProjectSwitchResult } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { StatusMessage, type Status } from "@/components/layout/StatusMessage";
import { useT } from "@/i18n";
import { fmt } from "@/lib/utils";
import { LoadProjectDialog } from "./LoadProjectDialog";
import { NewProjectDialog } from "./NewProjectDialog";

/** Barre collée en bas de la page : enregistrer, charger, nouveau projet. */
export function ProjectActions({
  saving,
  status,
  withSecrets,
  onWithSecretsChange,
  onSwitched,
}: {
  saving: boolean;
  status: Status;
  withSecrets: boolean;
  onWithSecretsChange: (value: boolean) => void;
  onSwitched: (message: Status) => void;
}) {
  const t = useT();
  const switcher = useSwitchProject();
  const [dialog, setDialog] = useState<"load" | "new" | null>(null);
  const [dialogStatus, setDialogStatus] = useState<Status>(null);

  const run = (source: Parameters<typeof switcher.mutate>[0], verb: string) => {
    setDialogStatus({ kind: "info", text: t.common.loading });
    switcher.mutate(source, {
      onSuccess: (result: ProjectSwitchResult) => {
        const missing = result.missing_passwords ?? [];
        setDialog(null);
        setDialogStatus(null);
        onSwitched({
          kind: "success",
          text: fmt(verb, { id: result.archived }) + (missing.length ? ` ${fmt(t.project.actions.missingPasswords, { bays: missing.join(", ") })}` : ""),
        });
      },
      onError: (e) => setDialogStatus({ kind: "error", text: e.message }),
    });
  };

  const open = (which: "load" | "new") => {
    setDialogStatus(null);
    setDialog(which);
  };

  return (
    <>
      <div className="sticky bottom-0 z-30 -mx-4 mt-8 border-t bg-background/80 px-4 py-3 backdrop-blur-xl sm:-mx-6 sm:px-6 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Button type="submit" disabled={saving}>
            {saving ? <Loader2 className="animate-spin" /> : <Save />}
            {t.project.actions.save}
          </Button>
          <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
            <Checkbox checked={withSecrets} onCheckedChange={(v) => onWithSecretsChange(v === true)} />
            {t.project.actions.withSecrets}
          </label>
          <div className="flex gap-2 sm:ml-auto">
            <Button variant="outline" onClick={() => open("load")}>
              <FolderOpen />
              {t.project.actions.load}
            </Button>
            <Button variant="destructive-outline" onClick={() => open("new")}>
              <FilePlus2 />
              {t.project.actions.new}
            </Button>
          </div>
          <StatusMessage status={status} className="w-full" />
        </div>
      </div>
      <LoadProjectDialog
        open={dialog === "load"}
        onOpenChange={(o) => setDialog(o ? "load" : null)}
        onLoad={(source) => run(source, t.project.actions.loaded)}
        pending={switcher.isPending}
        status={dialogStatus}
      />
      <NewProjectDialog
        open={dialog === "new"}
        onOpenChange={(o) => setDialog(o ? "new" : null)}
        onConfirm={(topology, network) => run({ topology, network }, t.project.actions.created)}
        pending={switcher.isPending}
        status={dialogStatus}
      />
    </>
  );
}
