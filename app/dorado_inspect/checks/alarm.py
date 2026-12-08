"""Checks d'alarmes actives."""
from .. import parse
from ..model import CheckResult, Status
from . import check, from_cmd


def _alarms(ctx, level, label):
    res = ctx.cli.run("show alarm level=%s number=10" % level)
    # Les scripts acceptent une sortie en erreur si elle contient malgré tout un tableau.
    if not res.ok and "----" not in res.text:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire les alarmes.")
    detail = "\n".join("- %s (%s, %s)" % (r.get("Name"), r.get("ID"), r.get("Occurred On")) for r in rows)
    return CheckResult(Status.NOTPASS, "Alarme(s) %s active(s) :\n%s" % (label, detail))


@check("alarm_critical")
def critical(ctx):
    return _alarms(ctx, "critical", "critique")


@check("alarm_major")
def major(ctx):
    return _alarms(ctx, "major", "majeure")


@check("alarm_warning")
def warning(ctx):
    return _alarms(ctx, "warning", "d'avertissement")


@check("alarm_isUserDelUrgAlarm_bureau")
def user_cleared_urgent_alarm(ctx):
    # Mise en service (is_opening_delivery_inspect) : un échec devient un avertissement.
    res = ctx.cli.run("show event status=cleared |filterRow column=Level predict=match value=Major "
                      "logicOp=or column=Level predict=match value=Critical")
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    if "----" in res.text:
        if parse.horizontal(res.text):
            return CheckResult(Status.WARNING, "Des alarmes majeures ou critiques ont été effacées manuellement.")
        return CheckResult(Status.PASS)
    # execute() transforme tout retour non True en avertissement, NOCHECK de commande compris.
    if not res.ok:
        return CheckResult(Status.WARNING, res.reason)
    return CheckResult(Status.WARNING, "Des alarmes majeures ou critiques ont été effacées manuellement.")
