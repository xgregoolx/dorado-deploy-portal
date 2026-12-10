"""Projet d'intégration : ce que l'intégrateur déclare sur la page d'accueil
avant de toucher aux baies (nombre de baies, type de réplication, variables
communes, nomenclature, accès à chaque baie).

Persisté en JSON (`backups/project.json`). C'est la source de vérité ; à
chaque enregistrement il est répercuté vers les registres existants pour
que les pages baie / réplication n'aient rien à ressaisir :
  - baies actives  -> backups/bays.json (BayRegistry)
  - plages réseau  -> backups/ip_allocations.json (IPPoolRegistry)
La nomenclature (gabarit commun + site/code par baie) est servie par
/api/naming?bay=..., les paramètres de réplication par /api/hypermetro/state.

Premier chargement sans project.json : construit depuis les fichiers
existants (bays.json, naming_config.json, pools) pour ne rien perdre.
"""

import copy
import ipaddress
import json
import os
import re

from app.bays import BayRegistry
from app.base_config import RAID_CHOICES
from app.dorado_api import DoradoAPI, DoradoAPIError
from app.hardware_layout import _service_role_label
from app.ip_pool import IPPoolError, IPPoolRegistry, _parse_range
from app.hosts import validate_hosts
from app.luns import validate_lun_groups
from app.naming import NamingConfig

REPLICATION_TYPES = {
    "none": "Aucune",
    "hypermetro": "HyperMetro",
    "hyperreplication": "HyperReplication",
}
# Réseau de stockage : switchs Huawei pilotés par le portail (onglet Switchs,
# VLANs) ou autre constructeur / pas de switch (ces écrans sont masqués).
NETWORK_VENDORS = ("huawei", "other")
DEFAULT_NETWORK = "huawei"
# Switchs Huawei (déroulé guidé, cf app/deploy.py) : compte créé à l'amorçage
# console (nom >= 6 caractères), ports du peer-link M-LAG (DAC inter-switch).
# sw1_ip..sw4_ip : IP de management (MEth0/0/0) posée à la main sur le switch.
# Vide : le déroulé en prend une dans la plage de management.
# Deux baies dans deux salles (HyperMetro) : `two_pairs` ajoute une 2e paire
# M-LAG (SW3/SW4, salle de la 2e baie, peer-link `peer_link2`), reliée à la
# 1re par le lien inter-salles `interlink` (mêmes ports sur les quatre switchs,
# Eth-Trunk M-LAG dos à dos qui transporte les VLAN de stockage).
NETWORK_DEFAULTS = {"user": "portal", "password": "", "peer_link": "40GE1/0/1,40GE1/0/2", "sw1_ip": "", "sw2_ip": "",
                    "two_pairs": False, "peer_link2": "40GE1/0/1,40GE1/0/2", "sw3_ip": "", "sw4_ip": "",
                    "interlink": ""}
SWITCH_IDS = ("sw1", "sw2", "sw3", "sw4")
SWITCH_PAIRS = (("sw1", "sw2"), ("sw3", "sw4"))
_SWITCH_PORT_RE = re.compile(r"^\d*GE\d+/\d+/\d+$")
NETWORK_ROLES = ["management", "iscsi", "nfs", "cifs", "replication"]
# Protocoles d'accès des hosts. FC : pas de LIF ni de réseau IP de service,
# les initiateurs sont des WWPN et le zoning est fait par l'équipe SAN.
ACCESS_PROTOCOLS = ["iscsi", "nfs", "cifs", "fc"]
IP_ACCESS_PROTOCOLS = ("iscsi", "nfs", "cifs")
# Lien de réplication entre baies : LIF IP dédiées ou ports FC zonés.
REPLICATION_LINKS = ("ip", "fc")
MAX_BAYS = 2
# IP de management usine d'un Dorado (contrôleur A ; B en .102).
FACTORY_IP = "192.168.128.101"
DEFAULT_TEMPLATE = "{SITE}_{BAY}_CTRL{CTRL}_{ROLE}{PORTNUM}"
# Storage pool créé par le déroulé guidé sur chaque baie (tous les disques).
DEFAULT_POOL_NAME = "StoragePool001"
DEFAULT_POOL_RAID = "5"  # RAID 6, défaut Huawei
DEFAULT_TIMEZONE = "Europe/Paris"
_TIMEZONE_RE = re.compile(r"^(UTC|[A-Za-z_]+(/[A-Za-z0-9_+\-]+){1,2})$")
POOL_NAME_RE = r"[A-Za-z0-9_.-]{1,31}"
REPLICATION_DEFAULTS = {
    "quorum_ip": "",
    "quorum_name": "quorum",
    "domain_name": "HM_Domain_1",
    "remote_user": "remote_admin",
    "ca_cn": "DoradoQuorumCA",
    "link": "ip",
}

# Famille d'appareil déclarée à la création (assistant). La détection en direct
# (app/device_profile.py) reste la source de vérité une fois la baie connectée ;
# la famille déclarée sert au préfixe du code baie et aux défauts avant connexion.
FAMILY_PREFIX = {"dorado": "DRD", "oceanprotect": "OP"}
DEFAULT_FAMILY = "dorado"

# Presets de topologie proposés par l'assistant « nouveau projet ». Chacun fixe le
# nombre de baies actives, la relation entre elles et la famille de chaque baie.
# L'air-gap OceanProtect reste hors périmètre (BCManager externe ou logiciel
# DataBackup d'une all-in-one, hors DeviceManager) : seule la HyperReplication,
# pilotable par le portail, figure ici (cf mémoire du lab, 2026-11-02).
TOPOLOGIES = {
    "dorado_single": {"bay_count": 1, "replication": "none", "families": ["dorado"]},
    "dorado_hypermetro": {"bay_count": 2, "replication": "hypermetro", "families": ["dorado", "dorado"]},
    "dorado_hyperreplication": {"bay_count": 2, "replication": "hyperreplication", "families": ["dorado", "dorado"]},
    "dorado_backup": {"bay_count": 2, "replication": "none", "families": ["dorado", "oceanprotect"]},
    "oceanprotect_single": {"bay_count": 1, "replication": "none", "families": ["oceanprotect"]},
    "oceanprotect_replication": {"bay_count": 2, "replication": "hyperreplication", "families": ["oceanprotect", "oceanprotect"]},
}
DEFAULT_TOPOLOGY = "dorado_single"


