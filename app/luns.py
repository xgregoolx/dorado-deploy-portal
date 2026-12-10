"""LUN, groupes de LUN et mapping déclarés dans le projet, et leur
application sur les baies (onglet « LUN et mapping » de la page baie).

Un groupe de LUN du projet : nom, groupe de hosts à mapper (optionnel),
liste de LUN (nom, taille en Gio, thin), baies cibles et, en HyperMetro,
`hypermetro=True` : les LUN sont créées à l'identique sur les deux baies et
appairées dans le domaine HyperMetro.

Ordre d'application (idempotent, ne supprime ni ne redimensionne rien) :
  1. LUN et groupe de LUN sur chaque baie ciblée ;
  2. HyperMetro : paires créées depuis la première baie du projet, sans
     synchronisation initiale (LUN neuves) ;
  2b. HyperMetro avec groupe de cohérence : groupe créé dans le domaine et
     paires ajoutées (I/O cohérentes entre LUN d'une même application) ;
  2c. HyperReplication (`rep_mode` "sync" ou "async") : LUN créées sur les
     deux baies, paires de réplication depuis la première (primaire) vers la
     seconde, groupe de cohérence de réplication optionnel ;
  3. mapping groupe de LUN -> groupe de hosts sur chaque baie. En HyperMetro
     il n'est fait qu'une fois toutes les paires créées, pour que les hosts
     ne voient jamais deux LUN différentes sous le même nom. En
     HyperReplication, la baie secondaire (LUN en lecture seule) n'est mappée
     que si `map_secondary` (hosts de secours).
"""

import json
import re

from app.dorado_api import DoradoAPI, DoradoAPIError

_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,255}$")
MAX_GIB = 256 * 1024
PAUSED = "41"
REP_MODES = {"sync": DoradoAPI.REPLICATION_SYNC, "async": DoradoAPI.REPLICATION_ASYNC}
REP_STATUS = {"1": "Normal", "23": "Synchronisation", "33": "À récupérer", "34": "Interrompue", "26": "Scindée",
              "35": "Invalide", "110": "Standby", "118": "Lien air gap coupé"}
PAIR_STATUS = {"1": "Normal", "23": "Synchronisation", "100": "À synchroniser", "41": "En pause",
               "94": "En défaut", "93": "Démarrage forcé", "35": "Invalide", "0": "Inconnu"}


class LunError(ValueError):
    pass


def validate_lun_groups(groups, bay_ids, replication):
    out, group_names, lun_names = [], set(), set()
    for g in groups or []:
        name = str(g.get("name") or "").strip()
        if not _NAME_RE.match(name):
            raise LunError(f"Nom de groupe de LUN invalide : « {name} » (lettres, chiffres, _ - .)")
        if name.lower() in group_names:
            raise LunError(f"Groupe de LUN en double : {name}")
        group_names.add(name.lower())
        host_group = str(g.get("host_group") or "").strip()
        if host_group and not _NAME_RE.match(host_group):
            raise LunError(f"{name} : nom de groupe de hosts invalide « {host_group} »")
        hypermetro = bool(g.get("hypermetro"))
        if hypermetro and (replication != "hypermetro" or len(bay_ids) < 2):
            raise LunError(f"{name} : HyperMetro demandé alors que le projet n'est pas en HyperMetro sur deux baies")
        rep_mode = str(g.get("rep_mode") or "")
        if rep_mode not in ("", *REP_MODES):
            raise LunError(f"{name} : mode de réplication inconnu « {rep_mode} »")
        if rep_mode and (replication != "hyperreplication" or len(bay_ids) < 2):
            raise LunError(f"{name} : HyperReplication demandée alors que le projet n'est pas en HyperReplication sur deux baies")
        rpo_s = None
        if rep_mode == "async":
            try:
                rpo_s = int(g.get("rpo_s") or 60)
            except (TypeError, ValueError):
                raise LunError(f"{name} : période de synchronisation invalide")
            if not (3 <= rpo_s <= 59 or (rpo_s % 60 == 0 and 60 <= rpo_s <= 1440 * 60)):
                raise LunError(f"{name} : période de 3 à 59 s, ou multiple de 60 s jusqu'à 1440 min")
        replicated = hypermetro or bool(rep_mode)
        cg = str(g.get("consistency_group") or "").strip() if replicated else ""
        if cg and not _NAME_RE.match(cg):
            raise LunError(f"{name} : nom de groupe de cohérence invalide « {cg} »")
        bays = list(bay_ids) if replicated else [b for b in (g.get("bays") or []) if b in bay_ids]
        if not bays:
            raise LunError(f"{name} : choisir au moins une baie")
        luns = []
        for lun in g.get("luns") or []:
            lname = str(lun.get("name") or "").strip()
            if not _NAME_RE.match(lname):
                raise LunError(f"{name} : nom de LUN invalide « {lname} »")
            if lname.lower() in lun_names:
                raise LunError(f"LUN en double : {lname}")
            lun_names.add(lname.lower())
            try:
                size = int(lun.get("size_gib"))
            except (TypeError, ValueError):
                raise LunError(f"{lname} : taille invalide")
            if not 1 <= size <= MAX_GIB:
                raise LunError(f"{lname} : taille hors plage (1 à {MAX_GIB} Gio)")
            luns.append({"name": lname, "size_gib": size})
        if not luns:
            raise LunError(f"{name} : au moins une LUN")
        out.append({"name": name, "host_group": host_group, "hypermetro": hypermetro,
                    "rep_mode": rep_mode, "rpo_s": rpo_s, "map_secondary": bool(rep_mode and g.get("map_secondary")),
                    "consistency_group": cg, "bays": bays, "luns": luns})
    return out


