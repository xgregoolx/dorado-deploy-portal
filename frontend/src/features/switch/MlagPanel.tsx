import { useState } from "react";
import { Trash2 } from "lucide-react";
import { type MlagRole, useMlagAction, useSwitchMlag } from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const ROLE_LABEL: Record<"master" | "backup", string> = { master: "Master", backup: "Backup" };

/** Panneau M-LAG : DFS-group, peer-link et membres M-LAG. Les Eth-Trunks peer-link
 * et membre se créent à partir des ports sélectionnés sur la façade. Le rôle
 * Master/Backup est dérivé de la priorité DFS-group comparée entre les baies. */
export function MlagPanel({ switchId, selected, mlagRole }: { switchId: string; selected: Set<string>; mlagRole?: MlagRole }) {
  const { data } = useSwitchMlag(switchId);
  const a = useMlagAction(switchId);
  const [dfsPrio, setDfsPrio] = useState("150");
  const [plTrunk, setPlTrunk] = useState("10");
  const [memTrunk, setMemTrunk] = useState("11");
  const [memId, setMemId] = useState("11");
  const ports = [...selected];
  const err = a.dfsGroup.error || a.peerLink.error || a.member.error || a.deleteTrunk.error || a.deleteDfs.error;

  return (
    <div className="flex flex-col gap-4 rounded-lg border bg-muted/20 p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">M-LAG / peer-link</h2>
          {mlagRole && <Badge variant={mlagRole === "master" ? "success" : "secondary"}>{ROLE_LABEL[mlagRole]}</Badge>}
        </div>
        <span className="text-xs text-muted-foreground">{ports.length} port{ports.length > 1 ? "s" : ""} sélectionné{ports.length > 1 ? "s" : ""} sur la façade</span>
      </div>

      {/* DFS-group */}
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">DFS-group — priorité</span>
          <Input className="w-28 font-mono" inputMode="numeric" value={dfsPrio} onChange={(e) => setDfsPrio(e.target.value)} />
        </div>
        <Button variant="outline" disabled={a.dfsGroup.isPending} onClick={() => a.dfsGroup.mutate({ group_id: 1, priority: Number(dfsPrio) })}>
          Créer DFS-group 1
        </Button>
        {data?.dfs_groups.map((g) => (
          <span key={g.group_id} className="flex items-center gap-2 rounded-md bg-accent px-2 py-1 text-xs">
            DFS-group {g.group_id} · prio {g.priority}
            <button aria-label="Supprimer DFS-group" onClick={() => a.deleteDfs.mutate(Number(g.group_id))}>
              <Trash2 className="size-3.5 text-destructive" />
            </button>
          </span>
        ))}
      </div>

      {/* Peer-link */}
      <div className="flex flex-wrap items-end gap-3 border-t pt-3">
        <div className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">Peer-link — Eth-Trunk</span>
          <Input className="w-24 font-mono" inputMode="numeric" value={plTrunk} onChange={(e) => setPlTrunk(e.target.value)} />
        </div>
        <Button
          disabled={!ports.length || a.peerLink.isPending}
          onClick={() => a.peerLink.mutate({ trunk_id: Number(plTrunk), members: ports })}
        >
          Créer peer-link avec {ports.length} port{ports.length > 1 ? "s" : ""}
        </Button>
      </div>

      {/* Membre M-LAG */}
      <div className="flex flex-wrap items-end gap-3 border-t pt-3">
        <div className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">Membre — Eth-Trunk</span>
          <Input className="w-24 font-mono" inputMode="numeric" value={memTrunk} onChange={(e) => setMemTrunk(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">M-LAG id</span>
          <Input className="w-24 font-mono" inputMode="numeric" value={memId} onChange={(e) => setMemId(e.target.value)} />
        </div>
        <Button
          disabled={!ports.length || a.member.isPending}
          onClick={() => a.member.mutate({ trunk_id: Number(memTrunk), mlag_id: Number(memId), members: ports })}
        >
          Créer membre M-LAG avec {ports.length} port{ports.length > 1 ? "s" : ""}
        </Button>
      </div>

      {/* Eth-Trunks existants */}
      {data && data.eth_trunks.length > 0 && (
        <ul className="divide-y rounded-lg border">
          {data.eth_trunks.map((t) => (
            <li key={t.name} className="flex items-center justify-between px-3 py-2 text-sm">
              <span className="font-mono">
                {t.name} ·{" "}
                <span className={t.oper_status === "up" ? "text-green-600" : "text-muted-foreground"}>{t.oper_status ?? "down"}</span>
              </span>
              <Button variant="ghost" size="sm" aria-label={`Supprimer ${t.name}`} onClick={() => a.deleteTrunk.mutate(t.name)}>
                <Trash2 className="size-4 text-destructive" />
              </Button>
            </li>
          ))}
        </ul>
      )}

      <p className="text-xs text-muted-foreground">
        M-LAG nécessite la 2ᵉ baie pour l'état « up » (peer-link, dual-active). Config appliquée en CLI, état lu en NETCONF.
      </p>
      {err && <p className="text-sm text-destructive">{err instanceof Error ? err.message : "échec"}</p>}
    </div>
  );
}
