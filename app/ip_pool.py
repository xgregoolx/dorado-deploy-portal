"""Pools d'IP et journal d'allocation, pour permettre au portail de piocher
une adresse (management, iSCSI, NFS, CIFS, FC, réplication...) dans une
plage fournie par l'opérateur, sans jamais réattribuer un doublon, et en
documentant systématiquement qui a reçu quoi et quand.

Persisté en JSON (un seul fichier = le journal d'installation complet, pool
par pool). Pas de verrouillage concurrent : prévu pour un seul process
d'installation à la fois (cf CLAUDE.md - usage opérateur, pas multi-tenant).
"""

import ipaddress
import json
import os
from datetime import datetime, timezone


class IPPoolError(Exception):
    pass


def _parse_range(cidr_or_range):
    """Accepte soit un CIDR ("10.0.20.0/24", adresses hôtes seulement, pas
    le réseau/broadcast), soit une plage explicite ("10.0.20.10-10.0.20.50",
    bornes incluses)."""
    if "-" in cidr_or_range:
        start_s, end_s = (p.strip() for p in cidr_or_range.split("-", 1))
        start, end = ipaddress.ip_address(start_s), ipaddress.ip_address(end_s)
        if end < start:
            raise IPPoolError(f"Plage invalide (fin < début) : {cidr_or_range}")
        current = start
        while current <= end:
            yield current
            current += 1
    else:
        net = ipaddress.ip_network(cidr_or_range, strict=False)
        for addr in net.hosts():
            yield addr


