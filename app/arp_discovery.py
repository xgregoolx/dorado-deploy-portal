"""Découverte et épinglage ARP - nécessaire pour adresser de façon
déterministe plusieurs baies partageant temporairement la même IP de
management par défaut (192.168.128.101/.102 en sortie d'usine, cf
CLAUDE.md), sans câblage/isolation réseau manuelle entre baies.

Principe :
1. `discover_macs(ip, iface)` envoie une requête ARP broadcast "who-has
   {ip}" et collecte TOUTES les réponses reçues. En cas de doublon d'IP
   (deux baies factory-default sur le même segment), plusieurs adresses
   MAC répondent - c'est précisément ce qu'on veut détecter. La table ARP
   du noyau, elle, ne garderait qu'une seule entrée par IP (la dernière
   réponse reçue) : `ip neigh`/`ping` ne permettent donc pas de voir le
   conflit.
2. `pin_neighbor(ip, mac, iface)` force tout le trafic sortant vers `ip` à
   destination d'une MAC précise (entrée ARP statique), indépendamment de
   ce que la résolution ARP normale renverrait. Ça élimine l'ambiguïté
   pendant tout le dialogue avec CETTE baie précise (login, vérification
   d'ESN, changement d'IP de management), au lieu de compter sur le hasard
   de la MAC qui répond à la prochaine requête.
3. `unpin_neighbor(ip, iface)` retire l'épinglage une fois la baie migrée
   vers sa nouvelle IP (ou si plus utile).

Nécessite des privilèges root (sockets raw AF_PACKET pour `discover_macs`,
CAP_NET_ADMIN pour modifier la table de voisinage) : ce module est prévu
pour être exécuté par un script d'installation lancé avec `sudo`, pas par
le process Flask principal (qui lui n'a besoin que de parler REST/SSH aux
baies, sans privilège réseau particulier).

NON TESTÉ en situation réelle de conflit (nécessiterait 2 baies
factory-default simultanément câblées sur le même segment, cf PROGRESS.md
section 5bis - la 2e baie n'est pas encore connectée). Le scan ARP lui-même
(sans conflit) a été validé sur le réseau de test.
"""

import subprocess

from scapy.all import ARP, Ether, srp


class ArpError(Exception):
    pass


def discover_macs(ip, iface, timeout=3, retry=2):
    """Retourne l'ensemble des adresses MAC (minuscules) qui répondent
    "is-at" pour `ip` sur `iface`. Un ensemble de taille > 1 signifie un
    conflit d'IP (plusieurs machines répondent pour la même adresse).
    """
    pkt = Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=ip)
    try:
        answered, _ = srp(pkt, iface=iface, timeout=timeout, retry=retry, verbose=False)
    except PermissionError as e:
        raise ArpError(
            f"Scan ARP sur {iface} refusé (privilèges insuffisants) - "
            f"ce script doit être lancé en root : {e}"
        ) from e
    return {resp.hwsrc.lower() for _, resp in answered}


def pin_neighbor(ip, mac, iface):
    """Épingle `ip` -> `mac` sur `iface` (entrée ARP statique, remplace
    toute entrée existante). Tout le trafic IP sortant vers `ip` depuis
    cette machine partira désormais vers `mac`, qu'il y ait conflit ou non.
    """
    result = subprocess.run(
        ["ip", "neigh", "replace", ip, "lladdr", mac, "dev", iface, "nud", "permanent"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ArpError(f"pin_neighbor({ip}, {mac}, {iface}) a échoué : {result.stderr.strip()}")


def unpin_neighbor(ip, iface):
    """Retire l'épinglage (laisse le noyau ré-résoudre `ip` normalement).
    Silencieux si l'entrée n'existe pas (rien à retirer)."""
    subprocess.run(
        ["ip", "neigh", "del", ip, "dev", iface],
        capture_output=True,
        text=True,
    )
