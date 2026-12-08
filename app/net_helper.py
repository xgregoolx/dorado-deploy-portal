#!/usr/bin/env python3
"""Utilitaire privilégié du déroulé de déploiement : scan ARP et épinglage
de voisin (cf app/arp_discovery.py). C'est la SEULE partie du portail qui a
besoin de root ; le portail l'appelle via `sudo -n`, autorisé par une règle
sudoers limitée à ce script :

    <utilisateur> ALL=(root) NOPASSWD: <dépôt>/.venv/bin/python <dépôt>/app/net_helper.py *

(chemins à adapter ; `sudo visudo -f /etc/sudoers.d/dorado-portal`).

Commandes (sortie JSON sur stdout, code 0 si succès) :
    check                     -> {"ok": true}
    discover <ip> <iface>     -> {"macs": ["aa:bb:..", ...]}
    pin <ip> <mac> <iface>    -> {"ok": true}
    unpin <ip> <iface>        -> {"ok": true}

Les arguments sont validés strictement : la règle sudoers autorise `*`.
"""

import ipaddress
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
IFACE_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,15}$")


def _ip(value):
    return str(ipaddress.IPv4Address(value))


def _iface(value):
    if not IFACE_RE.match(value) or not os.path.exists(f"/sys/class/net/{value}"):
        raise ValueError(f"interface invalide : {value}")
    return value


def _mac(value):
    value = value.lower()
    if not MAC_RE.match(value):
        raise ValueError(f"MAC invalide : {value}")
    return value


def main(argv):
    if not argv:
        raise ValueError("commande manquante")
    cmd, args = argv[0], argv[1:]
    if cmd == "check" and not args:
        return {"ok": os.geteuid() == 0}
    from app import arp_discovery
    if cmd == "discover" and len(args) == 2:
        return {"macs": sorted(arp_discovery.discover_macs(_ip(args[0]), _iface(args[1])))}
    if cmd == "pin" and len(args) == 3:
        arp_discovery.pin_neighbor(_ip(args[0]), _mac(args[1]), _iface(args[2]))
        return {"ok": True}
    if cmd == "unpin" and len(args) == 2:
        arp_discovery.unpin_neighbor(_ip(args[0]), _iface(args[1]))
        return {"ok": True}
    raise ValueError(f"commande inconnue ou arguments incorrects : {' '.join(argv)}")


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:])))
    except Exception as e:  # message lisible côté portail
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
        sys.exit(1)
