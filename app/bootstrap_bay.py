"""Bootstrap réseau d'une baie Dorado factory-default, sans câblage ni
isolation réseau manuelle même quand plusieurs baies partagent
temporairement la même IP de management par défaut (192.168.128.101 pour
le contrôleur A, .102 pour le contrôleur B - cf CLAUDE.md).

Principe (cf échange de conception du 2026-10-10, PROGRESS.md section 10) :
1. Scan ARP sur l'IP par défaut (`arp_discovery.discover_macs`) : s'il y a
   conflit (plusieurs baies factory-default sur le même segment), on
   obtient toutes les MAC qui répondent, pas une résolution ambiguë.
2. Pour chacune : on l'épingle (`arp_discovery.pin_neighbor`) pour forcer
   tout le trafic vers cette IP à destination de CETTE MAC précise, le
   temps du dialogue (login, lecture de l'ESN, changement d'IP).
3. On pioche une IP de management définitive dans le pool fourni par
   l'opérateur (`ip_pool.IPPoolRegistry`), on l'applique via
   `DoradoAPI.set_management_ip`, on note l'allocation (ESN -> IP) dans le
   journal, puis on retire l'épinglage (l'IP par défaut n'est plus
   ambiguë : il ne reste que l'autre baie, ou plus personne).

Exécution : nécessite root (sockets raw pour le scan ARP, CAP_NET_ADMIN
pour l'épinglage) :
    sudo .venv/bin/python -m app.bootstrap_bay --default-ip 192.168.128.101 \\
        --controller A --iface eno3np2 \\
        --pool-file backups/ip_allocations.json \\
        --pool-range 10.0.10.130-10.0.10.139 --mask 255.255.255.0 \\
        --gateway 10.0.10.254

`--dry-run` : fait tout sauf l'appel `set_management_ip` (scan + pin +
lecture de l'ESN uniquement) - permet de valider la détection sans risque
avant de toucher une vraie baie.

STATUT : non testé en situation réelle de conflit (nécessite 2 baies
factory-default simultanément câblées sur le même segment - la 2e baie
n'est pas encore connectée, cf PROGRESS.md section 5bis). Le scan ARP
(sans conflit, une seule baie) a été validé séparément.
"""

import argparse
import sys
import time

from app.arp_discovery import ArpError, discover_macs, pin_neighbor, unpin_neighbor
from app.dorado_api import DoradoAPI, DoradoAPIError
from app.ip_pool import IPPoolRegistry

DEFAULT_MGMT_MASK = "255.255.0.0"  # masque /16 d'usine, cf CLAUDE.md


def claim_one_bay(default_ip, controller, iface, pool, pool_role, mask, gateway, user, password, dry_run=False):
    """Épingle une MAC candidate (la première trouvée pour `default_ip`),
    lit son ESN, lui attribue une IP définitive depuis `pool` et
    l'applique. Retourne (esn, new_ip) ou (esn, None) en dry-run.

    N'épingle/traite qu'UNE baie par appel - en cas de conflit détecté
    (plusieurs MAC), appeler cette fonction plusieurs fois (une fois par
    MAC restante, cf run()).
    """
    macs = discover_macs(default_ip, iface)
    if not macs:
        raise ArpError(f"Aucune réponse ARP pour {default_ip} sur {iface} - rien à bootstraper")
    mac = sorted(macs)[0]
    print(f"[{default_ip}] MAC candidate retenue : {mac} ({len(macs)} trouvée(s) au total)")

    pin_neighbor(default_ip, mac, iface)
    try:
        with DoradoAPI(default_ip, user, password) as api:
            info = api.get_system_info()
            esn = info["ID"]
            print(f"[{default_ip}/{mac}] ESN identifié : {esn}")

            if dry_run:
                print(f"[{default_ip}/{mac}] --dry-run : pas de changement d'IP appliqué")
                return esn, None

            new_ip = pool.allocate(pool_role, owner=f"{esn}:ctrl{controller}", note=f"mac={mac}")
            print(f"[{default_ip}/{mac}] IP attribuée depuis le pool '{pool_role}' : {new_ip}")

            try:
                api.set_management_ip(controller, new_ip, mask, gateway=gateway)
            except Exception as e:
                # Changer l'IP du contrôleur courant coupe la session TCP en
                # cours (comportement normal et attendu, cf dorado_api.py
                # set_management_ip() et PROGRESS.md section 8.5) - on ne
                # peut pas distinguer ça d'un vrai échec depuis ce seul
                # appel ; la vérification se fait par la reconnexion
                # qui suit sur new_ip.
                print(f"[{default_ip}/{mac}] Session coupée après le changement d'IP (attendu) : {e}")

            return esn, new_ip
    finally:
        unpin_neighbor(default_ip, iface)