def _gib(sectors):
    try:
        return round(int(sectors) / DoradoAPI.SECTORS_PER_GIB, 2)
    except (TypeError, ValueError):
        return None


class _BayView:
    """Lecture d'une baie, une fois par appel."""

    def __init__(self, api):
        self.api = api
        self.luns = {l["NAME"]: l for l in api.get_luns()}
        self.groups = {g["NAME"]: g for g in api.get_lun_groups()}
        self.host_groups = {g["NAME"]: g for g in api.get_host_groups()}
        self.pools = api.get_storage_pools() or []
        self._members, self._mappings = {}, {}
        self.created = set()
        try:
            self.pairs = api.get_hypermetro_pairs()
            self.cgs = {c["NAME"]: c for c in api.get_hypermetro_cgs()}
        except DoradoAPIError:
            self.pairs, self.cgs = [], {}
        try:
            self.rep_pairs = api.get_replication_pairs()
            self.rep_cgs = {c["NAME"]: c for c in api.get_replication_cgs()}
        except DoradoAPIError:
            self.rep_pairs, self.rep_cgs = [], {}

    def members(self, group):
        if group not in self._members:
            g = self.groups.get(group)
            self._members[group] = {l["ID"] for l in self.api.get_group_luns(g["ID"])} if g else set()
        return self._members[group]

    def mapped_host_groups(self, group):
        if group not in self._mappings:
            g = self.groups.get(group)
            maps = self.api.get_lun_group_mappings(g["ID"]) if g else []
            self._mappings[group] = {m.get("hostGroupName") for m in maps if m.get("hostGroupName")}
        return self._mappings[group]

    def pair_for(self, lun_name):
        return next((p for p in self.pairs if lun_name in (p.get("LOCALOBJNAME"), p.get("REMOTEOBJNAME"))), None)

    def rep_pair_for(self, lun_name):
        return next((p for p in self.rep_pairs if lun_name in (p.get("LOCALRESNAME"), p.get("REMOTERESNAME"))), None)


def _in_cg(pair):
    return str(pair.get("ISINCG")).lower() == "true"


def _pair_info(g, view, lun_name):
    if g["hypermetro"]:
        pair = view.pair_for(lun_name)
        if not pair:
            return None
        return {"kind": "HM", "id": pair["ID"], "status": PAIR_STATUS.get(pair.get("RUNNINGSTATUS"), pair.get("RUNNINGSTATUS")),
                "normal": pair.get("RUNNINGSTATUS") == "1", "cg": pair.get("CGNAME") if _in_cg(pair) else ""}
    if g.get("rep_mode"):
        pair = view.rep_pair_for(lun_name)
        if not pair:
            return None
        mode = "sync" if pair.get("REPLICATIONMODEL") == DoradoAPI.REPLICATION_SYNC else "async"
        return {"kind": "HR", "id": pair["ID"], "status": REP_STATUS.get(pair.get("RUNNINGSTATUS"), pair.get("RUNNINGSTATUS")),
                "normal": pair.get("RUNNINGSTATUS") == "1", "cg": pair.get("CGNAME") if _in_cg(pair) else "",
                "mode": mode, "mode_ok": mode == g["rep_mode"],
                "primary": str(pair.get("ISPRIMARY")).lower() == "true",
                "period_s": int(pair["TIMINGVAL"]) if mode == "async" and str(pair.get("TIMINGVAL") or "").isdigit() else None}
    return None