# Machine qui héberge le conteneur quorum (cf app/quorum_host.py). Les
# secrets (mot de passe, clé privée) sont à part et jamais renvoyés à l'UI.
QUORUM_HOST_DEFAULTS = {
    "quorum_mode": "local", "quorum_ssh_host": "", "quorum_ssh_port": "22", "quorum_ssh_user": "",
    "quorum_dir": "/opt/dorado-quorum", "quorum_sudo": "0",
}
QUORUM_SECRETS = ("quorum_ssh_password", "quorum_ssh_key")


class ProjectError(ValueError):
    pass


def switch_pairs(data):
    """Paires M-LAG du projet : [(sw1, sw2)], plus (sw3, sw4) avec deux baies
    en deux salles. La paire i dessert la baie i."""
    np = data.get("network_params") or {}
    two = bool(np.get("two_pairs")) and data.get("bay_count", 1) >= 2
    return list(SWITCH_PAIRS[: 2 if two else 1])


def active_switches(data):
    return [sw for pair in switch_pairs(data) for sw in pair]


def pair_index(sw_id):
    """0 pour SW1/SW2 (salle 1), 1 pour SW3/SW4 (salle 2)."""
    return next(i for i, pair in enumerate(SWITCH_PAIRS) if sw_id in pair)


def ip_service_roles(data):
    """Protocoles d'accès IP cochés (rôles des LIF de service à créer)."""
    return [r for r in IP_ACCESS_PROTOCOLS if r in data["common"]["protocols"]]


def uses_fc(data):
    """Accès hosts en FC ou réplication sur lien FC : ports FC à contrôler."""
    return "fc" in data["common"]["protocols"] or (
        data["replication"] != "none" and data["replication_params"]["link"] == "fc")


def replication_over_ip(data):
    return data["replication"] != "none" and data["replication_params"]["link"] == "ip"


# Réseaux qu'une baie peut redéfinir (sites ou salles sur des sous-réseaux
# différents) : sa plage a son propre pool, nommé "<rôle>@<id baie>".
BAY_NETWORK_ROLES = ("iscsi", "nfs", "cifs", "replication")
# Mode d'adressage d'un réseau : "range" = le portail prend les IP dans la
# plage ; "fixed" = adresses imposées par le client, saisies dans le projet
# (la plage n'est alors que le sous-réseau, en CIDR).
NETWORK_MODES = ("range", "fixed")
# Contrôleurs des LIF : A et B, plus C et D sur les baies à quatre contrôleurs.
CONTROLLERS = ("A", "B", "C", "D")
# IP de management : a et b toujours ; c et d seulement si saisies (baies à
# quatre contrôleurs), jamais prises automatiquement dans la plage.
MGMT_CONTROLLERS = ("a", "b", "c", "d")


# Réseaux qui admettent un 2e sous-réseau (deuxième fault domain / fabric :
# ex. iSCSI ou réplication 10.10.10.0/24 sur FT1 et 10.10.30.0/24 sur FT2), avec sa propre
# passerelle et son VLAN. Stocké sous "ft2" dans le réseau (commun ou de la
# baie), pool "<rôle>#2" (ou "<rôle>#2@<id baie>").
SUBNET2_ROLES = ("iscsi", "replication")


def bay_pool_key(role, bay_id):
    return f"{role}@{bay_id}"


def subnet2_key(role):
    return f"{role}#2"


def _empty_net():
    return {"range": "", "gateway": "", "vlan": ""}


def range_bounds(ip_range):
    """(première, dernière adresse) d'une plage CIDR ou a-b ; ValueError si invalide."""
    if "-" in ip_range:
        lo, hi = (ipaddress.IPv4Address(x.strip()) for x in ip_range.split("-", 1))
        return lo, hi
    net = ipaddress.ip_network(ip_range.strip(), strict=False)
    return net.network_address, net.broadcast_address


def ip_in_range(ip, ip_range):
    """`ip` dans la plage (CIDR ou intervalle a-b) ?"""
    try:
        lo, hi = range_bounds(ip_range)
        return lo <= ipaddress.IPv4Address(str(ip).strip()) <= hi
    except ValueError:
        return False


def bay_network(data, bay, role):
    """Réseau effectif d'une baie pour un rôle : (clé du pool, plage, passerelle,
    VLAN). Plage propre à la baie si déclarée (VLAN commun à défaut du sien),
    sinon le réseau commun."""
    common = data["common"]["networks"][role]
    mode = common.get("mode") or "range"
    own = ((bay.get("networks") or {}).get(role) or {}) if role in BAY_NETWORK_ROLES else {}
    if own.get("range"):
        return {"pool": bay_pool_key(role, bay["id"]), "range": own["range"], "gateway": own.get("gateway", ""),
                "vlan": own.get("vlan") or common.get("vlan", ""), "own": True, "mode": mode}
    return {"pool": role, "range": common["range"], "gateway": common["gateway"],
            "vlan": common.get("vlan", ""), "own": False, "mode": mode}


