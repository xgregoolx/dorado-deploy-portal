"""Inspection de mise en service OceanStor Dorado V6 / OceanStor 6.x, sans SmartKit.

Usage depuis le portail :

    from dorado_inspect import inspect_array, render_report
    insp = inspect_array("10.0.10.101", "admin", password, finish=True)
    html = render_report(insp)
    insp.pass_rate, insp.finish.success, insp.blocking
"""
from .cli import ReplayCli, SshCli
from .engine import Inspection, InspectionCancelled, run_inspection
from .report import render as render_report
from .rest import Rest, RestError


def inspect_array(host, user, password, finish=False, ssh_port=22, verify_tls=False, progress=None,
                  peers=(), cancelled=None):
    """Inspection complète d'une baie. finish=True n'envoie l'appel de fin qu'à PassRate 100.

    peers : [(hôte, utilisateur, mot de passe), …] des baies distantes HyperMetro, lues en
    lecture seule comme les « baies ajoutées » de SmartKit pour les contrôles de cohérence.
    """
    rest = Rest(host, verify_tls=verify_tls)
    rest.login(user, password)
    cli, peer_clis = None, []
    try:
        cli = SshCli(host, user, password, port=ssh_port)
        for p_host, p_user, p_password in peers:
            peer_clis.append(SshCli(p_host, p_user, p_password, port=ssh_port))
        return run_inspection(cli, host, rest=rest, finish=finish, mode="live", progress=progress,
                              peers=peer_clis, cancelled=cancelled,
                              connect=lambda ip: SshCli(ip, user, password, port=ssh_port))
    finally:
        for c in peer_clis + ([cli] if cli else []):
            try:
                c.close()
            except Exception:  # noqa: BLE001 - fermeture best effort
                pass
        rest.logout()


def replay(cli_dir, host="rejeu"):
    """Rejoue une inspection sur des sorties capturées (sans baie, sans appel de fin)."""
    return run_inspection(ReplayCli(cli_dir), host, rest=None, finish=False, mode="replay")


__all__ = ["inspect_array", "replay", "render_report", "Inspection", "InspectionCancelled", "Rest", "RestError"]