def bay_status(api, groups, bay_id):
    view = _BayView(api)
    out = []
    for g in groups:
        if bay_id not in g["bays"]:
            continue
        group_exists = g["name"] in view.groups
        luns = []
        for lun in g["luns"]:
            real = view.luns.get(lun["name"])
            luns.append({
                "name": lun["name"], "size_gib": lun["size_gib"], "exists": real is not None,
                "real_gib": _gib(real.get("CAPACITY")) if real else None,
                "size_ok": real is not None and _gib(real.get("CAPACITY")) == lun["size_gib"],
                "in_group": real is not None and real["ID"] in view.members(g["name"]),
                "wwn": real.get("WWN") if real else "",
                "pair": _pair_info(g, view, lun["name"]),
            })
        mapped = bool(g["host_group"]) and g["host_group"] in view.mapped_host_groups(g["name"])
        secondary = bool(g.get("rep_mode")) and bay_id != g["bays"][0]
        map_required = bool(g["host_group"]) and (not secondary or g.get("map_secondary"))
        cg = None
        if g.get("consistency_group"):
            real_cg = (view.rep_cgs if g.get("rep_mode") else view.cgs).get(g["consistency_group"])
            labels = REP_STATUS if g.get("rep_mode") else PAIR_STATUS
            cg = {"name": g["consistency_group"], "exists": real_cg is not None,
                  "status": labels.get(real_cg.get("RUNNINGSTATUS"), real_cg.get("RUNNINGSTATUS")) if real_cg else None,
                  "normal": bool(real_cg) and real_cg.get("RUNNINGSTATUS") == "1",
                  "pairs_in": sum(1 for l in luns if l["pair"] and l["pair"]["cg"] == g["consistency_group"])}
        ok = group_exists and all(l["exists"] and l["size_ok"] and l["in_group"] for l in luns) \
            and (mapped or not map_required) \
            and (not (g["hypermetro"] or g.get("rep_mode")) or all(l["pair"] for l in luns)) \
            and (cg is None or (cg["exists"] and cg["pairs_in"] == len(luns)))
        out.append({
            "name": g["name"], "group_exists": group_exists, "luns": luns,
            "host_group": g["host_group"], "host_group_exists": g["host_group"] in view.host_groups,
            "mapped": mapped, "map_required": map_required, "role": ("secondaire" if secondary else "primaire") if g.get("rep_mode") else "",
            "consistency_group": cg,
            "state": "done" if ok else ("partial" if group_exists or any(l["exists"] for l in luns) else "todo"),
        })
    declared = {l["name"] for g in groups for l in g["luns"]}
    return {
        "groups": out,
        "pools": [{"id": p["ID"], "name": p["NAME"], "free_gib": _gib(p.get("USERFREECAPACITY"))} for p in view.pools],
        "other_luns": [{"name": n, "size_gib": _gib(l.get("CAPACITY")), "id": l["ID"]}
                       for n, l in view.luns.items() if n not in declared],
        "host_groups": sorted(view.host_groups),
    }