def bay_subnets(data, bay, role):
    """Sous-réseaux effectifs d'une baie pour un rôle : le réseau principal
    (ft=1), puis le 2e sous-réseau (ft=2) s'il est déclaré. Même forme que
    bay_network(). Sans VLAN propre, le FT2 prend celui du premier."""
    first = dict(bay_network(data, bay, role), ft=1)
    out = [first]
    if role in SUBNET2_ROLES:
        common = data["common"]["networks"][role].get("ft2") or {}
        own = (((bay.get("networks") or {}).get(role) or {}).get("ft2") or {})
        if own.get("range"):
            out.append({"pool": bay_pool_key(subnet2_key(role), bay["id"]), "range": own["range"],
                        "gateway": own.get("gateway", ""), "vlan": own.get("vlan") or common.get("vlan") or first["vlan"],
                        "own": True, "mode": first["mode"], "ft": 2})
        elif common.get("range"):
            out.append({"pool": subnet2_key(role), "range": common["range"], "gateway": common.get("gateway", ""),
                        "vlan": common.get("vlan") or first["vlan"], "own": False, "mode": first["mode"], "ft": 2})
    return out


def subnet_for_ip(subnets, ip):
    """Sous-réseau (parmi bay_subnets()) qui contient `ip`, None sinon."""
    return next((s for s in subnets if s["range"] and ip_in_range(ip, s["range"])), None)


def declared_ips(bay, role, controller):
    """IP imposées déclarées pour un contrôleur d'une baie (mode "fixed")."""
    return list(((bay.get("fixed_ips") or {}).get(role) or {}).get(controller) or [])


def all_networks(data):
    """Tous les pools déclarés : [(clé, libellé, {range, gateway, vlan})]."""
    out = []
    for role, net in data["common"]["networks"].items():
        out.append((role, role, {k: v for k, v in net.items() if k != "ft2"}))
        if role in SUBNET2_ROLES:
            # Toujours listé (même vide) : une plage FT2 vidée supprime son pool.
            out.append((subnet2_key(role), f"{role} FT2",
                        dict(net.get("ft2") or _empty_net(), mode=net.get("mode") or "range")))
    for bay in data["bays"]:
        for role, net in (bay.get("networks") or {}).items():
            # Le mode est celui du rôle (réseau commun).
            mode = data["common"]["networks"].get(role, {}).get("mode") or "range"
            code = bay.get("code") or bay["id"]
            if net.get("range"):
                out.append((bay_pool_key(role, bay["id"]), f"{role} {code}",
                            dict({k: v for k, v in net.items() if k != "ft2"}, mode=mode)))
            ft2 = net.get("ft2") or {}
            if role in SUBNET2_ROLES and ft2.get("range"):
                out.append((bay_pool_key(subnet2_key(role), bay["id"]), f"{role} FT2 {code}", dict(ft2, mode=mode)))
    return out


def _bay_id(index):
    return f"baie{index + 1}"


def _empty_bay(index, family=DEFAULT_FAMILY):
    return {"id": _bay_id(index), "code": f"{FAMILY_PREFIX[family]}{index + 1}", "site": "", "ip": FACTORY_IP,
            "user": "admin", "password": "", "family": family}


def _bays_from_families(families):
    """Baies d'un preset : code préfixé par famille et numéroté par famille
    (p. ex. Dorado + Sauvegarde -> DRD1, OP1 ; 2 OceanProtect -> OP1, OP2)."""
    bays, counters = [], {}
    for i, fam in enumerate(families):
        counters[fam] = counters.get(fam, 0) + 1
        bay = _empty_bay(i, fam)
        bay["code"] = f"{FAMILY_PREFIX[fam]}{counters[fam]}"
        bays.append(bay)
    return bays


def bays_from_topology(topology):
    """{bay_count, replication, bays} d'un preset (défaut si inconnu)."""
    preset = TOPOLOGIES.get(topology or DEFAULT_TOPOLOGY, TOPOLOGIES[DEFAULT_TOPOLOGY])
    return {"bay_count": preset["bay_count"], "replication": preset["replication"],
            "bays": _bays_from_families(preset["families"])}


