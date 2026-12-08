"""Fichiers de projet : enregistrer, recharger, repartir de zéro.

Un fichier de projet contient tout ce que le portail sait d'un déploiement :
la déclaration (project.json : baies, variables communes, nomenclature,
réplication, hosts, groupes de LUN, machine quorum) et l'état des plages IP
(ip_allocations.json : plages et IP déjà attribuées).

  - archives sur le portail : backups/projects/<nom>_<horodatage>.json,
    toujours avec les mots de passe (le portail les détient déjà) ;
  - fichier téléchargé : sans les mots de passe, sauf demande explicite.
    Au rechargement, un mot de passe absent est repris du projet en cours
    pour la même baie (même IP), sinon il est à ressaisir sur l'accueil.

Charger un projet ou en commencer un nouveau archive d'abord le projet en
cours : rien n'est perdu. Le nouveau projet repart des valeurs par défaut
(une baie sur l'IP usine, aucune plage) ; l'historique des opérations
(dernier état des jobs baie, HyperMetro, HyperReplication, quorum) est rangé
avec l'archive pour ne pas être repris par erreur sur le nouveau projet.
"""

import copy
import json
import os
import re
import shutil
from datetime import datetime

from app.ip_pool import IPPoolError, IPPoolRegistry
from app.project import MAX_BAYS, QUORUM_SECRETS, REPLICATION_TYPES, ProjectError, bays_from_topology

FORMAT = "dorado-portal-project"
VERSION = 1
_SAFE = re.compile(r"^[A-Za-z0-9_.-]+\.json$")


def _dir(project):
    return os.path.join(os.path.dirname(project.path) or ".", "projects")


def _history_files(project):
    """Derniers états des jobs, propres au déploiement en cours."""
    base = os.path.dirname(project.path) or "."
    files = [os.path.join(base, f"{k}_last_run.json") for k in ("hypermetro", "hyperreplication", "quorum")]
    ops = os.path.join(base, "bay_ops")
    if os.path.isdir(ops):
        files += [os.path.join(ops, f) for f in sorted(os.listdir(ops)) if f.endswith(".json")]
    return [f for f in files if os.path.exists(f)]


def _strip_secrets(data):
    data = copy.deepcopy(data)
    for b in data["bays"]:
        b["password"] = ""
    data["quorum_secrets"] = {}
    data.get("network_params", {})["password"] = ""
    return data


def export(project, include_secrets=False):
    data = project.load()
    # Plages seules : la liste des adresses (65 536 pour un /16) est
    # recalculée au rechargement.
    reg = IPPoolRegistry(project.pool_file)._data
    pools = {"pools": {role: p["range"] for role, p in reg["pools"].items()}, "allocations": reg["allocations"]}
    return {
        "format": FORMAT, "version": VERSION,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "includes_secrets": include_secrets,
        "project": data if include_secrets else _strip_secrets(data),
        "ip_allocations": pools,
    }


def filename(doc):
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", doc["project"].get("name") or "").strip("_") or "projet"
    stamp = doc["saved_at"].replace("-", "").replace(":", "").replace("T", "_")
    return f"{name[:40]}_{stamp}.json"


