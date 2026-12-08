"""Construit une vue matérielle "data-driven" (grille de rectangles, pas de
photo du chassis - cf PROGRESS.md section 11) à partir des champs LOCATION
renvoyés par l'API REST Dorado : un rectangle par slot disque (vue avant)
ou par port physique (vue arrière), positionné par les coordonnées
déduites du LOCATION lui-même - donc valable sur n'importe quel modèle/
nombre de slots sans rien coder en dur.

Le "rôle" actuellement assigné à un port (management/iSCSI/NFS/CIFS/
réplication) n'est pas un champ natif de `eth_port`/`fc_port` : il se
déduit en recoupant avec les LIF existantes (`get_lifs()`, confirmé le
2026-10-10 sur `10.0.10.101` - cf exemples ci-dessous) :
  - LIF de management : HOMEPORTNAME="CTE0.{A|B}.MGMT", ROLE=6,
    SUPPORTPROTOCOL=0.
  - LIF de service (iSCSI/NFS/CIFS) : HOMEPORTNAME=
    "CTE0.{A|B}.IOM{n}.P{n}", ROLE=2, SUPPORTPROTOCOL en bitmask
    (NFS=1, CIFS=2, iSCSI=4, cf PROTOCOL_* dans dorado_api.py).
  - LIF de réplication : ROLE=4 (cf create_replication_port) - pas encore
    observée en conditions réelles (nécessite la 2e baie).
Un port FC n'a pas de LIF : il est "FC" dès qu'il existe (pas de notion
d'assignation de rôle au sens LIF).
"""

import html
import re

_DISK_RE = re.compile(r"^CTE(\d+)\.(\d+)$")
_MGMT_RE = re.compile(r"^CTE(\d+)\.([AB])\.MGMT$")
_IOM_PORT_RE = re.compile(r"^CTE(\d+)\.([AB])\.IOM(\d+)\.P(\d+)$")
# Ports 10 Gb intégrés à la carte mère du contrôleur (pas de carte IOM) -
# ex. CTE0.A.P4 - confirmé le 2026-10-10 sur 10.0.10.101 (PARENTTYPE=207
# vs 209 pour un port IOM). Distinct de CTE0.A.MAINTENANCE qui ne doit pas
# être proposé comme port assignable (ne matche aucun des 3 regex, donc
# déjà naturellement exclu).
_ONBOARD_PORT_RE = re.compile(r"^CTE(\d+)\.([AB])\.P(\d+)$")

ROLE_LABELS = {
    "0": "nfs",
    "1": "nfs",
    "2": "cifs",
    "3": "nfs+cifs",
    "4": "iscsi",
}


def parse_disk_location(location):
    m = _DISK_RE.match(location or "")
    if not m:
        return None
    enclosure, slot = m.groups()
    return {"enclosure": int(enclosure), "slot": int(slot)}


def parse_port_location(location):
    """Reconnaît un port de management (`CTE0.A.MGMT`), un port IOM
    (`CTE0.A.IOM0.P1`) ou un port onboard 10 Gb de la carte mère
    (`CTE0.A.P4`, pas de segment IOM). `kind` distingue les trois cas :
    les ports onboard ont `iom=None` comme le MGMT (pas de carte IOM) mais
    ne sont pas le port de management - il faut discriminer sur `kind`,
    pas sur `iom is None`."""
    m = _IOM_PORT_RE.match(location or "")
    if m:
        enclosure, controller, iom, port = m.groups()
        return {"enclosure": int(enclosure), "controller": controller, "iom": int(iom), "port": int(port), "kind": "iom"}
    m = _MGMT_RE.match(location or "")
    if m:
        enclosure, controller = m.groups()
        return {"enclosure": int(enclosure), "controller": controller, "iom": None, "port": None, "kind": "mgmt"}
    m = _ONBOARD_PORT_RE.match(location or "")
    if m:
        enclosure, controller, port = m.groups()
        return {"enclosure": int(enclosure), "controller": controller, "iom": None, "port": int(port), "kind": "onboard"}
    return None


def _service_role_label(lif):
    if lif["ROLE"] == "6":
        return "management"
    if lif["ROLE"] == "7":  # LIF système du port de maintenance
        return "maintenance"
    if lif["ROLE"] == "4":
        return "replication"
    return ROLE_LABELS.get(lif.get("SUPPORTPROTOCOL"), "service")


# LIF système (management, maintenance) : jamais supprimables depuis le portail.
PROTECTED_LIF_ROLES = ("6", "7")


def _lif_summary(lif):
    return {
        "name": lif["NAME"],
        "ip": lif.get("IPV4ADDR") or lif.get("IPV6ADDR") or None,
        "role": _service_role_label(lif),
        "deletable": lif.get("ROLE") not in PROTECTED_LIF_ROLES,
    }