def _ensure_luns(view, group, log):
    """Étape 1 sur une baie : LUN + groupe de LUN + appartenance."""
    if not view.pools:
        log["errors"].append("aucun storage pool sur la baie")
        return False
    pool_id = view.pools[0]["ID"]
    ok = True
    for lun in group["luns"]:
        real = view.luns.get(lun["name"])
        if real is None:
            try:
                real = view.api.create_lun(lun["name"], pool_id, lun["size_gib"] * DoradoAPI.SECTORS_PER_GIB)
                view.luns[lun["name"]] = real
                view.created.add(lun["name"])
                log["actions"].append(f"LUN {lun['name']} créée ({lun['size_gib']} Gio)")
            except DoradoAPIError as e:
                log["errors"].append(f"LUN {lun['name']} : {e}")
                ok = False
                continue
        elif _gib(real.get("CAPACITY")) != lun["size_gib"]:
            log["errors"].append(f"LUN {lun['name']} existe avec {_gib(real.get('CAPACITY'))} Gio "
                                 f"(projet : {lun['size_gib']}) : non modifiée")
            ok = False
    g = view.groups.get(group["name"])
    if g is None:
        g = view.api.create_lun_group(group["name"])
        view.groups[group["name"]] = g
        view._members[group["name"]] = set()
        log["actions"].append(f"groupe de LUN {group['name']} créé")
    members = view.members(group["name"])
    for lun in group["luns"]:
        real = view.luns.get(lun["name"])
        if real and real["ID"] not in members:
            view.api.add_lun_to_group(g["ID"], real["ID"])
            members.add(real["ID"])
            log["actions"].append(f"{lun['name']} ajoutée au groupe")
    return ok


def _ensure_cg(view, group, domain_id, log, mapped, allow_pause):
    """Groupe de cohérence HyperMetro (sur la baie locale) + ajout des paires.

    La baie n'accepte une paire dans un groupe que si les deux sont dans le
    même état (Normal ou En pause). Un groupe neuf est « En pause » : les
    paires sont donc mises en pause, ajoutées, puis le groupe est resynchronisé.
    Mettre en pause une paire déjà mappée coupe l'accès côté baie non
    préférée : refusé sans `allow_pause` (log["needs_pause"])."""
    name = group["consistency_group"]
    if name not in view.cgs:
        view.api.create_hypermetro_cg(name, domain_id)
        log["actions"].append(f"groupe de cohérence {name} créé")
    view.cgs = {c["NAME"]: c for c in view.api.get_hypermetro_cgs()}
    cg = view.cgs[name]
    view.pairs = view.api.get_hypermetro_pairs()  # IDs et ISINCG à jour après création des paires
    to_add = []
    for lun in group["luns"]:
        pair = view.pair_for(lun["name"])
        if not pair:
            continue
        if str(pair.get("ISINCG")).lower() == "true":
            if pair.get("CGID") != cg["ID"]:
                log["errors"].append(f"paire {lun['name']} déjà dans le groupe de cohérence {pair.get('CGNAME')} : non déplacée")
            continue
        to_add.append((lun["name"], pair))
    if not to_add:
        if cg.get("RUNNINGSTATUS") == PAUSED and any(view.pair_for(l["name"]) for l in group["luns"]):
            view.api.sync_hypermetro_cg(cg["ID"])
            log["actions"].append(f"{name} resynchronisé")
        return
    cg_paused = cg.get("RUNNINGSTATUS") == PAUSED
    to_pause = [(n, p) for n, p in to_add if cg_paused and p.get("RUNNINGSTATUS") != PAUSED]
    if to_pause and mapped and not allow_pause:
        log["needs_pause"] = True
        log["errors"].append(f"ajout à {name} : les paires {', '.join(n for n, _ in to_pause)} doivent être mises en pause "
                             "et le groupe de LUN est déjà mappé (accès coupé côté baie non préférée pendant la resynchronisation)")
        return
    for lun_name, pair in to_pause:
        view.api.suspend_hypermetro_pair(pair["ID"])
        log["actions"].append(f"paire {lun_name} mise en pause")
    for lun_name, pair in to_add:
        view.api.add_pair_to_hypermetro_cg(cg["ID"], pair["ID"])
        log["actions"].append(f"paire {lun_name} ajoutée à {name}")
    if cg_paused:
        view.api.sync_hypermetro_cg(cg["ID"])
        log["actions"].append(f"{name} resynchronisé")