class Project:
    def __init__(self, path, bays_file, pool_file, naming_file, replication_defaults=None):
        self.path = path
        self.bays_file = bays_file
        self.pool_file = pool_file
        self.naming_file = naming_file
        self.replication_defaults = {**REPLICATION_DEFAULTS, **(replication_defaults or {})}

    # ------------------------------------------------------------------
    # Lecture / migration
    # ------------------------------------------------------------------
    def load(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = self._from_legacy()
            self._write(data)
        return self._normalize(data)

    def _from_legacy(self):
        bays = BayRegistry(self.bays_file).load()
        naming = NamingConfig(self.naming_file).load()
        pools = IPPoolRegistry(self.pool_file).summary()
        project_bays = []
        for i, (bay_id, b) in enumerate(list(bays.items())[:MAX_BAYS]):
            project_bays.append({
                "id": _bay_id(i),
                "code": naming["bay"] if i == 0 and naming["bay"] else f"DRD{i + 1}",
                "site": naming["site"],
                "ip": b["ip"], "user": b.get("user", "admin"), "password": b.get("password", ""),
            })
        return {
            "name": "",
            "bay_count": max(1, len(project_bays)),
            "replication": "hypermetro" if len(project_bays) > 1 else "none",
            "common": {
                "ntp": [], "dns": [], "timezone": DEFAULT_TIMEZONE, "mtu": DoradoAPI.DEFAULT_LIF_MTU,
                "naming_template": naming["template"] or DEFAULT_TEMPLATE,
                "networks": {role: {"range": p["range"], "gateway": ""} for role, p in pools.items()},
            },
            "bays": project_bays,
            "replication_params": dict(self.replication_defaults),
        }

    def _normalize(self, data):
        data = copy.deepcopy(data)
        common = data.setdefault("common", {})
        common.setdefault("ntp", [])
        common.setdefault("dns", [])
        common.setdefault("timezone", DEFAULT_TIMEZONE)
        common.setdefault("mtu", DoradoAPI.DEFAULT_LIF_MTU)
        common.setdefault("naming_template", DEFAULT_TEMPLATE)
        common.setdefault("pool_name", DEFAULT_POOL_NAME)
        common.setdefault("pool_raid", DEFAULT_POOL_RAID)
        networks = common.setdefault("networks", {})
        for role in NETWORK_ROLES:
            net = networks.setdefault(role, {"range": "", "gateway": ""})
            net.setdefault("vlan", "")
            if net.get("mode") not in NETWORK_MODES:
                net["mode"] = "range"
            if role in SUBNET2_ROLES:
                net.setdefault("ft2", _empty_net())
        if not isinstance(common.get("protocols"), list) or not common["protocols"]:
            # Projets antérieurs : déduits des plages de service renseignées.
            common["protocols"] = [r for r in IP_ACCESS_PROTOCOLS if networks[r].get("range")] or ["iscsi"]
        bays = data.setdefault("bays", [])
        for b in bays:
            if b.get("family") not in FAMILY_PREFIX:
                b["family"] = DEFAULT_FAMILY
        while len(bays) < MAX_BAYS:
            bays.append(_empty_bay(len(bays)))
        for b in bays:
            # IP de management imposées par le client (vide : prise dans la plage).
            for c in MGMT_CONTROLLERS:
                b.setdefault(f"mgmt_ip_{c}", "")
            nets = b.setdefault("networks", {})
            fixed = b.setdefault("fixed_ips", {})
            for role in BAY_NETWORK_ROLES:
                nets.setdefault(role, _empty_net())
                if role in SUBNET2_ROLES:
                    nets[role].setdefault("ft2", _empty_net())
                for c in CONTROLLERS:
                    fixed.setdefault(role, {}).setdefault(c, [])
        data.setdefault("hosts", [])
        data.setdefault("lun_groups", [])
        data.setdefault("name", "")
        data.setdefault("bay_count", 1)
        data.setdefault("replication", "none")
        if data.get("network") not in NETWORK_VENDORS:
            data["network"] = DEFAULT_NETWORK
        data["network_params"] = {**NETWORK_DEFAULTS, **data.get("network_params", {})}
        data["replication_params"] = {**self.replication_defaults, **data.get("replication_params", {})}
        if data["replication_params"]["link"] not in REPLICATION_LINKS:
            data["replication_params"]["link"] = "ip"
        data["quorum_host"] = {**QUORUM_HOST_DEFAULTS, **data.get("quorum_host", {})}
        data.setdefault("quorum_secrets", {})
        return data

    def active_bays(self, data=None):
        data = data or self.load()
        return data["bays"][: data["bay_count"]]

    def public(self):
        """Pour l'UI : sans les mots de passe, avec l'état des pools."""
        data = self.load()
        for b in data["bays"]:
            b["has_password"] = bool(b.pop("password", ""))
        summary = IPPoolRegistry(self.pool_file).summary()

        def stats(net, key):
            p = summary.get(key)
            net["allocated"] = p["allocated"] if p else 0
            net["total"] = p["total"] if p else 0
            net["netmask"] = p["netmask"] if p else None

        for role, net in data["common"]["networks"].items():
            stats(net, role)
            if "ft2" in net:
                stats(net["ft2"], subnet2_key(role))
        for b in data["bays"]:
            for role, net in b["networks"].items():
                stats(net, bay_pool_key(role, b["id"]))
                if "ft2" in net:
                    stats(net["ft2"], bay_pool_key(subnet2_key(role), b["id"]))
        data["replication_types"] = REPLICATION_TYPES
        data["raid_choices"] = [{"value": v, "label": l} for v, l in RAID_CHOICES]
        np = data["network_params"]
        np["has_password"] = bool(np.pop("password", ""))
        secrets = data.pop("quorum_secrets", {})
        data["quorum_host"].update({f"has_{k}": bool(secrets.get(k)) for k in QUORUM_SECRETS})
        return data

    def naming_for(self, bay_id):
        data = self.load()
        bay = next((b for b in data["bays"] if b["id"] == bay_id), data["bays"][0])
        return {"site": bay["site"], "bay": bay["code"], "template": data["common"]["naming_template"]}

    def hosts(self):
        return self.load()["hosts"]

    def save_hosts(self, hosts):
        """Liste complète des hosts déclarés (onglet Hosts de la page baie)."""
        data = self.load()
        data["hosts"] = validate_hosts(hosts, [b["id"] for b in self.active_bays(data)], data["replication"])
        self._write(data)
        return data["hosts"]

    def lun_groups(self):
        return self.load()["lun_groups"]

    def save_lun_groups(self, groups):
        """Liste complète des groupes de LUN (onglet LUN de la page baie)."""
        data = self.load()
        data["lun_groups"] = validate_lun_groups(groups, [b["id"] for b in self.active_bays(data)],
                                                 data["replication"])
        self._write(data)
        return data["lun_groups"]

    def quorum_host(self, include_secrets=True):
        data = self.load()
        out = dict(data["quorum_host"])
        if include_secrets:
            out.update({k: data["quorum_secrets"].get(k, "") for k in QUORUM_SECRETS})
        else:
            out.update({f"has_{k}": bool(data["quorum_secrets"].get(k)) for k in QUORUM_SECRETS})
        return out

    def save_quorum_host(self, body):
        """Machine quorum (page HyperMetro). Un secret vide conserve l'actuel ;
        `clear_<secret>` l'efface."""
        data = self.load()
        qh = data["quorum_host"]
        mode = body.get("quorum_mode") or "local"
        if mode not in ("local", "ssh"):
            raise ProjectError(f"Mode inconnu : {mode}")
        qh["quorum_mode"] = mode
        for k in ("quorum_ssh_host", "quorum_ssh_user", "quorum_dir"):
            if k in body:
                qh[k] = str(body.get(k) or "").strip() or QUORUM_HOST_DEFAULTS[k]
        try:
            port = int(body.get("quorum_ssh_port") or 22)
        except (TypeError, ValueError):
            raise ProjectError("Port SSH invalide")
        if not 1 <= port <= 65535:
            raise ProjectError("Port SSH invalide")
        qh["quorum_ssh_port"] = str(port)
        qh["quorum_sudo"] = "1" if body.get("quorum_sudo") in (True, "1", "on", "true") else "0"
        if not qh["quorum_dir"].startswith("/"):
            raise ProjectError("Dossier d'installation : chemin absolu attendu")
        for k in QUORUM_SECRETS:
            if body.get(f"clear_{k}"):
                data["quorum_secrets"].pop(k, None)
            elif body.get(k):
                data["quorum_secrets"][k] = body[k] if k == "quorum_ssh_key" else str(body[k])
        if mode == "ssh":
            if not qh["quorum_ssh_host"] or not qh["quorum_ssh_user"]:
                raise ProjectError("Serveur quorum SSH : hôte et utilisateur requis")
            if not any(data["quorum_secrets"].get(k) for k in QUORUM_SECRETS):
                raise ProjectError("Serveur quorum SSH : mot de passe ou clé privée requis")
        self._write(data)
        return self.quorum_host(include_secrets=False)

    def replication_params(self):
        return self.load()["replication_params"]

    # ------------------------------------------------------------------
    # Enregistrement
    # ------------------------------------------------------------------
    def set_license(self, bay_id, filename, esn):
        """Associe un fichier de licence (déjà déposé) et son ESN à une baie du projet."""
        data = self.load()
        bay = next((b for b in data["bays"] if b["id"] == bay_id), None)
        if bay is None:
            raise ProjectError(f"Baie inconnue : {bay_id}")
        for other in data["bays"][: data["bay_count"]]:
            if other["id"] != bay_id and (other.get("license") or {}).get("esn") == esn:
                raise ProjectError(f"Cette licence (ESN {esn}) est déjà associée à {other.get('code') or other['id']}")
        if filename:
            bay["license"] = {"file": filename, "esn": esn}
        else:
            bay.pop("license", None)
        self._write(data)
        return data

    def save(self, body):
        current = self.load()
        data = self._validate(body, current)
        self._sync_pools(current, data)
        self._write(data)
        self._sync_bays(data)
        return data

    def _validate(self, body, current):
        data = copy.deepcopy(current)
        data["name"] = str(body.get("name") or "").strip()
        try:
            data["bay_count"] = int(body.get("bay_count") or 1)
        except (TypeError, ValueError):
            raise ProjectError("Nombre de baies invalide")
        if not 1 <= data["bay_count"] <= MAX_BAYS:
            raise ProjectError(f"Nombre de baies : 1 à {MAX_BAYS}")
        replication = body.get("replication") or "none"
        if replication not in REPLICATION_TYPES:
            raise ProjectError(f"Type de réplication inconnu : {replication}")
        if replication != "none" and data["bay_count"] < 2:
            raise ProjectError("La réplication nécessite deux baies")
        data["replication"] = replication
        if "network" in body:
            if body["network"] not in NETWORK_VENDORS:
                raise ProjectError(f"Réseau de stockage inconnu : {body['network']}")
            data["network"] = body["network"]
        if isinstance(body.get("network_params"), dict):
            src, np = body["network_params"], data["network_params"]
            np["user"] = str(src.get("user") or np["user"]).strip()
            np["peer_link"] = ",".join(p.strip() for p in str(src.get("peer_link") or np["peer_link"]).split(",") if p.strip())
            np["peer_link2"] = ",".join(p.strip() for p in str(src.get("peer_link2") or np["peer_link2"]).split(",") if p.strip())
            if "interlink" in src:
                np["interlink"] = ",".join(p.strip() for p in str(src.get("interlink") or "").split(",") if p.strip())
            if "two_pairs" in src:
                np["two_pairs"] = bool(src.get("two_pairs"))
            for field, label in (("peer_link", "peer-link salle 1"), ("peer_link2", "peer-link salle 2"),
                                 ("interlink", "lien inter-salles")):
                bad = [x for x in np[field].split(",") if x and not _SWITCH_PORT_RE.match(x)]
                if bad:
                    raise ProjectError(f"Ports du {label} invalides : {', '.join(bad)} (ex. 40GE1/0/1)")
            if set(np["interlink"].split(",")) & set(np["peer_link"].split(",") + np["peer_link2"].split(",")) - {""}:
                raise ProjectError("Lien inter-salles : un port est déjà dans un peer-link")
            if src.get("password"):
                np["password"] = _check_switch_password(src["password"])
            for sw in SWITCH_IDS:
                if f"{sw}_ip" in src:
                    value = str(src.get(f"{sw}_ip") or "").strip()
                    if value:
                        try:
                            value = str(ipaddress.IPv4Address(value))
                        except ValueError:
                            raise ProjectError(f"IP de management de {sw.upper()} invalide : {value}")
                    np[f"{sw}_ip"] = value
            if np["sw1_ip"] and np["sw1_ip"] == np["sw2_ip"]:
                raise ProjectError("Les deux switchs ont la même IP de management")
        if data["network_params"].get("two_pairs") and data["bay_count"] < 2:
            data["network_params"]["two_pairs"] = False  # une seule baie : une seule salle
        if data["network"] == "huawei" and len(data["network_params"]["user"]) < 6:
            raise ProjectError("Compte des switchs : 6 caractères minimum (« admin » est refusé par le switch)")

        common = body.get("common") or {}
        dc = data["common"]
        dc["ntp"] = _servers(common.get("ntp"), 2, "NTP")
        dc["dns"] = _servers(common.get("dns"), 3, "DNS")
        timezone = str(common.get("timezone") or "").strip() or DEFAULT_TIMEZONE
        if not _TIMEZONE_RE.match(timezone):
            raise ProjectError(f"Fuseau horaire invalide : {timezone} (ex. Europe/Paris)")
        dc["timezone"] = timezone
        try:
            dc["mtu"] = int(common.get("mtu") or DoradoAPI.DEFAULT_LIF_MTU)
        except (TypeError, ValueError):
            raise ProjectError("MTU invalide")
        if not 1280 <= dc["mtu"] <= 9000:
            raise ProjectError(f"MTU {dc['mtu']} hors plage [1280,9000]")
        dc["naming_template"] = str(common.get("naming_template") or "").strip() or DEFAULT_TEMPLATE
        pool_name = str(common.get("pool_name") or "").strip() or DEFAULT_POOL_NAME
        if not re.fullmatch(POOL_NAME_RE, pool_name):
            raise ProjectError("Nom du storage pool : 1 à 31 caractères parmi lettres, chiffres, _ - .")
        dc["pool_name"] = pool_name
        raid = str(common.get("pool_raid") or DEFAULT_POOL_RAID)
        if raid not in {v for v, _ in RAID_CHOICES}:
            raise ProjectError(f"Niveau RAID non proposé : {raid}")
        dc["pool_raid"] = raid
        if "protocols" in common:
            protocols = [p for p in ACCESS_PROTOCOLS if p in (common.get("protocols") or [])]
            if not protocols:
                raise ProjectError("Protocole d'accès des hosts : en cocher au moins un (iSCSI, NFS, CIFS ou FC)")
            dc["protocols"] = protocols
        for role in NETWORK_ROLES:
            src_net = (common.get("networks") or {}).get(role) or {}
            net = self._clean_network(src_net, role)
            mode = src_net.get("mode") or dc["networks"].get(role, {}).get("mode") or "range"
            if mode not in NETWORK_MODES:
                raise ProjectError(f"Mode d'adressage {role} inconnu : {mode}")
            if role in SUBNET2_ROLES:
                net["ft2"] = self._clean_ft2(net, src_net.get("ft2"), role, mode)
            if mode == "fixed" and net["range"] and "-" in net["range"]:
                raise ProjectError(f"Réseau {role} en adresses imposées : déclarer le sous-réseau en CIDR "
                                   "(ex. 10.0.20.0/24), pas un intervalle")
            dc["networks"][role] = dict(net, mode=mode)
        # Vérifié avant toute écriture pour ne pas appliquer une partie des plages.
        pools = IPPoolRegistry(self.pool_file)
        for role, net in dc["networks"].items():
            for key, n in ((role, net), (subnet2_key(role), net.get("ft2"))):
                allocated = pools.allocations(key) if n is not None else []
                if allocated and not n["range"] and pools.has_pool(key):
                    raise ProjectError(f"Plage {key} : {len(allocated)} IP déjà allouée(s), la plage ne peut pas être retirée")

        incoming = body.get("bays") or []
        for i, bay in enumerate(data["bays"]):
            src = incoming[i] if i < len(incoming) else {}
            bay["code"] = str(src.get("code", bay["code"]) or "").strip()
            bay["site"] = str(src.get("site", bay["site"]) or "").strip()
            bay["ip"] = str(src.get("ip", bay["ip"]) or "").strip()
            bay["user"] = str(src.get("user", bay["user"]) or "").strip() or "admin"
            if src.get("family") in FAMILY_PREFIX:
                bay["family"] = src["family"]
            if src.get("password"):
                bay["password"] = src["password"]
            for ctrl in MGMT_CONTROLLERS:
                key = f"mgmt_ip_{ctrl}"
                value = str(src.get(key, bay.get(key, "")) or "").strip()
                if value:
                    try:
                        value = str(ipaddress.IPv4Address(value))
                    except ValueError:
                        raise ProjectError(f"{bay['code'] or bay['id']} : IP de management du contrôleur "
                                           f"{ctrl.upper()} invalide : {value}")
                bay[key] = value
            for role, net in (src.get("networks") or {}).items():
                if role in BAY_NETWORK_ROLES:
                    label = f"{bay['code'] or bay['id']} {role}"
                    clean = self._clean_network(net, label)
                    if role in SUBNET2_ROLES:
                        clean["ft2"] = self._clean_ft2(clean, (net or {}).get("ft2"), label, dc["networks"][role]["mode"])
                    bay["networks"][role] = clean
            for role, per_ctrl in (src.get("fixed_ips") or {}).items():
                if role not in BAY_NETWORK_ROLES:
                    continue
                for c in CONTROLLERS:
                    values = (per_ctrl or {}).get(c) or []
                    if isinstance(values, str):
                        values = re.split(r"[\s,;]+", values)
                    clean = []
                    for v in values:
                        v = str(v).strip()
                        if not v:
                            continue
                        try:
                            clean.append(str(ipaddress.IPv4Address(v)))
                        except ValueError:
                            raise ProjectError(f"{bay['code'] or bay['id']} {role} contrôleur {c} : IP invalide {v}")
                    bay["fixed_ips"][role][c] = clean
            if i < data["bay_count"]:
                label = f"Baie {i + 1}"
                _check_ip(bay["ip"], f"{label} : IP d'accès")
                if not bay["code"]:
                    raise ProjectError(f"{label} : code baie requis (jeton {{BAY}} de la nomenclature)")
                if not bay["password"]:
                    raise ProjectError(f"{label} : mot de passe requis")
        for bay in data["bays"]:
            for role, net in bay["networks"].items():
                for key, n, label in ((bay_pool_key(role, bay["id"]), net, role),
                                      (bay_pool_key(subnet2_key(role), bay["id"]), net.get("ft2"), f"{role} FT2")):
                    if n is not None and not n["range"] and pools.has_pool(key) and pools.allocations(key):
                        raise ProjectError(f"Plage {label} de {bay['code']} : {len(pools.allocations(key))} IP déjà "
                                           "allouée(s), la plage ne peut pas être retirée")
        fixed = [(f"{b['code']} contrôleur {c.upper()}", b[f"mgmt_ip_{c}"])
                 for b in data["bays"][: data["bay_count"]] for c in MGMT_CONTROLLERS if b[f"mgmt_ip_{c}"]]
        fixed += [(f"{b['code']} {role} contrôleur {c}", ip) for b in data["bays"][: data["bay_count"]]
                  for role in BAY_NETWORK_ROLES for c in CONTROLLERS for ip in b["fixed_ips"][role][c]]
        if data["network"] == "huawei":
            fixed += [(sw.upper(), data["network_params"][f"{sw}_ip"]) for sw in active_switches(data) if data["network_params"].get(f"{sw}_ip")]
        seen = {}
        for label, ip in fixed:
            if ip in seen:
                raise ProjectError(f"IP {ip} saisie deux fois : {seen[ip]} et {label}")
            seen[ip] = label
        # Deux baies d'usine sur 192.168.128.101 : admis, le déroulé les
        # départage par ARP + ESN de la licence (cf app/preflight.py).
        if (data["bay_count"] == 2 and data["bays"][0]["ip"] == data["bays"][1]["ip"]
                and data["bays"][0]["ip"] != FACTORY_IP):
            raise ProjectError("Les deux baies ont la même IP d'accès : seule l'IP d'usine "
                               f"{FACTORY_IP} peut être partagée (baies départagées par ARP et ESN)")

        params = body.get("replication_params") or {}
        rp = data["replication_params"]
        for key in REPLICATION_DEFAULTS:
            if key in params:
                rp[key] = str(params[key] or "").strip() or self.replication_defaults[key]
        if rp["link"] not in REPLICATION_LINKS:
            raise ProjectError(f"Lien de réplication inconnu : {rp['link']}")
        if replication == "hypermetro" and rp["quorum_ip"]:
            _check_ip(rp["quorum_ip"], "IP du serveur quorum")
        return data

    @staticmethod
    def _clean_network(net, label):
        ip_range = str(net.get("range") or "").strip()
        gateway = str(net.get("gateway") or "").strip()
        if gateway:
            _check_ip(gateway, f"Passerelle {label}")
        if ip_range:
            try:
                next(iter(_parse_range(ip_range)), None)
            except (ValueError, IPPoolError) as e:
                raise ProjectError(f"Plage {label} invalide : {e}")
        vlan = str(net.get("vlan") or "").strip()
        if vlan and (not vlan.isdigit() or not 1 <= int(vlan) <= 4094):
            raise ProjectError(f"VLAN {label} : nombre entre 1 et 4094")
        return {"range": ip_range, "gateway": gateway, "vlan": vlan}

    def _clean_ft2(self, first, src, label, mode):
        """2e sous-réseau (FT2) d'un réseau : après le premier, sans le chevaucher."""
        ft2 = self._clean_network(src or {}, f"{label} FT2")
        if not ft2["range"]:
            return ft2
        if not first["range"]:
            raise ProjectError(f"Réseau {label} : renseigner le premier sous-réseau avant le FT2")
        if mode == "fixed" and "-" in ft2["range"]:
            raise ProjectError(f"Réseau {label} FT2 en adresses imposées : déclarer le sous-réseau en CIDR "
                               "(ex. 10.10.30.0/24), pas un intervalle")
        (a0, a1), (b0, b1) = range_bounds(first["range"]), range_bounds(ft2["range"])
        if a0 <= b1 and b0 <= a1:
            raise ProjectError(f"Réseau {label} : le FT2 ({ft2['range']}) chevauche le premier sous-réseau "
                               f"({first['range']})")
        return ft2

    def _sync_pools(self, current, data):
        """Plages déclarées -> pools d'allocation. Une plage vidée supprime
        le pool seulement s'il n'a encore rien alloué."""
        pools = IPPoolRegistry(self.pool_file)
        summary = pools.summary()
        declared = {key for key, _, net in all_networks(data)}
        for key in summary:
            # Plage propre à une baie retirée : son pool disparaît (vérifié vide à l'enregistrement).
            if "@" in key and key not in declared:
                try:
                    pools.delete_pool(key)
                except IPPoolError as e:
                    raise ProjectError(f"Plage {key} : {e}")
        for role, _, net in all_networks(data):
            existing = summary.get(role)
            try:
                if net["range"] and (not existing or existing["range"] != net["range"]):
                    pools.define_pool(role, net["range"])
                elif not net["range"] and existing:
                    pools.delete_pool(role)
            except IPPoolError as e:
                raise ProjectError(f"Plage {role} : {e}")
            except ValueError as e:
                raise ProjectError(f"Plage {role} invalide : {e}")
        self.sync_gateways(data, pools)

    def sync_gateways(self, data, pools=None):
        """Passerelles déclarées -> pools : la passerelle n'est jamais attribuée."""
        pools = pools or IPPoolRegistry(self.pool_file)
        for key, _, net in all_networks(data):
            pools.set_gateway(key, (net.get("gateway") or "").strip() or None)
            pools.set_fixed(key, net.get("mode") == "fixed")

    def _sync_bays(self, data):
        registry = BayRegistry(self.bays_file)
        registry._save({
            b["id"]: {"label": f"{b['code']} ({b['ip']})", "ip": b["ip"], "user": b["user"],
                      "password": b["password"]}
            for b in self.active_bays(data)
        })

    def _write(self, data):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)

    # ------------------------------------------------------------------
    # Avancement d'une baie (tableau de bord de l'accueil, lecture seule)
    # ------------------------------------------------------------------
    def bay_progress(self, bay_id):
        data = self.load()
        bay = next((b for b in self.active_bays(data) if b["id"] == bay_id), None)
        if bay is None:
            raise KeyError(f"Baie inconnue : {bay_id}")
        common = data["common"]
        steps = []
        try:
            with DoradoAPI(bay["ip"], bay["user"], bay["password"]) as api:
                system = api.get_system_info()
                try:
                    licensed = bool(api.get_active_license())
                except DoradoAPIError:
                    licensed = None
                steps.append(_step("license", "Licence", licensed, "active" if licensed else "aucune licence active"))

                pools = api.get_storage_pools() or []
                steps.append(_step("pool", "Storage pool", bool(pools),
                                   ", ".join(p["NAME"] for p in pools) or "aucun pool"))

                ntp_conf = (api.get_ntp() or [{}])[0]
                ntp = [s for s in (ntp_conf.get("CMO_SYS_NTP_CLNT_CONF_SERVER_IP") or "").split(",") if s]
                ntp_step = _compare_step("ntp", "NTP", ntp, common["ntp"])
                if ntp and ntp_conf.get("CMO_SYS_NTP_CLNT_CONF_SWITCH") != "1":
                    ntp_step.update(state="diff", detail=ntp_step["detail"] + " (désactivé)")
                steps.append(ntp_step)

                dns_conf = api.get_dns() or {}
                try:
                    dns = [s for s in json.loads(dns_conf.get("ADDRESS") or "[]") if s]
                except ValueError:
                    dns = []
                steps.append(_compare_step("dns", "DNS", dns, common["dns"]))

                try:
                    tz = api.get_timezone()
                    steps.append(_compare_step("timezone", "Fuseau horaire", [tz] if tz else [], [common["timezone"]]))
                except DoradoAPIError:
                    pass

                lifs = api.get_lifs() or []
                roles = {}
                for lif in lifs:
                    roles.setdefault(_service_role_label(lif), []).append(lif)
                mgmt = [l.get("IPV4ADDR") for l in roles.get("management", [])]
                mgmt_done = bool(mgmt) and not any(ip.startswith("192.168.128.") for ip in mgmt)
                steps.append(_step("mgmt", "Management", mgmt_done,
                                   ", ".join(mgmt) + (" (IP usine)" if not mgmt_done and mgmt else "")))
                service = {r: len(v) for r, v in roles.items() if r not in ("management", "replication", "maintenance")}
                if ip_service_roles(data) or service:
                    steps.append(_step("service", "LIF service", bool(service),
                                       ", ".join(f"{n} {r}" for r, n in sorted(service.items())) or "aucune"))
                if "fc" in data["common"]["protocols"] or not replication_over_ip(data) and data["replication"] != "none":
                    try:
                        fc_ports = api.get_fc_ports() or []
                        up = sum(p.get("RUNNINGSTATUS") == "10" for p in fc_ports)
                        steps.append(_step("fc", "Ports FC", up > 0, f"{up}/{len(fc_ports)} up"))
                    except DoradoAPIError:
                        steps.append(_step("fc", "Ports FC", None, "lecture impossible"))
                if replication_over_ip(data):
                    repl = len(roles.get("replication", []))
                    steps.append(_step("replication", "LIF réplication", repl > 0, f"{repl} LIF"))
                expected = [h["name"] for h in data["hosts"] if bay_id in h["bays"]]
                try:
                    present = {h["NAME"] for h in api.get_hosts()}
                except DoradoAPIError:
                    present = None
                if present is None:
                    steps.append(_step("hosts", "Hosts", None, "lecture impossible"))
                elif expected:
                    missing = [n for n in expected if n not in present]
                    steps.append(_step("hosts", "Hosts", not missing,
                                       f"{len(expected) - len(missing)}/{len(expected)} déclarés présents"
                                       + (f" (manque {', '.join(missing[:3])}{'…' if len(missing) > 3 else ''})" if missing else "")))
                else:
                    steps.append(_step("hosts", "Hosts", bool(present),
                                       f"{len(present)} host(s) sur la baie, aucun déclaré dans le projet"))
                expected_luns = [l["name"] for g in data["lun_groups"] if bay_id in g["bays"] for l in g["luns"]]
                if expected_luns:
                    try:
                        present_luns = {l["NAME"] for l in api.get_luns()}
                        missing = [n for n in expected_luns if n not in present_luns]
                        steps.append(_step("luns", "LUN", not missing,
                                           f"{len(expected_luns) - len(missing)}/{len(expected_luns)} déclarées présentes"))
                    except DoradoAPIError:
                        steps.append(_step("luns", "LUN", None, "lecture impossible"))
            return {
                "bay": bay_id, "reachable": True,
                "system": {"esn": system.get("ID"), "name": system.get("NAME"),
                           "model": system.get("productModeString"),
                           "version": system.get("pointRelease") or system.get("PRODUCTVERSION"),
                           "health_ok": system.get("HEALTHSTATUS") == "1"},
                "steps": steps,
            }
        except Exception as e:  # baie injoignable, identifiants faux...
            return {"bay": bay_id, "reachable": False, "error": str(e), "steps": steps}


