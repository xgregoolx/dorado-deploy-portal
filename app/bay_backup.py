"""Sauvegarde de configuration d'une baie, restaurable par le portail.

Ce qui est capturé (lecture seule) : identité, IP de management des deux
contrôleurs, licence (fichier .dat embarqué s'il est connu du portail),
storage pool, NTP, DNS, interfaces logiques (port, rôle, protocole, IP,
masque, passerelle, MTU du port), hosts / groupes de hosts / initiateurs,
groupes de LUN / LUN / mapping, réplication (remote device, domaine
HyperMetro, quorum, paires et groupes de cohérence), et la déclaration du
projet pour cette baie.

Les hosts et groupes de LUN sont convertis au format du projet (cf hosts.py,
luns.py) : la restauration les réinjecte dans le projet puis les applique
avec le code habituel. Les DONNÉES des LUN ne sont pas sauvegardées : sans
réplication, une LUN restaurée est vide.

Fichiers : backups/bay_backups/<ESN>/<horodatage>.json
"""

import base64
import copy
import json
import os
import re
from datetime import datetime

from app import base_config
from app.dorado_api import DoradoAPI, DoradoAPIError
from app.hardware_layout import _service_role_label

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP_DIR = os.path.join(PROJECT_ROOT, "backups", "bay_backups")
FORMAT = 1
_SAFE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _try(fn, default=None):
    try:
        return fn()
    except DoradoAPIError:
        return default


def _gib(sectors):
    return round(int(sectors) / DoradoAPI.SECTORS_PER_GIB)


def _mgmt(api):
    out = {}
    for ctrl in ("A", "B"):
        port = _try(lambda: api.get_management_eth_port(ctrl))
        if port and port.get("IPV4ADDR"):
            out[ctrl] = {"ip": port["IPV4ADDR"], "mask": port.get("IPV4MASK"), "gateway": port.get("IPV4GATEWAY") or ""}
    return out


def _license(api, esn):
    active = _try(api.get_active_license)
    out = {"active": bool(active), "serial": (active or {}).get("LicenseSerialNo")}
    candidates = base_config.license_candidates(esn)
    if candidates:
        path = os.path.join(PROJECT_ROOT, candidates[0]["path"])
        with open(path, "rb") as f:
            out["file"] = {"name": candidates[0]["name"], "content_b64": base64.b64encode(f.read()).decode()}
    return out


def _lifs(api):
    mtu = {p.get("LOCATION"): int(p["MTU"]) for p in api.get_eth_ports() or [] if str(p.get("MTU") or "").isdigit()}
    out = []
    for l in api.get_lifs() or []:
        role = _service_role_label(l)
        if role in ("management", "maintenance"):
            continue
        out.append({
            "name": l["NAME"], "port": l["HOMEPORTNAME"], "role": "replication" if role == "replication" else "service",
            "label": role, "protocol": int(l.get("SUPPORTPROTOCOL") or 0),
            "ip": l.get("IPV4ADDR"), "mask": l.get("IPV4MASK"), "gateway": l.get("IPV4GATEWAY") or "",
            "mtu": mtu.get(l["HOMEPORTNAME"]),
        })
    return out


def _hosts(api, bay_id):
    hosts = api.get_hosts()
    groups = api.get_host_groups()
    group_of = {}
    for g in groups:
        for m in _try(lambda: api.get_group_hosts(g["ID"]), []):
            group_of.setdefault(m["ID"], g["NAME"])
    inis = {}
    for kind in ("iscsi", "fc"):
        for i in api.get_initiators(kind):
            if i.get("PARENTID"):
                inis.setdefault(i["PARENTID"], []).append({"kind": kind, "id": i["ID"].lower()})
    out = []
    for h in hosts:
        preferred = str(h.get("hyperMetroPathOptimized")).lower() in ("1", "true")
        out.append({"name": h["NAME"], "os": h.get("OPERATIONSYSTEM") or "0", "access_mode": h.get("accessMode") or "1",
                    "group": group_of.get(h["ID"], ""), "initiators": inis.get(h["ID"], []),
                    "bays": [bay_id], "preferred_bay": bay_id if preferred else ""})
    return out


