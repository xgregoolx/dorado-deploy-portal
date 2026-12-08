"""Hosts et initiateurs déclarés dans le projet, et leur application sur une
baie (onglet « Hosts et initiateurs » de la page baie).

Un host du projet : nom, OS, mode d'accès, groupe de hosts (optionnel),
initiateurs iSCSI (IQN) / FC (WWPN), baies cibles et, en HyperMetro, la baie
préférée (chemin optimisé côté baie du même site que le serveur).

`apply_host` est idempotent : il lit l'état réel et ne fait que ce qui
manque. Il ne supprime rien sur la baie (retirer un host du projet ne le
retire pas de la baie).
"""

import re

from app.dorado_api import DoradoAPIError

# OPERATIONSYSTEM (doc 6.1.8 §4.4.80), dans l'ordre proposé à l'écran.
OS_TYPES = [("7", "VMware ESX"), ("0", "Linux"), ("1", "Windows"), ("4", "AIX"), ("2", "Solaris"),
            ("3", "HP-UX"), ("5", "XenServer"), ("6", "Mac OS")]
# accessMode : équilibré pour UltraPath, asymétrique (ALUA) pour le multipath
# natif de l'OS (VMware NMP, Linux DM-Multipath, MPIO Windows).
ACCESS_MODES = [("1", "Asymétrique (ALUA, multipath natif)"), ("0", "Équilibré (UltraPath)")]
INITIATOR_ONLINE = "27"

_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,255}$")
_IQN_RE = re.compile(r"^(iqn\.\d{4}-\d{2}\.[^\s]+|eui\.[0-9A-Fa-f]{16}|naa\.[0-9A-Fa-f]{16,32})$")
_WWPN_RE = re.compile(r"^[0-9A-Fa-f]{16}$")


class HostError(ValueError):
    pass


def parse_initiator(value):
    """IQN/EUI/NAA -> iSCSI ; 16 hexadécimaux (avec ou sans « : ») -> FC."""
    raw = value.strip()
    if _IQN_RE.match(raw):
        return {"kind": "iscsi", "id": raw.lower()}
    wwpn = re.sub(r"[:\-\s]", "", raw)
    if _WWPN_RE.match(wwpn):
        return {"kind": "fc", "id": wwpn.lower()}
    raise HostError(f"Initiateur non reconnu : {raw} (attendu : IQN iqn.aaaa-mm.…, ou WWPN 16 hexadécimaux)")


def validate_hosts(hosts, bay_ids, replication):
    os_ids = {k for k, _ in OS_TYPES}
    modes = {k for k, _ in ACCESS_MODES}
    out, names, seen_initiators = [], set(), {}
    for h in hosts or []:
        name = str(h.get("name") or "").strip()
        if not _NAME_RE.match(name):
            raise HostError(f"Nom de host invalide : « {name} » (lettres, chiffres, _ - . ; 255 max)")
        if name.lower() in names:
            raise HostError(f"Host en double : {name}")
        names.add(name.lower())
        os_type = str(h.get("os") or "7")
        if os_type not in os_ids:
            raise HostError(f"{name} : OS inconnu ({os_type})")
        access_mode = str(h.get("access_mode") or "1")
        if access_mode not in modes:
            raise HostError(f"{name} : mode d'accès inconnu ({access_mode})")
        group = str(h.get("group") or "").strip()
        if group and not _NAME_RE.match(group):
            raise HostError(f"{name} : nom de groupe invalide « {group} »")
        initiators = []
        for ini in h.get("initiators") or []:
            parsed = parse_initiator(ini["id"] if isinstance(ini, dict) else str(ini))
            owner = seen_initiators.get(parsed["id"])
            if owner:
                raise HostError(f"Initiateur {parsed['id']} déclaré pour {owner} et {name}")
            seen_initiators[parsed["id"]] = name
            initiators.append(parsed)
        bays = [b for b in (h.get("bays") or []) if b in bay_ids]
        if not bays:
            raise HostError(f"{name} : choisir au moins une baie")
        preferred = h.get("preferred_bay") or ""
        if replication != "hypermetro" or preferred not in bays:
            preferred = ""
        out.append({"name": name, "os": os_type, "access_mode": access_mode, "group": group,
                    "initiators": initiators, "bays": bays, "preferred_bay": preferred})
    return out


def _is_true(value):
    """GET host renvoie hyperMetroPathOptimized en "true"/"false", le PUT attend "1"/"0"."""
    return str(value).lower() in ("1", "true")


def _hm_preferred(host, bay_id):
    """None = ne pas toucher au réglage (pas de baie préférée déclarée)."""
    if not host["preferred_bay"]:
        return None
    return host["preferred_bay"] == bay_id


def _read_bay(api):
    hosts = api.get_hosts()
    initiators = {}
    for kind in ("iscsi", "fc"):
        for ini in api.get_initiators(kind):
            initiators[ini["ID"].lower()] = {**ini, "_kind": kind}
    groups = {g["NAME"]: g for g in api.get_host_groups()}
    return hosts, initiators, groups