def _port_element_id(loc):
    """Identifiant stable d'un port, servant de clé
    (élément cliquable des vues dessinées) - indépendant du protocole (eth/FC),
    uniquement basé sur la position physique (LOCATION)."""
    if loc["kind"] == "mgmt":
        return f"rear.{loc['controller']}.mgmt"
    if loc["kind"] == "onboard":
        return f"rear.{loc['controller']}.onboard.P{loc['port']}"
    return f"rear.{loc['controller']}.iom{loc['iom']}.P{loc['port']}"


def _index_lifs_by_port_location(lifs):
    by_location = {}
    for lif in lifs:
        by_location.setdefault(lif["HOMEPORTNAME"], []).append(lif)
    return by_location


def build_front_view(disks):
    """Une entrée par slot disque, triée par (enclosure, slot)."""
    slots = []
    for d in disks:
        loc = parse_disk_location(d.get("LOCATION"))
        if loc is None:
            continue
        slots.append(
            {
                "id": d["ID"],
                "element_id": f"front.slot{loc['slot']}",
                **loc,
                "used": bool(d.get("POOLNAME")) and d.get("POOLNAME") != "--",
                "pool_name": d.get("POOLNAME"),
                "health_ok": d.get("HEALTHSTATUS") == "1",
                "model": d.get("MODEL"),
                "capacity_bytes": int(d["manuCapacity"]) if d.get("manuCapacity") else None,
                "serial": d.get("SERIALNUMBER"),
            }
        )
    slots.sort(key=lambda s: (s["enclosure"], s["slot"]))
    return slots


def build_rear_view(eth_ports, fc_ports, lifs):
    """Une entrée par port physique (Ethernet ou FC), triée par
    (enclosure, contrôleur, IOM, port). `role`/`ip`/`lif_name` sont None
    si le port n'a aucune LIF associée (port libre)."""
    lifs_by_location = _index_lifs_by_port_location(lifs)
    ports = []

    for p in eth_ports:
        loc = parse_port_location(p.get("LOCATION"))
        if loc is None:
            continue
        port_lifs = lifs_by_location.get(p["LOCATION"], [])
        lif = port_lifs[0] if port_lifs else None
        ports.append(
            {
                "id": p["ID"],
                "protocol": "eth",
                "element_id": _port_element_id(loc),
                **loc,
                "name": p.get("NAME"),
                "location": p.get("LOCATION"),
                "mac": p.get("MACADDRESS"),
                "link_up": p.get("SPEED") not in (None, "", "-1"),
                "role": _service_role_label(lif) if lif else None,
                "ip": lif["IPV4ADDR"] if lif else None,
                "lif_name": lif["NAME"] if lif else None,
                "lifs": [_lif_summary(l) for l in port_lifs],
            }
        )

    for p in fc_ports:
        loc = parse_port_location(p.get("LOCATION"))
        if loc is None:
            continue
        ports.append(
            {
                "id": p["ID"],
                "protocol": "fc",
                "element_id": _port_element_id(loc),
                **loc,
                "name": p.get("NAME"),
                "location": p.get("LOCATION"),
                "wwn": p.get("WWN"),
                "link_up": p.get("RUNSPEED") not in (None, "", "-1"),
                "role": "fc",
                "ip": None,
                "lif_name": None,
                "lifs": [],
            }
        )

    ports.sort(key=lambda p: (p["enclosure"], p["controller"], p["iom"] or -1, p["port"] or -1))
    return ports


# ----------------------------------------------------------------------
# Vue arrière dessinée (remplace la photo + calibration) : le châssis est
# reconstruit à partir de l'inventaire réel - contrôleurs, BBU, PSU, cartes
# IOM réellement présentes (`intf_module`) et leurs ports. Seul le nombre
# d'emplacements IOM par contrôleur dépend du modèle (slots vides dessinés
# comme obturateurs).
# ----------------------------------------------------------------------

# Nombre d'emplacements IOM par contrôleur. Dorado 3000 V6 : vérifié sur la
# baie du lab (IOM0 au-dessus des ports 10GE onboard, IOM1/IOM2 empilés à
# droite). Autres modèles : non vérifiés -> déduit des cartes détectées.
IOM_SLOTS_BY_MODEL = {"3000": 3, "op_2u12lff": 1}

_CARD_RE = re.compile(r"(\d+)\s*ports?\s+([^,(]*?)\s*\(([^)]*)\)", re.I)


def _elabel_field(elabel, key):
    m = re.search(rf"^{key}=(.*)$", elabel or "", re.M)
    return html.unescape(m.group(1)).strip() if m else ""