def _lun_groups(api, bay_id):
    hm_pairs = _try(api.get_hypermetro_pairs, [])
    rep_pairs = _try(api.get_replication_pairs, [])
    hm_by_lun = {p.get("LOCALOBJNAME"): p for p in hm_pairs}
    rep_by_lun = {p.get("LOCALRESNAME"): p for p in rep_pairs}
    out = []
    for g in api.get_lun_groups():
        luns = api.get_group_luns(g["ID"])
        maps = _try(lambda: api.get_lun_group_mappings(g["ID"]), [])
        names = [l["NAME"] for l in luns]
        hm = [hm_by_lun[n] for n in names if n in hm_by_lun]
        rep = [rep_by_lun[n] for n in names if n in rep_by_lun]
        group = {"name": g["NAME"], "host_group": next((m.get("hostGroupName") for m in maps if m.get("hostGroupName")), ""),
                 "hypermetro": bool(hm), "rep_mode": "", "rpo_s": None, "map_secondary": False,
                 "consistency_group": "", "bays": [bay_id],
                 "luns": [{"name": l["NAME"], "size_gib": _gib(l["CAPACITY"])} for l in luns]}
        if hm:
            group["consistency_group"] = next((p.get("CGNAME") for p in hm if str(p.get("ISINCG")).lower() == "true"), "")
        elif rep:
            p = rep[0]
            group["rep_mode"] = "sync" if p.get("REPLICATIONMODEL") == DoradoAPI.REPLICATION_SYNC else "async"
            if group["rep_mode"] == "async" and str(p.get("TIMINGVAL") or "").isdigit():
                group["rpo_s"] = int(p["TIMINGVAL"])
            group["consistency_group"] = next((x.get("CGNAME") for x in rep if str(x.get("ISINCG")).lower() == "true"), "")
            group["primary"] = str(p.get("ISPRIMARY")).lower() == "true"
            group["map_secondary"] = bool(maps) and not group["primary"]
        out.append(group)
    return out


def _replication(api):
    return {
        "remote_devices": [{"id": r.get("ID"), "name": r.get("NAME"), "sn": r.get("SN"),
                            "link_up": r.get("RUNNINGSTATUS") == "10"} for r in _try(api.get_remote_devices, []) or []],
        "hypermetro_domains": [{"id": d.get("ID"), "name": d.get("NAME"), "quorum": d.get("CPSNAME")}
                               for d in _try(api.get_hypermetro_domains, []) or []],
        "quorum_servers": [{"name": q.get("NAME"), "ip": q.get("SERVERIPA")} for q in _try(api.get_quorum_servers, []) or []],
    }


def capture(api, bay_id, project_data):
    system = api.get_system_info()
    esn = system["ID"]
    pools = api.get_storage_pools() or []
    bay_decl = next((b for b in project_data["bays"] if b["id"] == bay_id), {})
    proj_hosts = [h for h in project_data.get("hosts", []) if bay_id in h["bays"]]
    proj_groups = [g for g in project_data.get("lun_groups", []) if bay_id in g["bays"]]
    return {
        "format": FORMAT,
        "captured_at": datetime.now().isoformat(timespec="seconds"),
        "bay_id": bay_id,
        "system": {"esn": esn, "name": system.get("NAME"), "model": system.get("productModeString"),
                   "version": system.get("pointRelease") or system.get("PRODUCTVERSION"), "wwn": system.get("wwn")},
        "mgmt": _mgmt(api),
        "license": _license(api, esn),
        "pool": {"name": pools[0]["NAME"], "raid": pools[0].get("TIER0RAIDLV") or "5"} if pools else None,
        "ntp": base_config.ntp_status(api)["servers"],
        "dns": base_config.dns_status(api)["servers"],
        "lifs": _lifs(api),
        "bay_hosts": _hosts(api, bay_id),
        "bay_lun_groups": _lun_groups(api, bay_id),
        "replication": _replication(api),
        "project": {
            "bay": {k: bay_decl.get(k) for k in ("code", "site", "ip", "user")},
            "replication": project_data.get("replication"),
            "replication_params": project_data.get("replication_params"),
            "common": project_data.get("common"),
            "hosts": proj_hosts,
            "lun_groups": proj_groups,
        },
    }