class IPPoolRegistry:
    """Un registre = un fichier JSON regroupant tous les pools (par rôle)
    et toutes les allocations faites depuis. `role` est libre
    ("management", "iscsi_a", "replication", ...) - un pool par usage.
    """

    def __init__(self, path):
        self.path = path
        self._data = self._load()

    def _load(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        return {"pools": {}, "allocations": []}

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)

    def has_pool(self, role):
        return role in self._data["pools"]

    def delete_pool(self, role, force=False):
        """Supprime la définition du pool `role` (ex. corriger un typo de
        plage/masque). Refuse par défaut si des IP de ce rôle sont déjà
        allouées (donc potentiellement déjà poussées sur la baie) - passer
        force=True pour supprimer malgré tout ; les allocations existantes
        ne sont pas touchées (le journal d'installation reste intact), seule
        la définition de plage disparaît."""
        if role not in self._data["pools"]:
            raise IPPoolError(f"Pool '{role}' inexistant")
        existing = self.allocations(role)
        if existing and not force:
            raise IPPoolError(
                f"Pool '{role}' a {len(existing)} IP déjà allouée(s) - "
                "forcer la suppression si c'est voulu"
            )
        del self._data["pools"][role]
        self._save()

    def define_pool(self, role, cidr_or_range):
        addresses = [str(a) for a in _parse_range(cidr_or_range)]
        if not addresses:
            raise IPPoolError(f"Plage vide pour le pool '{role}' : {cidr_or_range}")
        netmask = None
        if "-" not in cidr_or_range:
            netmask = str(ipaddress.ip_network(cidr_or_range, strict=False).netmask)
        previous = self._data["pools"].get(role) or {}
        self._data["pools"][role] = {"range": cidr_or_range, "netmask": netmask, "addresses": addresses}
        for key in ("gateway", "fixed"):
            if previous.get(key):
                self._data["pools"][role][key] = previous[key]
        self._save()

    def set_fixed(self, role, fixed):
        """Réseau en adresses imposées : la plage n'est que le sous-réseau, le
        portail n'y prend jamais d'IP de lui-même (allocate() refuse)."""
        pool = self._data["pools"].get(role)
        if pool is None or bool(pool.get("fixed")) == bool(fixed):
            return
        if fixed:
            pool["fixed"] = True
        else:
            pool.pop("fixed", None)
        self._save()

    def is_fixed(self, role):
        return bool((self._data["pools"].get(role) or {}).get("fixed"))

    def set_gateway(self, role, gateway):
        """Passerelle du réseau `role` : jamais attribuée (elle est souvent
        dans la plage quand celle-ci est déclarée en CIDR)."""
        pool = self._data["pools"].get(role)
        if pool is None or (pool.get("gateway") or None) == (gateway or None):
            return
        if gateway:
            pool["gateway"] = gateway
        else:
            pool.pop("gateway", None)
        self._save()

    def _free_candidates(self, pool):
        gateway = pool.get("gateway")
        return [ip for ip in pool["addresses"] if ip != gateway]

    def allocated_ips(self):
        """Toutes les IP actuellement allouées, tous rôles confondus (une
        IP d'un pool ne doit jamais être réattribuée tant qu'elle n'a pas
        été explicitement libérée via release())."""
        return {a["ip"] for a in self._data["allocations"]}

    def allocate(self, role, owner, note=""):
        """Retourne la première IP libre du pool `role`. `owner` identifie
        ce qui reçoit l'IP (ex. l'ESN de la baie + nom du contrôleur) -
        obligatoire pour que le journal reste exploitable.
        """
        pool = self._data["pools"].get(role)
        if pool is None:
            raise IPPoolError(f"Pool '{role}' non défini - appeler define_pool() d'abord")
        if pool.get("fixed"):
            raise IPPoolError(f"Réseau {role} en adresses imposées : l'IP de {owner} doit être saisie dans le projet")
        used = self.allocated_ips()
        for ip in self._free_candidates(pool):
            if ip not in used:
                self._data["allocations"].append(
                    {
                        "ip": ip,
                        "role": role,
                        "owner": owner,
                        "note": note,
                        "allocated_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                self._save()
                return ip
        raise IPPoolError(f"Pool '{role}' épuisé ({len(pool['addresses'])} adresses, toutes allouées)")

    def reserve(self, ip, role, owner, note=""):
        """Inscrit une IP précise au journal (restauration d'une sauvegarde :
        l'IP est imposée, pas piochée). Sans effet si elle y est déjà."""
        if ip in self.allocated_ips():
            return False
        self._data["allocations"].append({"ip": ip, "role": role, "owner": owner, "note": note,
                                          "allocated_at": datetime.now(timezone.utc).isoformat()})
        self._save()
        return True

    def claim(self, role, ip, owner, note=""):
        """Attribue une IP choisie par l'opérateur : elle doit être dans la
        plage du pool `role`, différente de la passerelle et libre."""
        try:
            ip = str(ipaddress.IPv4Address(str(ip).strip()))
        except ValueError:
            raise IPPoolError(f"IP invalide : {ip}")
        pool = self._data["pools"].get(role)
        if pool is None:
            raise IPPoolError(f"Pool '{role}' inexistant")
        if ip == pool.get("gateway"):
            raise IPPoolError(f"{ip} est la passerelle du réseau {role}")
        if ip not in self.addresses(role):
            raise IPPoolError(f"{ip} hors de la plage {role} ({pool['range']})")
        holder = self.owner_of(ip)
        if holder:
            raise IPPoolError(f"{ip} déjà attribuée à {holder}")
        self.reserve(ip, role, owner, note)
        return ip

    def release_owner_prefix(self, prefix, keep_roles=("management",)):
        """Libère les IP dont le propriétaire commence par `prefix` (nettoyage
        d'une baie), sauf les rôles `keep_roles`. Retourne le nombre libéré."""
        before = len(self._data["allocations"])
        self._data["allocations"] = [a for a in self._data["allocations"]
                                     if not (a["owner"].startswith(prefix) and a["role"] not in keep_roles)]
        if len(self._data["allocations"]) != before:
            self._save()
        return before - len(self._data["allocations"])

    def release(self, ip):
        before = len(self._data["allocations"])
        self._data["allocations"] = [a for a in self._data["allocations"] if a["ip"] != ip]
        if len(self._data["allocations"]) != before:
            self._save()

    def addresses(self, role):
        """Adresses attribuables du pool `role`, passerelle exclue (liste vide
        si le pool n'existe pas)."""
        pool = self._data["pools"].get(role)
        return self._free_candidates(pool) if pool else []

    def owner_of(self, ip):
        """Propriétaire de l'allocation de `ip`, None si l'IP est libre."""
        return next((a["owner"] for a in self._data["allocations"] if a["ip"] == ip), None)

    def allocations(self, role=None):
        if role is None:
            return list(self._data["allocations"])
        return [a for a in self._data["allocations"] if a["role"] == role]

    def summary(self):
        """Vue d'ensemble par pool : taille, nombre alloué/libre - pour
        affichage (ex. page web), pas pour piloter l'allocation elle-même."""
        used = self.allocated_ips()
        return {
            role: {
                "range": pool["range"],
                "netmask": pool.get("netmask"),
                "total": len(self._free_candidates(pool)),
                "allocated": sum(1 for a in self._free_candidates(pool) if a in used),
                "fixed": bool(pool.get("fixed")),
            }
            for role, pool in self._data["pools"].items()
        }