def wait_for_reachable(api_cls, ip, user, password, timeout=60, interval=3):
    """Attend que la baie réponde sur sa nouvelle IP (reconnexion après la
    coupure attendue de set_management_ip)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with api_cls(ip, user, password) as api:
                return api.get_system_info()
        except Exception:
            time.sleep(interval)
    return None


def run(args):
    pool = IPPoolRegistry(args.pool_file)
    if not pool.has_pool(args.pool_role):
        if not args.pool_range:
            print(f"Pool '{args.pool_role}' inexistant dans {args.pool_file} - --pool-range requis", file=sys.stderr)
            sys.exit(1)
        pool.define_pool(args.pool_role, args.pool_range)

    results = []
    remaining = True
    while remaining:
        try:
            esn, new_ip = claim_one_bay(
                args.default_ip,
                args.controller,
                args.iface,
                pool,
                args.pool_role,
                args.mask,
                args.gateway,
                args.user,
                args.password,
                dry_run=args.dry_run,
            )
        except ArpError as e:
            print(f"Arrêt : {e}")
            break

        results.append((esn, new_ip))

        if args.dry_run:
            break

        if new_ip:
            print(f"Vérification de la jointure sur {new_ip}...")
            info = wait_for_reachable(DoradoAPI, new_ip, args.user, args.password)
            if info is None:
                print(f"ATTENTION : {new_ip} ne répond pas après {args.timeout}s - à vérifier manuellement.")
            else:
                print(f"OK : {esn} confirmé joignable sur {new_ip}.")

        # Reste-t-il une autre baie sur la même IP par défaut ?
        macs = discover_macs(args.default_ip, args.iface)
        remaining = bool(macs) and not args.single
        if remaining:
            print(f"Autre(s) baie(s) encore sur {args.default_ip} ({len(macs)} MAC) - on continue.")

    print("\nRésumé :")
    for esn, new_ip in results:
        print(f"  {esn} -> {new_ip or '(dry-run, pas de changement)'}")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--default-ip", required=True, help="IP factory-default à traiter (ex. 192.168.128.101)")
    parser.add_argument("--controller", required=True, choices=["A", "B"])
    parser.add_argument("--iface", required=True, help="Interface réseau locale sur le même segment que --default-ip")
    parser.add_argument("--pool-file", required=True, help="Fichier JSON du journal d'allocation (créé si absent)")
    parser.add_argument("--pool-role", default="management")
    parser.add_argument("--pool-range", help="CIDR ou plage 'a-b' (requis si le pool n'existe pas encore)")
    parser.add_argument("--mask", default=DEFAULT_MGMT_MASK)
    parser.add_argument("--gateway")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--timeout", type=int, default=60, help="Délai d'attente de reconnexion après changement d'IP")
    parser.add_argument("--single", action="store_true", help="Ne traiter qu'une seule baie même si une autre répond encore")
    parser.add_argument("--dry-run", action="store_true", help="Scan + lecture ESN seulement, aucun changement appliqué")
    args = parser.parse_args()

    try:
        run(args)
    except DoradoAPIError as e:
        print(f"Erreur API Dorado : {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