def _initiator_state(ini, host_id):
    if ini is None:
        return "absent"
    parent = ini.get("PARENTID") or ""
    if not parent or ini.get("ISFREE") == "true":
        return "free"
    return "ok" if parent == host_id else "other"


def bay_status(api, project_hosts, bay_id):
    hosts, initiators, groups = _read_bay(api)
    by_name = {h["NAME"]: h for h in hosts}
    group_members = {}
    for name, g in groups.items():
        try:
            group_members[name] = {m["ID"] for m in api.get_group_hosts(g["ID"])}
        except DoradoAPIError:
            group_members[name] = set()
    declared_initiators = set()
    out = []
    for h in project_hosts:
        if bay_id not in h["bays"]:
            continue
        real = by_name.get(h["name"])
        host_id = real["ID"] if real else None
        checks = []
        if real:
            checks.append(("OS", real.get("OPERATIONSYSTEM") == h["os"]))
            if real.get("accessMode") is not None:
                checks.append(("mode d'accès", real.get("accessMode") == h["access_mode"]))
            pref = _hm_preferred(h, bay_id)
            if pref is not None and real.get("hyperMetroPathOptimized") is not None:
                checks.append(("chemin préféré HyperMetro", _is_true(real.get("hyperMetroPathOptimized")) == pref))
            if h["group"]:
                checks.append((f"groupe {h['group']}", host_id in group_members.get(h["group"], set())))
        inis = []
        for ini in h["initiators"]:
            declared_initiators.add(ini["id"])
            found = initiators.get(ini["id"])
            state = _initiator_state(found, host_id)
            inis.append({**ini, "state": state,
                         "owner": found.get("PARENTNAME") if found and state == "other" else "",
                         "online": bool(found) and found.get("RUNNINGSTATUS") == INITIATOR_ONLINE})
        ok = real is not None and all(c[1] for c in checks) and all(i["state"] == "ok" for i in inis)
        out.append({
            "name": h["name"], "exists": real is not None, "id": host_id,
            "mismatch": [label for label, good in checks if not good],
            "initiators": inis,
            "state": "done" if ok else ("partial" if real else "todo"),
            "conflict": any(i["state"] == "other" for i in inis),
        })
    project_names = {h["name"] for h in project_hosts}
    return {
        "hosts": out,
        "other_hosts": [{"id": h["ID"], "name": h["NAME"], "os": h.get("OPERATIONSYSTEM")}
                        for h in hosts if h["NAME"] not in project_names],
        "free_initiators": [{"kind": i["_kind"], "id": i["ID"].lower(),
                             "online": i.get("RUNNINGSTATUS") == INITIATOR_ONLINE}
                            for i in initiators.values()
                            if _initiator_state(i, None) == "free" and i["ID"].lower() not in declared_initiators],
    }


def apply_host(api, host, bay_id):
    """Crée / complète le host sur la baie. Retourne (actions, erreurs)."""
    actions, errors = [], []
    hosts, initiators, groups = _read_bay(api)
    real = next((h for h in hosts if h["NAME"] == host["name"]), None)
    pref = _hm_preferred(host, bay_id)
    if real is None:
        real = api.create_host(host["name"], host["os"], access_mode=host["access_mode"], hypermetro_preferred=pref)
        actions.append("host créé")
    else:
        fields = {}
        if real.get("OPERATIONSYSTEM") != host["os"]:
            fields["OPERATIONSYSTEM"] = host["os"]
        if real.get("accessMode") is not None and real.get("accessMode") != host["access_mode"]:
            fields["accessMode"] = host["access_mode"]
        if pref is not None and real.get("hyperMetroPathOptimized") is not None \
                and _is_true(real.get("hyperMetroPathOptimized")) != pref:
            fields["hyperMetroPathOptimized"] = "1" if pref else "0"
        if fields:
            api.update_host(real["ID"], **fields)
            actions.append("host mis à jour (" + ", ".join(fields) + ")")
    host_id = real["ID"]

    if host["group"]:
        group = groups.get(host["group"])
        if group is None:
            group = api.create_host_group(host["group"])
            actions.append(f"groupe {host['group']} créé")
        members = {m["ID"] for m in api.get_group_hosts(group["ID"])}
        if host_id not in members:
            api.add_host_to_group(group["ID"], host_id)
            actions.append(f"ajouté au groupe {host['group']}")

    for ini in host["initiators"]:
        found = initiators.get(ini["id"])
        state = _initiator_state(found, host_id)
        label = f"{'IQN' if ini['kind'] == 'iscsi' else 'WWPN'} {ini['id']}"
        try:
            if state == "absent":
                api.create_initiator(ini["kind"], ini["id"])
                api.attach_initiator(ini["kind"], ini["id"], host_id)
                actions.append(f"{label} créé et associé")
            elif state == "free":
                api.attach_initiator(ini["kind"], ini["id"], host_id)
                actions.append(f"{label} associé")
            elif state == "other":
                errors.append(f"{label} déjà associé au host {found.get('PARENTNAME') or found.get('PARENTID')} : non modifié")
        except DoradoAPIError as e:
            errors.append(f"{label} : {e}")
    return actions, errors