def _step(key, label, done, detail=""):
    return {"key": key, "label": label, "state": "unknown" if done is None else ("done" if done else "todo"),
            "detail": detail}


def _compare_step(key, label, actual, expected):
    """done = conforme au projet ; diff = configuré mais différent ; todo = rien."""
    detail = ", ".join(actual) or "non configuré"
    if not actual:
        return _step(key, label, False, detail)
    if expected and set(actual) != set(expected):
        return {"key": key, "label": label, "state": "diff",
                "detail": f"{detail} (projet : {', '.join(expected)})"}
    return _step(key, label, True, detail)


def _servers(values, maximum, label):
    servers = [str(v).strip() for v in (values or []) if v and str(v).strip()]
    if len(servers) > maximum:
        raise ProjectError(f"{label} : {maximum} serveurs maximum")
    return servers


def _check_switch_password(pwd):
    """Politique des comptes administrateurs Huawei YunShan : 8 à 16 caractères,
    chiffre, minuscule, majuscule et caractère spécial."""
    classes = [r"\d", r"[a-z]", r"[A-Z]", r"[^0-9a-zA-Z]"]
    if not 8 <= len(pwd) <= 16 or not all(re.search(c, pwd) for c in classes):
        raise ProjectError("Mot de passe des switchs : 8 à 16 caractères avec chiffre, minuscule, "
                           "majuscule et caractère spécial (politique Huawei)")
    if " " in pwd or "?" in pwd:
        raise ProjectError("Mot de passe des switchs : ni espace ni « ? » (interprétés par la CLI)")
    return pwd


def _check_ip(value, label):
    try:
        ipaddress.ip_address(value)
    except ValueError:
        raise ProjectError(f"{label} invalide : {value or '(vide)'}")