# ----------------------------------------------------------------------
# Archives sur le portail
# ----------------------------------------------------------------------
def archive(project):
    """Copie datée du projet en cours (avec les mots de passe). Retourne son id."""
    doc = export(project, include_secrets=True)
    os.makedirs(_dir(project), exist_ok=True)
    name = filename(doc)
    with open(os.path.join(_dir(project), name), "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
    return name


def _path(project, archive_id):
    if not _SAFE.match(archive_id or ""):
        raise ProjectError(f"Projet archivé inconnu : {archive_id}")
    path = os.path.join(_dir(project), archive_id)
    if not os.path.exists(path):
        raise ProjectError(f"Projet archivé inconnu : {archive_id}")
    return path


def load_archive(project, archive_id):
    with open(_path(project, archive_id), encoding="utf-8") as f:
        return parse(f.read())


def summary(doc):
    p = doc["project"]
    bays = p.get("bays", [])[: p.get("bay_count", 1)]
    return {"name": p.get("name") or "", "saved_at": doc.get("saved_at"), "replication": p.get("replication"),
            "bays": [f"{b.get('code')} ({b.get('ip')})" for b in bays],
            "hosts": len(p.get("hosts", [])), "lun_groups": len(p.get("lun_groups", [])),
            "includes_secrets": bool(doc.get("includes_secrets"))}


def list_archives(project):
    d = _dir(project)
    out = []
    if os.path.isdir(d):
        for name in sorted(os.listdir(d), reverse=True):
            if not _SAFE.match(name):
                continue
            try:
                out.append({"id": name, **summary(load_archive(project, name))})
            except (ProjectError, OSError, ValueError, KeyError) as e:
                out.append({"id": name, "error": str(e)})
    out.sort(key=lambda a: a.get("saved_at") or "", reverse=True)
    return out


# ----------------------------------------------------------------------
# Rechargement / remise à zéro
# ----------------------------------------------------------------------
def parse(text):
    try:
        doc = json.loads(text)
    except ValueError:
        raise ProjectError("Fichier illisible : JSON attendu")
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise ProjectError("Ce fichier n'est pas un projet du portail")
    if doc.get("version") != VERSION:
        raise ProjectError(f"Version de projet non prise en charge : {doc.get('version')}")
    p = doc.get("project")
    if not isinstance(p, dict) or not isinstance(p.get("bays"), list):
        raise ProjectError("Projet incomplet (baies absentes)")
    if p.get("replication", "none") not in REPLICATION_TYPES:
        raise ProjectError(f"Type de réplication inconnu : {p.get('replication')}")
    if not 1 <= int(p.get("bay_count") or 1) <= MAX_BAYS:
        raise ProjectError(f"Nombre de baies : 1 à {MAX_BAYS}")
    pools = doc.get("ip_allocations") or {}
    if not isinstance(pools.get("pools", {}), dict) or not isinstance(pools.get("allocations", []), list) \
            or not all(isinstance(r, str) for r in pools.get("pools", {}).values()):
        raise ProjectError("Plages IP illisibles")
    return doc


def _write_pools(project, pools):
    reg = IPPoolRegistry(project.pool_file)
    reg._data = {"pools": {}, "allocations": pools.get("allocations", [])}
    for role, ip_range in pools.get("pools", {}).items():
        try:
            reg.define_pool(role, ip_range)
        except (IPPoolError, ValueError) as e:
            raise ProjectError(f"Plage {role} invalide : {e}")
    reg._save()


def _put_away_history(project, archive_id):
    files = _history_files(project)
    if not files:
        return
    dest = os.path.join(_dir(project), archive_id[:-5] + "_historique")
    os.makedirs(dest, exist_ok=True)
    base = os.path.dirname(project.path) or "."
    for f in files:
        rel = os.path.relpath(f, base).replace(os.sep, "_")
        shutil.move(f, os.path.join(dest, rel))


def apply(project, doc):
    """Remplace le projet en cours par `doc` (déjà passé par parse).
    Retourne l'id de l'archive du projet remplacé et les baies dont le mot
    de passe est à ressaisir."""
    current = project.load()
    data = project._normalize(doc["project"])
    missing = []
    for b in project.active_bays(data):
        if b.get("password"):
            continue
        same = next((c for c in current["bays"] if c["id"] == b["id"] and c["ip"] == b["ip"]), None)
        if same and same.get("password"):
            b["password"] = same["password"]
        else:
            missing.append(b["code"])
    if not data["network_params"].get("password"):
        data["network_params"]["password"] = current["network_params"].get("password", "")
    secrets = data.get("quorum_secrets") or {}
    if not any(secrets.get(k) for k in QUORUM_SECRETS) and current["quorum_host"] == data["quorum_host"]:
        data["quorum_secrets"] = current.get("quorum_secrets", {})
    archive_id = archive(project)
    _put_away_history(project, archive_id)
    _write_pools(project, doc.get("ip_allocations") or {})
    project._write(data)
    project._sync_bays(data)
    project.sync_gateways(data)
    return archive_id, missing


def reset(project, topology=None, network=None):
    """Nouveau projet : archive le projet en cours puis repart des défauts du
    preset de topologie choisi (assistant). `topology` None -> preset par défaut.
    `network` : "huawei" (switchs gérés par le portail) ou "other"."""
    archive_id = archive(project)
    _put_away_history(project, archive_id)
    _write_pools(project, {})
    data = project._normalize({**bays_from_topology(topology), "network": network})
    project._write(data)
    project._sync_bays(data)
    project.sync_gateways(data)
    return archive_id
