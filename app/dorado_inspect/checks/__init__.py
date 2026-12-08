"""Registre des checks. Chaque check reproduit la logique du script SmartKit du même id.

Un check reçoit le contexte d'inspection et renvoie un CheckResult. Les preuves (commandes et
sorties) sont collectées automatiquement par le moteur. Un id du catalogue sans check enregistré
est compté NOCHECK : l'appel de fin ne peut pas partir tant que le périmètre n'est pas couvert.
"""
from .. import parse as _parse
from ..model import CheckResult, Status

REGISTRY = {}


def check(item_id):
    def deco(fn):
        if item_id in REGISTRY:
            raise ValueError("check déjà enregistré : %s" % item_id)
        REGISTRY[item_id] = fn
        return fn
    return deco


def from_cmd(res):
    """Propage l'échec d'une commande (équivalent de `if checkRet[0] != True: return checkRet`)."""
    return CheckResult(res.status, res.reason or "la commande n'a pas pu être exploitée")


def verdict(errors, warnings=()):
    if errors:
        return CheckResult(Status.NOTPASS, "\n".join(list(errors) + list(warnings)))
    if warnings:
        return CheckResult(Status.WARNING, "\n".join(warnings))
    return CheckResult(Status.PASS)




def controllers(ctx):
    """cliUtil.getControllerIdListWithRet -> (liste des contrôleurs, None) ou (None, CheckResult)."""
    res = ctx.cli.run("show controller general|filterColumn include columnList=Controller")
    if not res.ok:
        return None, from_cmd(res)
    ids = [l.split(":", 1)[1].strip() for l in res.text.splitlines()
           if ":" in l and l.split(":", 1)[0].strip() == "Controller"]
    if not ids:
        return None, CheckResult(Status.NOCHECK, "Impossible de lire la liste des contrôleurs.")
    return ids, None


def upgrade_package(ctx):
    """common.parse_upgradePackage -> (versions logicielles, hotpatchs, CheckResult d'erreur ou None)."""
    res = ctx.cli.run("show upgrade package")
    if not res.ok:
        return [], [], from_cmd(res)
    soft = _parse.horizontal(res.text[res.text.find("Software Version"):res.text.find("HotPatch Version")])
    hot = _parse.horizontal(res.text[res.text.find("HotPatch Version"):])
    if not soft or not hot:
        return soft, hot, CheckResult(Status.NOCHECK, "Impossible de lire `show upgrade package`.")
    if any(s.get("Current Version") == "--" for s in soft) or len({s.get("Current Version") for s in soft}) > 1:
        return soft, hot, CheckResult(Status.NOCHECK, "Versions des contrôleurs illisibles ou différentes.")
    return soft, hot, None


from . import alarm, hardware, hypermetro, legacy, service, software  # noqa: E402,F401  (enregistrement)