def describe_card(module):
    """intf_module -> description courte de la carte. Ex. ELABEL
    "4 ports SmartIO I/O module(SFP+,10Gb ETH)" -> port_count=4,
    medium="SFP+", speed="10Gb", proto="ETH"."""
    elabel = module.get("ELABEL", "")
    desc = _elabel_field(elabel, "Description")
    card = {
        "name": module.get("NAME"),
        "model": _elabel_field(elabel, "Model") or module.get("MODEL"),
        "board_type": _elabel_field(elabel, "BoardType"),
        "barcode": _elabel_field(elabel, "BarCode"),
        "description": desc,
        "health_ok": module.get("HEALTHSTATUS") == "1",
        "port_count": None,
        "medium": None,
        "speed": None,
        "proto": None,
        "label": desc,
    }
    m = _CARD_RE.search(desc)
    if m:
        count, kind, attrs = m.groups()
        parts = [p.strip() for p in attrs.split(",")]
        card["port_count"] = int(count)
        card["medium"] = parts[0] if parts else None
        if len(parts) > 1:
            sp = parts[1].split()
            card["speed"] = sp[0]
            card["proto"] = sp[1] if len(sp) > 1 else None
        card["label"] = f"{count}x {card['speed'] or ''} {card['proto'] or ''} {card['medium'] or ''}".replace("  ", " ").strip()
    return card


def _port_shape(port, raw_eth):
    """rj45 si le port plafonne à 1 Gb/s (MGMT, maintenance, GE onboard),
    sinon cage SFP (10GE onboard, cartes SmartIO, FC)."""
    if port["protocol"] == "fc":
        return "sfp"
    raw = raw_eth.get(port["id"], {})
    try:
        return "rj45" if int(raw.get("maxSpeed") or 0) <= 1000 else "sfp"
    except ValueError:
        return "sfp"


def _speed_label(raw):
    try:
        mbps = int(raw.get("maxSpeed") or raw.get("MAXSPEED") or 0)
    except ValueError:
        return ""
    return f"{mbps // 1000}G" if mbps >= 1000 else (f"{mbps}M" if mbps else "")


def build_chassis(system, controllers, modules, bbus, psus, eth_ports, fc_ports, lifs, model_key=None):
    ports = build_rear_view(eth_ports, fc_ports, lifs)
    raw_eth = {p["ID"]: p for p in eth_ports}
    raw_fc = {p["ID"]: p for p in fc_ports}
    for p in ports:
        p["shape"] = _port_shape(p, raw_eth)
        p["speed_label"] = _speed_label(raw_eth.get(p["id"]) or raw_fc.get(p["id"]) or {})
        p["assignable"] = p["protocol"] == "eth"

    cards = {}
    for m in modules:
        loc = re.match(r"^CTE\d+\.([AB])\.IOM(\d+)$", m.get("LOCATION") or "")
        if loc:
            cards[(loc.group(1), int(loc.group(2)))] = describe_card(m)

    detected_max = max((slot for (_, slot) in cards), default=-1)
    slot_count = max(IOM_SLOTS_BY_MODEL.get(model_key, 0), detected_max + 1)

    bbu_by_ctrl = {}
    for b in bbus:
        loc = re.match(r"^CTE\d+\.([AB])\.BBU", b.get("LOCATION") or "")
        if loc:
            bbu_by_ctrl[loc.group(1)] = {"health_ok": b.get("HEALTHSTATUS") == "1"}

    maint_by_ctrl = {}
    for p in eth_ports:
        loc = re.match(r"^CTE\d+\.([AB])\.MAINTENANCE$", p.get("LOCATION") or "")
        if loc:
            maint_by_ctrl[loc.group(1)] = {
                "name": "MAINT",
                "link_up": p.get("SPEED") not in (None, "", "-1"),
                "shape": "rj45",
                "assignable": False,
            }

    ctrl_out = []
    for c in sorted(controllers, key=lambda c: c.get("LOCATION", "")):
        cid = (c.get("LOCATION") or "").split(".")[-1]
        cports = [p for p in ports if p["controller"] == cid]
        ctrl_out.append(
            {
                "id": cid,
                "health_ok": c.get("HEALTHSTATUS") == "1",
                "description": _elabel_field(c.get("ELABEL", ""), "Description"),
                "bbu": bbu_by_ctrl.get(cid),
                "mgmt": next((p for p in cports if p["kind"] == "mgmt"), None),
                "maintenance": maint_by_ctrl.get(cid),
                "onboard": [p for p in cports if p["kind"] == "onboard"],
                "slots": [
                    {
                        "slot": i,
                        "card": cards.get((cid, i)),
                        "ports": [p for p in cports if p["kind"] == "iom" and p["iom"] == i],
                    }
                    for i in range(slot_count)
                ],
            }
        )

    return {
        "model": system.get("productModeString"),
        "esn": system.get("ID"),
        "name": system.get("NAME"),
        "layout": model_key if model_key in IOM_SLOTS_BY_MODEL else "generic",
        "controllers": ctrl_out,
        "psus": [
            {"name": p.get("NAME"), "model": p.get("MODEL"), "health_ok": p.get("HEALTHSTATUS") == "1"}
            for p in sorted(psus, key=lambda p: p.get("LOCATION", ""))
        ],
    }
