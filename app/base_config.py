"""Configuration de base d'une baie, vue par le portail (page /config) :
licence, storage pool, NTP, DNS. Mise en forme des lectures REST pour l'UI ;
les écritures restent dans dorado_api.py.
"""

import glob
import json
import os

from app.dorado_api import DoradoAPIError, extract_license_esns

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LICENSE_DIR = os.path.join(PROJECT_ROOT, "backups", "licenses")

SECTOR_BYTES = 512

# raidLevel de POST /api/v2/storagepool (doc 6.1.8 §4.4.93) ; même codage
# que TIER0RAIDLV renvoyé par GET storagepool.
RAID_LEVELS = {"1": "RAID 10", "2": "RAID 5", "3": "RAID 0", "4": "RAID 1", "5": "RAID 6", "6": "RAID 50",
               "7": "RAID 3", "11": "RAID-TP"}
# Niveaux proposés à la création (ceux qu'utilise un Dorado V6).
RAID_CHOICES = [("2", "RAID 5"), ("5", "RAID 6 (défaut Huawei)"), ("11", "RAID-TP")]

DISK_TYPES = {"3": "SSD", "10": "SSD SED", "14": "NVMe SSD", "16": "NVMe SSD SED"}


def _tb(sectors):
    try:
        return round(int(sectors) * SECTOR_BYTES / 1e12, 2)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------
# Licence
# ----------------------------------------------------------------------
def license_candidates(esn):
    """Fichiers .dat présents localement (racine du projet + fichiers déjà
    déposés via le portail) dont l'ESN correspond à la baie."""
    out = []
    for path in sorted(set(glob.glob(os.path.join(PROJECT_ROOT, "*.dat")) + glob.glob(os.path.join(LICENSE_DIR, "*.dat")))):
        try:
            esns = extract_license_esns(path)
        except OSError:
            continue
        if esn in esns:
            out.append({"name": os.path.basename(path), "path": os.path.relpath(path, PROJECT_ROOT)})
    return out


def license_status(api, esn):
    status = {"esn": esn, "active": None, "staged": False, "candidates": license_candidates(esn)}
    try:
        active = api.get_active_license()
    except DoradoAPIError:
        active = None
    if active:
        try:
            names = api.get_license_feature_names()
        except DoradoAPIError:
            names = {}
        usage = {u["FeatureId"]: u for u in active.get("LicenseUsageInfo", [])}
        features = []
        resource_ids = {r["FeatureId"] for r in active.get("LicenseResource", [])}
        for f in active.get("LicenseFunction", []):
            fid = f["FeatureId"]
            if fid in resource_ids:
                continue  # affichée avec sa quantité via LicenseResource
            features.append({
                "id": fid,
                "name": names.get(fid, f"Feature {fid}"),
                "enabled": f.get("FuncSwitch") == 1,
                "valid": usage.get(fid, {}).get("State") == "1",
                "expires": (f.get("RunTime") or "").replace(" DST", ""),
            })
        for r in active.get("LicenseResource", []):
            features.append({
                "id": r["FeatureId"],
                "name": f"{r.get('FeatureName')} ({r.get('ResourceNum')})",
                "enabled": True,
                "valid": usage.get(r["FeatureId"], {}).get("State") == "1",
                "expires": (r.get("RunTime") or "").replace(" DST", ""),
            })
        features.sort(key=lambda f: f["name"].lower())
        status["active"] = {
            "serial": active.get("LicenseSerialNo"),
            "created": active.get("CreatedTime"),
            "features": features,
        }
    try:
        status["staged"] = bool(api.get_inactive_license())
    except DoradoAPIError:
        pass
    return status


def check_license_file(path, esn):
    esns = extract_license_esns(path)
    if esn not in esns:
        found = ", ".join(sorted(esns)) or "aucun"
        raise ValueError(f"Ce fichier de licence ne couvre pas la baie {esn} (ESN dans le fichier : {found})")


def resolve_candidate(rel_path, esn):
    """Chemin local choisi dans la liste des candidats : refuse tout ce qui
    n'en fait pas partie (pas de lecture de fichier arbitraire)."""
    allowed = {c["path"] for c in license_candidates(esn)}
    if rel_path not in allowed:
        raise ValueError(f"Fichier de licence inconnu ou non valide pour cette baie : {rel_path}")
    return os.path.join(PROJECT_ROOT, rel_path)


# ----------------------------------------------------------------------
# Storage pool
# ----------------------------------------------------------------------
def pool_status(api):
    pools = []
    for p in api.get_storage_pools() or []:
        pools.append({
            "id": p["ID"],
            "name": p["NAME"],
            "raid": RAID_LEVELS.get(p.get("TIER0RAIDLV") or p.get("TIER1RAIDLV"), "?"),
            "total_tb": _tb(p.get("USERTOTALCAPACITY")),
            "free_tb": _tb(p.get("USERFREECAPACITY")),
            "used_pct": p.get("USERCONSUMEDCAPACITYPERCENTAGE"),
            "health_ok": p.get("HEALTHSTATUS") == "1",
            "online": p.get("RUNNINGSTATUS") == "27",
        })
    disks = api.get_disks() or []
    free = [d for d in disks if d.get("POOLNAME") in (None, "", "--")]
    by_type = {}
    for d in disks:
        label = DISK_TYPES.get(d.get("DISKTYPE"), f"type {d.get('DISKTYPE')}")
        cap = round(int(d.get("manuCapacity") or 0) / 1e12, 2)
        key = f"{label} {cap} To"
        entry = by_type.setdefault(key, {"label": key, "total": 0, "free": 0})
        entry["total"] += 1
        if d in free:
            entry["free"] += 1
    return {
        "pools": pools,
        "disks": {"total": len(disks), "free": len(free), "by_type": list(by_type.values())},
        "raid_choices": [{"value": v, "label": l} for v, l in RAID_CHOICES],
    }


# ----------------------------------------------------------------------
# NTP / DNS
# ----------------------------------------------------------------------
def ntp_status(api):
    conf = (api.get_ntp() or [{}])[0]
    servers = [s for s in (conf.get("CMO_SYS_NTP_CLNT_CONF_SERVER_IP") or "").split(",") if s]
    return {
        "enabled": conf.get("CMO_SYS_NTP_CLNT_CONF_SWITCH") == "1",
        "servers": servers,
        "sync_period": conf.get("CMO_SYS_NTP_SYNC_PERIOD"),
    }


def dns_status(api):
    conf = api.get_dns() or {}
    try:
        servers = [s for s in json.loads(conf.get("ADDRESS") or "[]") if s]
    except ValueError:
        servers = []
    return {"servers": servers}


def clean_servers(values, maximum):
    servers = [v.strip() for v in (values or []) if v and v.strip()]
    if not servers:
        raise ValueError("Au moins un serveur est requis")
    if len(servers) > maximum:
        raise ValueError(f"{maximum} serveurs maximum")
    return servers