def _ensure_rep_cg(view, group, remote_device_id, log):
    """Groupe de cohérence de réplication (baie primaire) + ajout des paires.
    Constaté sur le lab : une paire « Normal » s'ajoute directement ; en cas
    de refus d'état, les paires sont scindées, ajoutées, puis le groupe est
    resynchronisé (pas de coupure d'accès côté primaire)."""
    name = group["consistency_group"]
    mode = REP_MODES[group["rep_mode"]]
    if name not in view.rep_cgs:
        view.api.create_replication_cg(name, mode, remote_device_id, group.get("rpo_s"))
        log["actions"].append(f"groupe de cohérence {name} créé")
    view.rep_cgs = {c["NAME"]: c for c in view.api.get_replication_cgs()}
    cg = view.rep_cgs[name]
    if cg.get("REPLICATIONMODEL") and cg.get("REPLICATIONMODEL") != mode:
        log["errors"].append(f"groupe de cohérence {name} existe dans l'autre mode de réplication : non modifié")
        return
    view.rep_pairs = view.api.get_replication_pairs()
    to_add = []
    for lun in group["luns"]:
        pair = view.rep_pair_for(lun["name"])
        if not pair:
            continue
        if _in_cg(pair):
            if pair.get("CGID") != cg["ID"]:
                log["errors"].append(f"paire {lun['name']} déjà dans le groupe de cohérence {pair.get('CGNAME')} : non déplacée")
            continue
        to_add.append((lun["name"], pair))
    # Une paire par appel : avec plusieurs ID dans RMLIST, le lab n'a ajouté
    # que la première tout en répondant OK.
    resync = False
    for lun_name, pair in to_add:
        try:
            view.api.add_pairs_to_replication_cg(cg["ID"], [pair["ID"]])
        except DoradoAPIError:
            if pair.get("RUNNINGSTATUS") != "26":
                view.api.split_replication_pair(pair["ID"])
                log["actions"].append(f"paire {lun_name} scindée")
            view.api.add_pairs_to_replication_cg(cg["ID"], [pair["ID"]])
            resync = True
        log["actions"].append(f"paire {lun_name} ajoutée à {name}")
    if resync:
        view.api.sync_replication_cg(cg["ID"])
        log["actions"].append(f"{name} resynchronisé")


def _source_order(group, source_bay):
    """(baie source, autre baie) pour créer une paire. Par défaut la première
    baie du projet ; en restauration, la baie qui détient encore les données."""
    first, second = group["bays"][0], group["bays"][1]
    return (second, first) if source_bay == second else (first, second)


def _ensure_rep_pairs(apis, views, group, logs, source_bay=None):
    """Paires HyperReplication primaire -> secondaire. Retourne True si toutes existent.
    `source_bay` (restauration) : la primaire devient la baie qui a les données."""
    prim_id, sec_id = _source_order(group, source_bay)
    prim, sec = views.get(prim_id), views.get(sec_id)
    if not (prim and sec):
        return False
    sec_esn = apis[sec_id].get_system_info()["ID"]
    rd = next((r for r in prim.api.get_remote_devices() or [] if r.get("SN") == sec_esn), None)
    if rd is None:
        logs[prim_id]["errors"].append("aucun remote device vers la baie secondaire : lancer d'abord la page HyperReplication")
        return False
    complete = True
    for lun in group["luns"]:
        if prim.rep_pair_for(lun["name"]):
            continue
        l_lun, r_lun = prim.luns.get(lun["name"]), sec.luns.get(lun["name"])
        if not (l_lun and r_lun):
            complete = False
            continue
        # LUN neuves des deux côtés : données identiques, pas de synchronisation initiale.
        fresh = lun["name"] in prim.created and lun["name"] in sec.created
        try:
            pair = prim.api.create_replication_pair(l_lun["ID"], rd["ID"], r_lun["ID"], REP_MODES[group["rep_mode"]],
                                                    group.get("rpo_s"), data_consistent=fresh)
            prim.rep_pairs.append({**(pair or {}), "LOCALRESNAME": lun["name"]})
            mode = "synchrone" if group["rep_mode"] == "sync" else f"asynchrone {group.get('rpo_s')} s"
            logs[prim_id]["actions"].append(f"paire de réplication {lun['name']} créée ({mode})")
            if not fresh and pair:
                prim.api.sync_replication_pair(pair["ID"])
                logs[prim_id]["actions"].append(f"synchronisation initiale de {lun['name']} lancée")
        except DoradoAPIError as e:
            logs[prim_id]["errors"].append(f"paire {lun['name']} : {e}")
            complete = False
    if complete and group.get("consistency_group"):
        try:
            _ensure_rep_cg(prim, group, rd["ID"], logs[prim_id])
        except DoradoAPIError as e:
            logs[prim_id]["errors"].append(f"groupe de cohérence : {e}")
    return complete


