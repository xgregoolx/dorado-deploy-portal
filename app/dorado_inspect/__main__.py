"""Ligne de commande : python -m dorado_inspect <ip> [--finish] [--report rapport.html]
                     python -m dorado_inspect --replay <dossier_cli> [--report rapport.html]
"""
import argparse
import getpass
import os
import sys

from . import inspect_array, render_report, replay


def main():
    ap = argparse.ArgumentParser(prog="dorado_inspect", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("host", nargs="?")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--ssh-port", type=int, default=22)
    ap.add_argument("--verify-tls", action="store_true")
    ap.add_argument("--finish", action="store_true",
                    help="envoie l'appel de fin (retrait du bandeau) si et seulement si PassRate == 100")
    ap.add_argument("--replay", metavar="DOSSIER", help="rejoue des sorties capturées par sonde_baie.py")
    ap.add_argument("--report", default=None, help="chemin du rapport HTML")
    args = ap.parse_args()

    if args.replay:
        insp = replay(args.replay)
    elif args.host:
        pwd = os.environ.get("ARRAY_PASSWORD") or getpass.getpass("Mot de passe de %s@%s : " % (args.user, args.host))

        def progress(i, n, meta):
            print("\r[%2d/%d] %-60s" % (i, n, meta.id), end="", file=sys.stderr, flush=True)

        insp = inspect_array(args.host, args.user, pwd, finish=args.finish, ssh_port=args.ssh_port,
                             verify_tls=args.verify_tls, progress=progress)
        print(file=sys.stderr)
    else:
        ap.error("indiquer une adresse de baie ou --replay")

    report = args.report or "inspection_%s_%s.html" % (insp.device.serial or insp.device.host,
                                                        insp.started.strftime("%Y%m%d_%H%M%S"))
    with open(report, "w", encoding="utf-8") as f:
        f.write(render_report(insp))

    c = insp.counts()
    print("Baie %s (%s, %s) : PassRate %d %%" % (insp.device.host, insp.device.model,
                                                insp.device.full_version, insp.pass_rate))
    print("  " + ", ".join("%s %d" % (s.label_fr, n) for s, n in c.items() if n))
    print("  Appel de fin : %s" % insp.finish.detail)
    print("Rapport : %s" % os.path.abspath(report))
    return 0 if insp.pass_rate == 100 else 1


if __name__ == "__main__":
    sys.exit(main())