# ----------------------------------------------------------------------
# Fichiers
# ----------------------------------------------------------------------
def save(backup):
    esn = backup["system"]["esn"]
    d = os.path.join(BACKUP_DIR, esn)
    os.makedirs(d, exist_ok=True)
    name = datetime.now().strftime("%Y%m%d_%H%M%S") + ".json"
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump(backup, f, indent=2, ensure_ascii=False)
    return f"{esn}/{name}"


def summary(backup):
    return {
        "captured_at": backup["captured_at"], "esn": backup["system"]["esn"], "model": backup["system"]["model"],
        "version": backup["system"]["version"], "code": (backup.get("project") or {}).get("bay", {}).get("code"),
        "mgmt": {c: v["ip"] for c, v in backup["mgmt"].items()},
        "license": bool(backup["license"].get("file")), "pool": (backup["pool"] or {}).get("name"),
        "lifs": len(backup["lifs"]), "hosts": len(merged_hosts(backup)), "lun_groups": len(merged_lun_groups(backup)),
        "luns": sum(len(g["luns"]) for g in merged_lun_groups(backup)),
        "remote_devices": len(backup["replication"]["remote_devices"]),
        "hypermetro_domain": next((d["name"] for d in backup["replication"]["hypermetro_domains"]), None),
    }


def list_backups(esn=None):
    out = []
    if not os.path.isdir(BACKUP_DIR):
        return out
    for e in sorted(os.listdir(BACKUP_DIR)):
        if esn and e != esn:
            continue
        for name in sorted(os.listdir(os.path.join(BACKUP_DIR, e)), reverse=True):
            if name.endswith(".json"):
                try:
                    out.append({"id": f"{e}/{name}", **summary(load(f"{e}/{name}"))})
                except (ValueError, KeyError, OSError) as err:
                    out.append({"id": f"{e}/{name}", "error": str(err)})
    return out


def _path(backup_id):
    esn, _, name = (backup_id or "").partition("/")
    if not (_SAFE.match(esn) and _SAFE.match(name) and name.endswith(".json")):
        raise ValueError(f"Sauvegarde inconnue : {backup_id}")
    return os.path.join(BACKUP_DIR, esn, name)


def load(backup_id):
    with open(_path(backup_id), encoding="utf-8") as f:
        backup = json.load(f)
    if backup.get("format") != FORMAT:
        raise ValueError("Format de sauvegarde non reconnu")
    return backup


def import_file(data):
    """Fichier envoyé depuis le navigateur (sauvegarde téléchargée ailleurs)."""
    backup = json.loads(data)
    if backup.get("format") != FORMAT or not backup.get("system", {}).get("esn"):
        raise ValueError("Ce fichier n'est pas une sauvegarde de baie du portail")
    if not _SAFE.match(backup["system"]["esn"]):
        raise ValueError("ESN invalide dans la sauvegarde")
    return save(backup)


# ----------------------------------------------------------------------
# Fusion bay + projet (le projet prime, par nom)
# ----------------------------------------------------------------------
def _merge(project_items, bay_items):
    names = {i["name"] for i in project_items}
    return copy.deepcopy(project_items) + [copy.deepcopy(i) for i in bay_items if i["name"] not in names]


def merged_hosts(backup):
    return _merge(backup["project"]["hosts"], backup["bay_hosts"])


def merged_lun_groups(backup):
    return _merge(backup["project"]["lun_groups"], backup["bay_lun_groups"])