def _ensure_mapping(view, group, log):
    if not group["host_group"]:
        return
    hg = view.host_groups.get(group["host_group"])
    if hg is None:
        log["errors"].append(f"groupe de hosts {group['host_group']} absent de la baie : appliquer d'abord les hosts")
        return
    if group["host_group"] in view.mapped_host_groups(group["name"]):
        return
    view.api.create_mapping(hg["ID"], view.groups[group["name"]]["ID"])
    view._mappings[group["name"]].add(group["host_group"])
    log["actions"].append(f"mappé sur {group['host_group']}")


def apply_group(apis, group, domain_id=None, allow_pause=False, source_bay=None):
    """`apis` : {bay_id: DoradoAPI} des baies ciblées, dans l'ordre du projet.
    Retourne {bay_id: {"actions": [...], "errors": [...]}}."""
    logs = {b: {"actions": [], "errors": []} for b in group["bays"]}
    views = {}
    for bay_id in group["bays"]:
        try:
            views[bay_id] = _BayView(apis[bay_id])
            _ensure_luns(views[bay_id], group, logs[bay_id])
        except DoradoAPIError as e:
            logs[bay_id]["errors"].append(str(e))

    can_map = True
    if group["hypermetro"]:
        local_id, remote_id = _source_order(group, source_bay)
        local, remote = views.get(local_id), views.get(remote_id)
        if not (local and remote):
            can_map = False
        elif not domain_id:
            logs[local_id]["errors"].append("aucun domaine HyperMetro vers l'autre baie : paires non créées")
            can_map = False
        else:
            for lun in group["luns"]:
                if local.pair_for(lun["name"]):
                    continue
                l_lun, r_lun = local.luns.get(lun["name"]), remote.luns.get(lun["name"])
                if not (l_lun and r_lun):
                    can_map = False
                    continue
                # Synchronisation initiale (source -> autre baie) dès qu'une des
                # deux LUN n'est pas neuve : sinon l'autre côté resterait vide.
                fresh = lun["name"] in local.created and lun["name"] in remote.created
                try:
                    pair = local.api.create_hypermetro_pair(domain_id, l_lun["ID"], r_lun["ID"], first_sync=not fresh)
                    local.pairs.append({**(pair or {}), "LOCALOBJNAME": lun["name"]})
                    logs[local_id]["actions"].append(f"paire HyperMetro {lun['name']} créée"
                                                     + ("" if fresh else f", synchronisation initiale depuis {local_id}"))
                except DoradoAPIError as e:
                    logs[local_id]["errors"].append(f"paire {lun['name']} : {e}")
                    can_map = False
        if can_map and group.get("consistency_group"):
            try:
                mapped = any(v.mapped_host_groups(group["name"]) for v in views.values())
                _ensure_cg(local, group, domain_id, logs[local_id], mapped, allow_pause)
            except DoradoAPIError as e:
                logs[local_id]["errors"].append(f"groupe de cohérence : {e}")
        if not can_map:
            for b in group["bays"]:
                if group["host_group"]:
                    logs[b]["errors"].append("mapping non fait : toutes les paires HyperMetro doivent exister avant")
    elif group.get("rep_mode"):
        try:
            can_map = _ensure_rep_pairs(apis, views, group, logs, source_bay)
        except DoradoAPIError as e:
            logs[group["bays"][0]]["errors"].append(str(e))
            can_map = False
        if not can_map and group["host_group"]:
            logs[group["bays"][0]]["errors"].append("mapping non fait : toutes les paires de réplication doivent exister avant")

    if can_map:
        for bay_id, view in views.items():
            primary = _source_order(group, source_bay)[0] if group.get("rep_mode") else bay_id
            if group.get("rep_mode") and bay_id != primary and not group.get("map_secondary"):
                if primary != group["bays"][0]:
                    logs[bay_id]["actions"].append("non mappée : baie secondaire tant que la réplication n'est pas rebasculée")
                continue
            try:
                _ensure_mapping(view, group, logs[bay_id])
            except DoradoAPIError as e:
                logs[bay_id]["errors"].append(f"mapping : {e}")
    return logs


def find_domain_id(local_api, remote_esn):
    for d in local_api.get_hypermetro_domains() or []:
        try:
            peers = json.loads(d.get("REMOTEDEVICES") or "[]")
        except ValueError:
            peers = []
        if any(p.get("devESN") == remote_esn for p in peers):
            return d["ID"]
    return None
