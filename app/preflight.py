"""Contrôle avant déploiement (lot 1 du déroulé guidé intégrateur).

`run(project, switches_count)` relit le projet ENREGISTRÉ et renvoie :
- `checks` : liste de contrôles {id, level, title, detail, section}, `level`
  valant "error" (bloquant), "warning" (à lire, non bloquant) ou "ok" ;
- `ready` : aucun contrôle "error" ;
- `plan` : étapes du déroulé prévu pour ce projet (aperçu ; le moteur du
  lot 2 repartira de la même liste).

Rien n'est envoyé aux baies : ce contrôle est purement local (projet, pools,
fichiers de licence, interfaces et privilèges du poste).

Identification des baies : en sortie d'usine les deux Dorado répondent sur
la même IP (192.168.128.101). Le déroulé les départage par ARP (une MAC par
baie, cf app/arp_discovery.py), épingle chaque MAC (`ip neigh`) puis lit
l'ESN de la baie : l'ESN contenu dans le fichier de licence déposé pour
chaque baie du projet dit laquelle est DRD1 et laquelle est DRD2.
"""

import ipaddress
import json
import os
import subprocess

from app.ip_pool import IPPoolRegistry
from app.project import (CONTROLLERS, FACTORY_IP, REPLICATION_TYPES, all_networks, bay_network, bay_subnets, declared_ips,
                         active_switches, ip_service_roles,
                         replication_over_ip, switch_pairs, uses_fc)

FACTORY_NET = ipaddress.ip_network("192.168.0.0/16")
SERVICE_ROLES = ("iscsi", "nfs", "cifs")


def _check(checks, id_, level, title, detail="", section=None):
    checks.append({"id": id_, "level": level, "title": title, "detail": detail, "section": section})


def _range_bounds(value):
    """(premier, dernier, taille) d'une plage/CIDR, ou None si invalide/vide."""
    if not value:
        return None
    try:
        if "-" in value:
            start_s, end_s = (p.strip() for p in value.split("-", 1))
            start, end = ipaddress.ip_address(start_s), ipaddress.ip_address(end_s)
            if end < start:
                return None
            return start, end, int(end) - int(start) + 1
        net = ipaddress.ip_network(value, strict=False)
        hosts = max(net.num_addresses - 2, 1) if net.prefixlen < 31 else net.num_addresses
        return net.network_address, net.broadcast_address, hosts
    except ValueError:
        return None



