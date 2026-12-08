import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { useDeleteDeclaredVlan, useUpsertVlan, useVlans } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Section } from "./Section";

/** Déclaration des VLANs du projet (VID + nom), sur la page d'accueil. Catalogue
 * global réutilisé par la page switch pour assigner les ports à un VLAN connu. */
export function VlansSection({ delay = 0 }: { delay?: number }) {
  const { data: vlans } = useVlans();
  const upsert = useUpsertVlan();
  const remove = useDeleteDeclaredVlan();
  const [vid, setVid] = useState("");
  const [name, setName] = useState("");

  const vidNum = Number(vid);
  const canAdd = Number.isInteger(vidNum) && vidNum >= 1 && vidNum <= 4094;

  const add = () => {
    if (!canAdd) return;
    upsert.mutate(
      { vid: vidNum, name: name.trim() },
      { onSuccess: () => { setVid(""); setName(""); } },
    );
  };

  return (
    <Section
      id="vlans"
      title="VLANs"
      description="Déclarez les VLANs réutilisés sur le réseau de stockage (VID + nom). Ils sont proposés à l'assignation des ports sur la page switch."
      delay={delay}
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="vlan-vid">VID (1–4094)</Label>
            <Input
              id="vlan-vid" className="w-28 font-mono" inputMode="numeric"
              value={vid} onChange={(e) => setVid(e.target.value)} placeholder="ex. 100"
              onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), add())}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="vlan-name">Nom</Label>
            <Input
              id="vlan-name" className="w-64"
              value={name} onChange={(e) => setName(e.target.value)} placeholder="ex. iSCSI-A"
              onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), add())}
            />
          </div>
          <Button type="button" disabled={!canAdd || upsert.isPending} onClick={add}>
            <Plus className="size-4" /> Ajouter
          </Button>
          {upsert.error && (
            <span className="text-sm text-destructive">{upsert.error instanceof Error ? upsert.error.message : "échec"}</span>
          )}
        </div>

        {vlans && vlans.length > 0 ? (
          <ul className="divide-y rounded-lg border">
            {vlans.map((v) => (
              <li key={v.vid} className="flex items-center justify-between px-3 py-2 text-sm">
                <span>
                  <span className="font-mono font-medium">VLAN {v.vid}</span>
                  {v.name ? <span className="text-muted-foreground"> · {v.name}</span> : null}
                </span>
                <Button
                  type="button" variant="ghost" size="sm"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(v.vid)}
                  aria-label={`Supprimer VLAN ${v.vid}`}
                >
                  <Trash2 className="size-4 text-destructive" />
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">Aucun VLAN déclaré pour l'instant.</p>
        )}
      </div>
    </Section>
  );
}