def _local_ipv4():
    """[(interface, IPv4Interface)] du poste qui héberge le portail."""
    try:
        out = subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=5).stdout
        data = json.loads(out or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    result = []
    for itf in data:
        for a in itf.get("addr_info", []):
            try:
                result.append((itf["ifname"], ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}")))
            except (KeyError, ValueError):
                pass
    return result


def _check_networks(checks, data, bays, pools_summary):
    nets = {key: net for key, _, net in all_networks(data)}
    label_of = {key: label for key, label, _ in all_networks(data)}
    bounds = {}
    for role, net in nets.items():
        if net.get("range"):
            b = _range_bounds(net["range"])
            if b is None:
                _check(checks, f"net.{role}.invalid", "error", f"Plage {label_of[role]} invalide", net["range"], "networks")
            else:
                # La passerelle n'est jamais attribuée : elle ne compte pas si elle est dans la plage.
                try:
                    gw = ipaddress.ip_address((net.get("gateway") or "").strip())
                    if b[0] <= gw <= b[1]:
                        b = (b[0], b[1], b[2] - 1)
                except ValueError:
                    pass
                bounds[role] = b

    mgmt = nets.get("management", {})
    # contrôleurs A et B de chaque baie, + MEth0/0/0 des deux switchs Huawei
    need = 2 * len(bays) + (2 if data.get("network") == "huawei" else 0)
    if "management" not in bounds:
        _check(checks, "net.management", "error", "Réseau de management non renseigné",
               "Plage où seront prises les IP définitives des contrôleurs A et B de chaque baie.", "networks")
    elif not (pools_summary.get("management") or {}).get("netmask"):
        _check(checks, "net.management", "error", "Plage de management à déclarer en CIDR",
               "Le masque des IP de management en est déduit (ex. 10.0.10.128/27).", "networks")
    elif mgmt.get("mode") == "fixed":
        _check(checks, "net.management", "ok", "Réseau de management (adresses imposées)",
               f"{mgmt['range']} · IP saisies par équipement", "networks")
    elif bounds["management"][2] < need:
        _check(checks, "net.management", "error", "Plage de management trop petite",
               f"{bounds['management'][2]} IP pour {need} adresses (contrôleurs"
               + (" et switchs" if data.get("network") == "huawei" else "") + ").", "networks")
    else:
        _check(checks, "net.management", "ok", "Réseau de management",
               f"{mgmt['range']} · {need} IP nécessaires", "networks")
    if "management" in bounds and not mgmt.get("gateway"):
        _check(checks, "net.management.gw", "warning", "Pas de passerelle de management",
               "Les baies ne seront joignables que depuis leur propre sous-réseau.", "networks")

    for role, net in nets.items():
        gw, mask = net.get("gateway"), (pools_summary.get(role) or {}).get("netmask")
        if not gw or role not in bounds:
            continue
        try:
            gw_ip = ipaddress.ip_address(gw)
        except ValueError:
            _check(checks, f"net.{role}.gw", "error", f"Passerelle {label_of[role]} invalide", gw, "networks")
            continue
        if mask:
            subnet = ipaddress.ip_network(f"{bounds[role][0]}/{mask}", strict=False)
            if gw_ip not in subnet:
                _check(checks, f"net.{role}.gw", "error", f"Passerelle {label_of[role]} hors sous-réseau",
                       f"{gw} n'est pas dans {subnet}.", "networks")

    def effective(role):
        """Plage utilisée par chaque baie pour `role` : [(baie, clé du pool)]."""
        return [(b, bay_network(data, b, role)["pool"]) for b in bays]

    def where(role):
        return " / ".join(f"{b.get('code') or b['id']} {nets[k]['range']}" for b, k in effective(role))

    wanted = ip_service_roles(data)
    missing = [f"{r.upper()} ({b.get('code') or b['id']})" if len(bays) > 1 else r.upper()
               for r in wanted for b, k in effective(r) if k not in bounds]
    if missing:
        _check(checks, "net.service", "error", "Réseau de service non renseigné",
               f"Protocole coché sans plage IP : {', '.join(missing)}.", "networks")
    elif wanted:
        _check(checks, "net.service", "ok", "Réseaux de service",
               " · ".join(f"{r.upper()} {where(r)}" for r in wanted), "networks")
    if "fc" in data["common"]["protocols"]:
        _check(checks, "net.fc", "warning", "Hosts en FC : zoning à la charge du client",
               "Le portail ne configure pas la fabric SAN. Le déroulé fournit les WWPN des ports FC des baies "
               "à transmettre à l'équipe SAN, puis attend la confirmation du zoning.", "common")

    if replication_over_ip(data):
        if all(k in bounds for _, k in effective("replication")):
            _check(checks, "net.replication", "ok", "Réseau de réplication", where("replication"), "networks")
        else:
            _check(checks, "net.replication", "error", "Réseau de réplication non renseigné",
                   f"Requis pour {REPLICATION_TYPES[data['replication']]} sur lien IP.", "networks")
    elif data["replication"] != "none":
        _check(checks, "net.replication", "ok", "Réplication sur lien FC",
               "Pas de LIF de réplication : les ports FC des deux baies doivent être zonés entre eux.", "replication")

    roles = sorted(bounds)
    for i, a in enumerate(roles):
        for b in roles[i + 1:]:
            (a0, a1, _), (b0, b1, _) = bounds[a], bounds[b]
            if a0 <= b1 and b0 <= a1:
                _check(checks, f"net.overlap.{a}.{b}", "error", f"Plages {label_of[a]} et {label_of[b]} qui se chevauchent",
                       f"{nets[a]['range']} / {nets[b]['range']}", "networks")


def _check_bays(checks, data, bays, license_dir):
    esns = {}
    for i, bay in enumerate(bays):
        label = bay.get("code") or bay["id"]
        if not bay.get("password"):
            _check(checks, f"bay.{bay['id']}.password", "error", f"{label} : mot de passe manquant", "", "bays")
        lic = bay.get("license") or {}
        path = os.path.join(license_dir, lic.get("file", "")) if lic.get("file") else None
        if not lic.get("file"):
            _check(checks, f"bay.{bay['id']}.license", "error", f"{label} : licence à déposer",
                   "Son ESN sert aussi à reconnaître la baie quand les deux répondent sur l'IP d'usine.", "licenses")
        elif not os.path.exists(path):
            _check(checks, f"bay.{bay['id']}.license", "error", f"{label} : fichier de licence introuvable",
                   f"{lic['file']} (projet chargé depuis un autre poste ?) : le déposer à nouveau.", "licenses")
        else:
            esns.setdefault(lic.get("esn"), []).append(label)
            _check(checks, f"bay.{bay['id']}.license", "ok", f"{label} : licence", f"ESN {lic.get('esn')}", "licenses")
    for esn, labels in esns.items():
        if len(labels) > 1:
            _check(checks, f"license.dup.{esn}", "error", "Même licence pour deux baies",
                   f"{' et '.join(labels)} ont la licence de l'ESN {esn}.", "licenses")


def _check_gateways(checks, data, pools):
    """Passerelle déjà attribuée à un équipement (allocation antérieure au
    filtrage des passerelles) : à libérer avant de déployer."""
    for role, label, net in all_networks(data):
        gw = (net.get("gateway") or "").strip()
        holder = pools.owner_of(gw) if gw else None
        if holder:
            _check(checks, f"net.{role}.gw_allocated", "error", f"Passerelle {label} attribuée à un équipement",
                   f"{gw} est attribuée à {holder} (allocation antérieure) : vérifier que l'équipement ne la porte pas, "
                   "puis retirer cette entrée de backups/ip_allocations.json.", "networks")


def _check_switch_ips(checks, data, pools):
    """IP de management saisies pour les switchs : dans la plage, pas prises par autre chose."""
    np = data["network_params"]
    _check_fixed_mgmt(checks, data, pools, [
        (f"switch.{sw}.ip", sw.upper(), np.get(f"{sw}_ip"), f"{sw}:MEth0/0/0", "switches",
         "posée à la main : amorçage console inutile si le switch répond en NETCONF")
        for sw in active_switches(data) if np.get(f"{sw}_ip")])


def _check_declared(checks, data, bays, pools):
    """Réseaux en adresses imposées : chaque équipement doit avoir ses IP, dans
    le sous-réseau, hors passerelle et non prises par un autre."""
    if data["common"]["networks"]["management"].get("mode") == "fixed":
        missing = [f"{b.get('code') or b['id']} contrôleur {c.upper()}" for b in bays for c in ("a", "b")
                   if not b.get(f"mgmt_ip_{c}")]
        if data.get("network") == "huawei":
            missing += [sw.upper() for sw in active_switches(data) if not data["network_params"].get(f"{sw}_ip")]
        if missing:
            _check(checks, "net.management.declared", "error", "IP de management à saisir",
                   f"Réseau en adresses imposées, IP manquante pour : {', '.join(missing)}.", "bays")
    roles = ip_service_roles(data) + (["replication"] if replication_over_ip(data) else [])
    for role in roles:
        if data["common"]["networks"][role].get("mode") != "fixed":
            continue
        problems, count = [], 0
        for b in bays:
            subnets = [s for s in bay_subnets(data, b, role) if s["range"]]
            gateways = {s["gateway"] for s in subnets if s["gateway"]}
            # Sous-réseau principal et FT2 éventuel : l'IP doit tomber dans l'un des deux.
            addresses = set().union(*(pools.addresses(s["pool"]) for s in subnets)) if subnets else set()
            ranges = " / ".join(s["range"] for s in subnets)
            # C et D n'existent que sur les baies à quatre contrôleurs : vides, ils sont ignorés.
            if not any(declared_ips(b, role, c) for c in CONTROLLERS):
                problems.append(f"{b.get('code') or b['id']} : aucune IP")
            elif not all(declared_ips(b, role, c) for c in ("A", "B")):
                empty = [c for c in ("A", "B") if not declared_ips(b, role, c)]
                _check(checks, f"net.{role}.{b['id']}.declared_ab", "warning",
                       f"{b.get('code') or b['id']} : pas d'IP {role} sur le contrôleur {', '.join(empty)}",
                       "Sans LIF sur les deux contrôleurs, la perte d'un contrôleur coupe l'accès.", "networks")
            for c in CONTROLLERS:
                ips = declared_ips(b, role, c)
                count += len(ips)
                who = f"{b.get('code') or b['id']} {c}"
                for ip in ips:
                    holder = pools.owner_of(ip)
                    if ip in gateways:
                        problems.append(f"{who} : {ip} = passerelle")
                    elif addresses and ip not in addresses:
                        problems.append(f"{who} : {ip} hors de {ranges}")
                    elif holder and not holder.startswith(f"{b['id']}:ctrl{c}"):
                        problems.append(f"{who} : {ip} déjà attribuée à {holder}")
        if problems:
            _check(checks, f"net.{role}.declared", "error", f"IP {role} imposées à corriger",
                   " · ".join(problems), "networks")
        else:
            _check(checks, f"net.{role}.declared", "ok", f"IP {role} imposées", f"{count} IP déclarées", "networks")


def _check_bay_mgmt_ips(checks, data, bays, pools):
    """IP de management imposées par le client pour les contrôleurs des baies."""
    _check_fixed_mgmt(checks, data, pools, [
        (f"bay.{b['id']}.mgmt_{c}", f"{b.get('code') or b['id']} contrôleur {c.upper()}", b.get(f"mgmt_ip_{c}"),
         f"{b['id']}:ctrl{c.upper()}/MGMT", "bays", "imposée dans le projet")
        for b in bays for c in ("a", "b", "c", "d") if b.get(f"mgmt_ip_{c}")])


def _check_fixed_mgmt(checks, data, pools, items):
    addresses = set(pools.addresses("management"))
    gateway = (data["common"]["networks"]["management"].get("gateway") or "").strip()
    for check_id, label, ip, owner, section, note in items:
        holder = pools.owner_of(ip)
        if ip == gateway:
            _check(checks, check_id, "error", f"IP de {label} = passerelle de management",
                   f"{ip} est la passerelle du réseau de management.", section)
        elif addresses and ip not in addresses:
            _check(checks, check_id, "error", f"IP de {label} hors plage de management",
                   f"{ip} n'est pas dans {data['common']['networks']['management'].get('range')}.", section)
        elif holder not in (None, owner):
            _check(checks, check_id, "error", f"IP de {label} déjà attribuée",
                   f"{ip} est attribuée à {holder}.", section)
        else:
            _check(checks, check_id, "ok", f"IP de {label}", f"{ip} ({note}).", section)


def _check_switches(checks, data):
    from app.switch_console import serial_devices
    from app.vlans import VlanCatalog
    np = data["network_params"]
    if np.get("password"):
        _check(checks, "switch.password", "ok", "Compte des switchs", np["user"], "switches")
    else:
        _check(checks, "switch.password", "error", "Mot de passe des switchs manquant",
               "Posé sur la console et sur le compte du portail à l'amorçage.", "switches")
    two = len(switch_pairs(data)) > 1
    for key, field, label in (("peer_link", "peer_link", "Peer-link" + (" salle 1" if two else "")),
                              ("peer_link2", "peer_link2", "Peer-link salle 2"))[: 2 if two else 1]:
        ports = [p for p in np.get(field, "").split(",") if p]
        if len(ports) < 2:
            _check(checks, f"switch.{key}", "warning", f"{label} sur un seul port",
                   "Deux ports recommandés pour le lien entre switchs.", "switches")
    if two:
        inter = [p for p in np.get("interlink", "").split(",") if p]
        if not inter:
            _check(checks, "switch.interlink", "warning", "Lien inter-salles non saisi",
                   "Deux paires M-LAG : sans les ports du lien inter-salles, le portail ne relie pas les salles "
                   "(VLAN de stockage et réplication à étendre à la main).", "switches")
        else:
            _check(checks, "switch.interlink", "ok", "Lien inter-salles",
                   f"{', '.join(inter)} sur chaque switch · Eth-Trunk M-LAG dos à dos", "switches")
    vlans = VlanCatalog(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backups", "vlans.json")).list()
    if vlans:
        _check(checks, "switch.vlans", "ok", "VLAN à créer", ", ".join(str(v["vid"]) for v in vlans), "vlans")
    else:
        _check(checks, "switch.vlans", "warning", "Aucun VLAN déclaré",
               "Les switchs seront amorcés sans VLAN de stockage (section VLANs).", "vlans")
    roles = ip_service_roles(data) + (["replication"] if replication_over_ip(data) else [])
    bays = data["bays"][: data["bay_count"]]
    used = []  # (libellé, VLAN) par baie quand une baie a ses propres réseaux
    for r in roles:
        for ft in (1, 2):
            name = r if ft == 1 else f"{r} FT2"
            eff = [(b, next((s for s in bay_subnets(data, b, r) if s["ft"] == ft), None)) for b in bays]
            eff = [(b, n) for b, n in eff if n and n["range"]]
            if any(n["own"] for _, n in eff):
                used += [(f"{name} {b['code']}", n["vlan"]) for b, n in eff]
            elif eff:
                used.append((name, eff[0][1]["vlan"]))
    missing = [label for label, vlan in used if not vlan]
    if missing:
        _check(checks, "switch.port_vlans", "warning", "Réseaux sans VLAN",
               f"{', '.join(missing)} : les ports Dorado de ces réseaux resteront dans le VLAN 1.", "networks")
    elif used:
        _check(checks, "switch.port_vlans", "ok", "VLAN des ports Dorado",
               ", ".join(f"{label} {vlan}" for label, vlan in used), "networks")
    devices = serial_devices()
    if devices:
        _check(checks, "switch.console", "ok", "Adaptateur console", ", ".join(devices))
    else:
        _check(checks, "switch.console", "warning", "Aucun adaptateur USB-série détecté",
               "Le brancher avant l'étape réseau (console des switchs, 9600 bauds).")


def _check_station(checks, bays):
    """Poste intégrateur : joignabilité des IP d'usine et droits ARP."""
    factory = [b for b in bays if b.get("ip") == FACTORY_IP]
    if not factory:
        return
    local = _local_ipv4()
    on_factory_net = [f"{name} ({itf})" for name, itf in local if itf.ip in FACTORY_NET]
    if on_factory_net:
        _check(checks, "station.factory_net", "ok", "Poste dans le réseau d'usine", ", ".join(on_factory_net))
    else:
        _check(checks, "station.factory_net", "warning", "Poste sans IP en 192.168.0.0/16",
               f"Les baies d'usine ({FACTORY_IP}/16) ne seront pas joignables : ajouter une IP, "
               "par ex. 192.168.128.200/16, sur l'interface reliée aux baies avant de lancer.")
    from app.deploy import SUDOERS_LINE, helper_ready  # import tardif : deploy importe ce module
    if helper_ready():
        _check(checks, "station.arp", "ok", "Utilitaire réseau (ARP)", "Scan ARP et épinglage autorisés via sudo.")
    else:
        _check(checks, "station.arp", "error", "Utilitaire réseau (ARP) non autorisé",
               "Les baies d'usine sont reconnues par scan ARP et épinglage, qui demandent root. "
               f"Règle sudo à ajouter (sudo visudo -f /etc/sudoers.d/dorado-portal) : {SUDOERS_LINE}")


def build_plan(data, bays):
    """Étapes du déroulé guidé pour ce projet, dans l'ordre."""
    plan = []
    huawei = data.get("network") == "huawei"
    if huawei:
        pairs = switch_pairs(data)
        for i, (first, second) in enumerate(pairs):
            room = f" (salle {i + 1})" if len(pairs) > 1 else ""
            plan.append({"id": f"net.{first}", "title": f"Réseau : switch {first[2:]}{room}",
                         "detail": f"Câble console sur {first.upper()} : compte, IP de management, SSH/NETCONF, puis VLAN."})
            plan.append({"id": f"net.{second}", "title": f"Réseau : switch {second[2:]}{room}",
                         "detail": f"Câble console sur {second.upper()} : même amorçage, puis VLAN."})
            plan.append({"id": "net.mlag" if i == 0 else "net.mlag2", "title": f"Réseau : M-LAG{room}",
                         "detail": f"DFS-group, détection dual-active par le management, peer-link entre {first.upper()} et {second.upper()}."})
        if len(pairs) > 1 and data["network_params"].get("interlink"):
            plan.append({"id": "net.interlink", "title": "Réseau : lien inter-salles",
                         "detail": "Eth-Trunk M-LAG dos à dos entre les deux paires, en trunk sur les VLAN de stockage."})
    for bay in bays:
        code = bay.get("code") or bay["id"]
        plan.append({"id": f"{bay['id']}.identify", "title": f"{code} : identification et management",
                     "detail": "Scan ARP sur l'IP d'usine, épinglage de la MAC, lecture de l'ESN, IP de management définitive."})
        plan.append({"id": f"{bay['id']}.base", "title": f"{code} : configuration",
                     "detail": f"Licence, storage pool {data['common']['pool_name']}, NTP, DNS et fuseau horaire."})
        lif_parts = (["service"] if ip_service_roles(data) else []) + (["réplication"] if replication_over_ip(data) else [])
        if lif_parts:
            plan.append({"id": f"{bay['id']}.lifs", "title": f"{code} : interfaces",
                         "detail": f"Choix des ports dans la vue arrière, LIF de {' et de '.join(lif_parts)}."})
        if uses_fc(data):
            plan.append({"id": f"{bay['id']}.fc", "title": f"{code} : ports FC",
                         "detail": "WWPN des ports FC à transmettre à l'équipe SAN, confirmation du zoning, état des liens."})
    if huawei and (ip_service_roles(data) or replication_over_ip(data)):
        plan.append({"id": "net.ports", "title": "Réseau : VLAN des ports Dorado",
                     "detail": "Câblage relevé par la table MAC des switchs, chaque port mis en access dans le VLAN de son réseau."})
    plan.append({"id": "inspection", "title": "Vérification d'installation",
                 "detail": "Inspection de chaque baie, rapports HTML détaillés."})
    plan.append({"id": "hosts", "title": "Hosts et initiateurs", "detail": "Hosts, groupes, initiateurs "
                 + " et ".join(k for p, k in (("iscsi", "iSCSI (IQN)"), ("fc", "FC (WWPN)")) if p in data["common"]["protocols"])
                 + "." if {"iscsi", "fc"} & set(data["common"]["protocols"]) else "Hosts et groupes."})
    if data["replication"] == "hypermetro":
        plan.append({"id": "replication", "title": "HyperMetro",
                     "detail": f"Remote device sur lien {data['replication_params']['link'].upper()}, domaine HyperMetro, quorum, certificats (export, signature, import)."})
    elif data["replication"] == "hyperreplication":
        plan.append({"id": "replication", "title": "HyperReplication",
                     "detail": f"Remote device sur lien {data['replication_params']['link'].upper()}, liens de réplication."})
    plan.append({"id": "mapping", "title": "Mapping des LUN", "detail": "LUN (répliquées le cas échéant) présentées aux hosts."})
    plan.append({"id": "report", "title": "Rapport d'installation",
                 "detail": "Rapport (DAT) lu sur les équipements, schéma des connexions, sauvegarde du projet."})
    return plan


def run(project, license_dir, switches_count=0):
    data = project.load()
    bays = project.active_bays(data)
    pools_summary = IPPoolRegistry(project.pool_file).summary()
    checks = []

    if not data.get("name"):
        _check(checks, "site.name", "warning", "Projet sans nom", "Utilisé dans le rapport d'installation.", "site")
    common = data["common"]
    if common["ntp"]:
        _check(checks, "common.ntp", "ok", "NTP", ", ".join(common["ntp"]), "common")
    else:
        _check(checks, "common.ntp", "error", "Serveur NTP manquant", "Au moins un serveur.", "common")
    if common["dns"]:
        _check(checks, "common.dns", "ok", "DNS", ", ".join(common["dns"]), "common")
    else:
        _check(checks, "common.dns", "error", "Serveur DNS manquant", "Au moins un serveur.", "common")

    from app.base_config import RAID_LEVELS
    _check(checks, "common.pool", "ok", "Storage pool",
           f"{common['pool_name']} · {RAID_LEVELS.get(common['pool_raid'], common['pool_raid'])} · tous les disques", "common")
    _check_networks(checks, data, bays, pools_summary)
    _check_bays(checks, data, bays, license_dir)

    if data["replication"] == "hypermetro":
        if data["replication_params"].get("quorum_ip"):
            _check(checks, "hm.quorum", "ok", "Serveur quorum", data["replication_params"]["quorum_ip"], "replication")
        else:
            _check(checks, "hm.quorum", "error", "IP du serveur quorum manquante", "Requise pour HyperMetro.", "replication")

    if data.get("network") == "huawei":
        _check_switches(checks, data)
        _check_switch_ips(checks, data, IPPoolRegistry(project.pool_file))
    _check_gateways(checks, data, IPPoolRegistry(project.pool_file))
    _check_bay_mgmt_ips(checks, data, bays, IPPoolRegistry(project.pool_file))
    _check_declared(checks, data, bays, IPPoolRegistry(project.pool_file))

    _check_station(checks, bays)

    order = {"error": 0, "warning": 1, "ok": 2}
    checks.sort(key=lambda c: order[c["level"]])
    return {"ready": not any(c["level"] == "error" for c in checks), "checks": checks, "plan": build_plan(data, bays)}
