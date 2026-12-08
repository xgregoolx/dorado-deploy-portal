"""Checks logiciels (catégorie software de la checklist)."""
import json
import os
import re

from .. import parse
from ..cli import has_privilege as cli_has_privilege
from ..model import CheckResult, Evidence, Status
from . import check, controllers, from_cmd, upgrade_package, verdict


@check("software_version_system")
def version_system(ctx):
    res = ctx.cli.run("show version all")
    if not res.ok:
        return from_cmd(res)
    rows = [r for r in parse.vertical(parse.section(res.text, "Controller:")) if r.get("Controller")]
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire la version logicielle des contrôleurs.")
    errors, versions = [], set()
    for r in rows:
        v = r.get("Software Version", "")
        if v and v != "--":
            versions.add(v)
        else:
            errors.append("Contrôleur %s : version logicielle illisible." % r.get("Controller"))
    if len(versions) > 1:
        errors.append("Versions logicielles différentes entre contrôleurs : %s" % ", ".join(sorted(versions)))
    return verdict(errors)


def micro_pass_through(ctx):
    """baseUtil.is_micro_dev + is_flush_through_mode : stockage « Micro » en mode pass-through."""
    if "micro" not in ctx.device.model.lower():
        return False
    return "System mode: pass-through mode" in ctx.cli.run("show system work_mode").text


PASS_THROUGH = CheckResult(Status.NOSUPPORT, "System mode: pass-through mode.")


@check("software_version_hotpatch")
def version_hotpatch(ctx):
    res = ctx.cli.run("show upgrade package")
    versions, on = [], False
    for line in res.text.splitlines():
        line = line.strip()
        if line.startswith("-bash") or line.startswith("upgrade"):
            return CheckResult(Status.NOTPASS, "Le système n'est pas en mode admin.")
        if "error:" in line.lower():
            return CheckResult(Status.NOTPASS, "Erreur à la lecture des versions.")
        if "hotpatch version" in line.lower():
            on = True
        if on and len(line.split()) >= 6 and "Controller" in line:
            versions.append((line.split()[1], line.split()[3]))
    if len({v for _, v in versions}) > 1:
        return CheckResult(Status.NOTPASS, "Versions de hotpatch différentes entre contrôleurs :\n" +
                           "\n".join("Contrôleur %s : %s" % cv for cv in versions))
    return CheckResult(Status.PASS)


def _health(ctx, cmd, kind, parser=parse.horizontal, running_ok=None, empty=Status.NOCHECK):
    """Forme commune : chaque ligne doit avoir Health Status = Normal (et Running Status admis)."""
    res = ctx.cli.run(cmd)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parser(res.text)
    if not rows:
        return CheckResult(empty, "Impossible de lire : %s." % kind)
    errors = []
    for r in rows:
        if r.get("Health Status") != "Normal":
            errors.append("%s %s : état de santé anormal (%s)" % (kind, r.get("ID"), r.get("Health Status")))
        if running_ok and r.get("Running Status") not in running_ok:
            errors.append("%s %s : état de fonctionnement anormal (%s)" % (kind, r.get("ID"), r.get("Running Status")))
    return verdict(errors)


@check("software_pool_Dorado_V3")
def pool(ctx):
    if micro_pass_through(ctx):
        return PASS_THROUGH
    return _health(ctx, "show storage_pool general", "Pool", running_ok=("Online",))


@check("software_lun")
def lun(ctx):
    res = ctx.cli.run("show lun general")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    errors = ["LUN %s : état anormal (santé %s, fonctionnement %s)" % (r.get("ID"), r.get("Health Status"), r.get("Running Status"))
              for r in parse.nonstandard(res.text)
              if r.get("Health Status") != "Normal"
              or r.get("Running Status") not in ("Running Success", "Running Normal", "Online")]
    return verdict(errors)


MULTIPATH_ALARMS = ("0xF00150019", "0xF0015001A", "0xF0015001B", "0xF0015001D",
                    "0xF00150021", "0xF00150034", "0xF00150033", "0xF00150025")


@check("software_host_multipathing")
def host_multipathing(ctx):
    errors = []
    for alarm in MULTIPATH_ALARMS:
        res = ctx.cli.run("show alarm|filterRow column=ID predict=equal_to value=%s" % alarm)
        if not res.ok:
            return from_cmd(res)
        if parse.no_record(res.text):
            continue
        if not parse.horizontal(res.text):
            return CheckResult(Status.NOCHECK, "Impossible de lire les alarmes.")
        errors.append("Alarme multipath hôte active : %s" % alarm)
    return verdict(errors)


@check("software_hotspare_capacity")
def hotspare_capacity(ctx):
    if micro_pass_through(ctx):
        return PASS_THROUGH
    res = ctx.cli.run("show disk_domain general")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire les domaines de disques.")
    errors = []
    for r in rows:
        did, used = r.get("ID"), r.get("Used Hot Spare Capacity", "")
        m = re.search(r"\d+\.?\d*", used)
        if not m:
            errors.append("Domaine %s : capacité de secours utilisée illisible." % did)
            continue
        if float(m.group()) == 0:
            continue
        d = ctx.cli.run(r"show disk in_domain disk_domain_id=%s |filterRow column=Health\sStatus predict=not "
                        r"predict2=equal_to value=Normal logicOp=or column=Running\sStatus predict=not "
                        r"predict2=equal_to value=Online" % did)
        bad = [] if d.ok and parse.no_record(d.text) else parse.horizontal(d.text) if d.ok else None
        if bad is None or bad or not d.ok:
            errors.append("Domaine %s : capacité de secours utilisée (%s) et disques anormaux%s."
                          % (did, used, (" : " + ", ".join(x.get("ID", "") for x in bad)) if bad else ""))
    return verdict(errors)


DORADO_V3_MODELS = ("Dorado3000 V3", "Dorado5000 V3", "Dorado6000 V3", "Dorado18000 V3")


@check("software_engine_disk_num")
def engine_disk_num(ctx):
    # Le script ne s'applique qu'aux Dorado V3 : NOSUPPORT sur V6.
    if not any(m in ctx.device.model for m in DORADO_V3_MODELS):
        return CheckResult(Status.NOSUPPORT, "Concerne uniquement les Dorado V3.")
    dd = ctx.cli.run("show disk_domain general")
    if not dd.ok:
        return from_cmd(dd)
    if not parse.no_record(dd.text) and parse.horizontal(dd.text):
        return CheckResult(Status.PASS)
    res = ctx.cli.run("show disk general")
    if not res.ok:
        return from_cmd(res)
    per_engine = {}
    for r in parse.horizontal(res.text):
        did = r.get("ID", "")
        if r.get("Health Status") == "Normal":
            for p in ("DAE", "CTE"):
                if did.startswith(p) and did[len(p):]:
                    per_engine[did[len(p)]] = per_engine.get(did[len(p)], 0) + 1
    if not per_engine:
        return CheckResult(Status.NOTPASS, "Aucun disque normal.")
    return verdict(["Moteur %s : %d disque(s) normal(aux), 8 minimum." % (e, n) for e, n in sorted(per_engine.items()) if n < 8])


@check("software_dsm_partition_status_Dorado_V6")
def dsm_partition_status(ctx):
    if micro_pass_through(ctx):
        return PASS_THROUGH
    res = ctx.cli.run("show dsm partition_status")
    if not res.ok:
        return from_cmd(res)
    for r in parse.vertical(res.text):
        if "Partition Status" in r:
            if r["Partition Status"] == "Normal .":
                return CheckResult(Status.PASS)
            return CheckResult(Status.NOTPASS, "Partition DSM anormale (%s)." % r["Partition Status"])
    return CheckResult(Status.NOTPASS, "Impossible de lire l'état des partitions DSM.")


@check("software_filesystem")
def filesystem(ctx):
    res = ctx.cli.run("show file_system general")
    if not res.ok and not cli_has_privilege(res.text):
        return CheckResult(Status.NOSUPPORT, "Pas de fonction NAS.")
    return _health(ctx, "show file_system general", "Système de fichiers", parser=parse.nonstandard)


@check("software_version_patch_recommend_bureau")
def version_patch_recommend(ctx):
    # Le script ne compare que les versions V300R00x / V500R00x (V3, V5, Dorado V3) : sans objet en 6.x.
    if ctx.device.version.startswith(("V300R00", "V500R00")):
        return CheckResult(Status.NOCHECK, "Versions V3/V5 non prises en charge par dorado_inspect.")
    return CheckResult(Status.PASS)


HOTPATCH_TABLE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "hotpatch_recommended.json")


def _sph(value):
    m = re.search(r"SPH(\d+)", value or "", re.I)
    return int(m.group(1)) if m else 0


@check("software_HotPatchVersion_bureau")
def hotpatch_recommended(ctx):
    """Hotpatch installé ≥ hotpatch recommandé (productHotPatch.xml de SmartKit, extrait dans data/).

    En mise en service, un hotpatch absent ou trop ancien est un échec (et non un avertissement).
    """
    if "Dorado NAS" in ctx.device.model:
        return CheckResult(Status.PASS)
    soft, hot, err = upgrade_package(ctx)
    if err:
        return CheckResult(Status.NOCHECK, err.message)
    version = soft[0].get("Current Version", "")
    current = hot[0].get("Current Version", "") if hot else ""
    with open(HOTPATCH_TABLE, encoding="utf-8") as f:
        table = json.load(f)["models"]
    needed = table.get(ctx.device.model, {}).get(version)
    if not needed:
        return CheckResult(Status.PASS, "Aucun hotpatch recommandé connu pour %s %s." % (ctx.device.model, version))
    if current in ("", "--") or _sph(current) < _sph(needed):
        return CheckResult(Status.NOTPASS, "%s %s : hotpatch %s installé, %s recommandé. Installer le hotpatch "
                           "avant la mise en service." % (ctx.device.model, version, current or "aucun", needed))
    return CheckResult(Status.PASS, "Hotpatch %s (recommandé : %s)." % (current, needed))


CACHE_WATER_FAIL, CACHE_WATER_WARN = 80, 60
PERF_POLICY_CHANGED, PERF_SWITCH_DISABLED = 83890436, 83890437


@check("software_cache_water")
def cache_water(ctx):
    """[REST] Niveau d'occupation du cache par contrôleur (objet 207, indicateur 333)."""
    if micro_pass_through(ctx):
        return PASS_THROUGH
    if ctx.rest is None:
        return CheckResult(Status.NOCHECK, "Pas de session REST (rejeu).")
    from ..rest import RestError
    try:
        ids = [c.get("ID") for c in ctx.rest.get("controller") or [] if c.get("ID")]
    except RestError as e:
        return CheckResult(Status.NOCHECK, "Connexion REST impossible : %s" % e)
    levels, evidence = {}, []
    for cid in ids:
        path = ("/deviceManager/rest/%s/performace_statistic/cur_statistic_data?CMO_STATISTIC_UUID=207:%s"
                "&CMO_STATISTIC_DATA_ID_LIST=333" % (ctx.rest.device_id, cid))
        for attempt in range(2):
            status, body = ctx.rest.call("GET", path)
            code = (body.get("error") or {}).get("code", 0)
            if code == PERF_POLICY_CHANGED and attempt == 0:
                ctx.sleep(60)
                continue
            break
        evidence.append(Evidence("[REST] GET " + path.split("/", 4)[-1], json.dumps(body, ensure_ascii=False)))
        ctx.extra_evidence(evidence[-1])
        if code == PERF_SWITCH_DISABLED:
            return CheckResult(Status.NOCHECK, "Les statistiques de performance sont désactivées.")
        data = body.get("data") or []
        if status != 200 or code != 0 or not data:
            return CheckResult(Status.NOCHECK, "Niveau de cache du contrôleur %s illisible." % cid)
        levels[cid] = str(data[0].get("CMO_STATISTIC_DATA_LIST", ""))
    over60 = []
    for cid, val in levels.items():
        if not val.isdigit():
            return CheckResult(Status.NOCHECK, "Niveau de cache du contrôleur %s illisible." % cid)
        if int(val) > CACHE_WATER_WARN:
            over60.append("%s : %s %%" % (cid, val))
    if any(int(v) > CACHE_WATER_FAIL for v in levels.values()):
        return CheckResult(Status.NOTPASS, "Cache trop occupé : " + ", ".join(over60))
    if over60:
        return CheckResult(Status.WARNING, "Cache très occupé : " + ", ".join(over60))
    return CheckResult(Status.PASS, ", ".join("%s : %s %%" % kv for kv in sorted(levels.items())))


@check("software_eam_check_cable")
def eam_check_cable(ctx):
    """[debug] `eam showcablecheck -devm` (ou `eam cablecheck -devm`) : aucun câble Err/No Link."""
    res = ctx.cli.run_debug("eam showcablecheck -devm")
    if "Can't Find The Diagnose Cmd." in res.text:
        res = ctx.cli.run_debug("eam cablecheck -devm")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason or "Commande de diagnostic indisponible.")
    bad = re.findall(r"(?:Err Link|No Link|Frame Deep|--)\s+([A-Z0-9.]+)\s+", res.text)
    if bad:
        return CheckResult(Status.NOTPASS, "Câblage non conforme : %s." % ", ".join(bad))
    return CheckResult(Status.PASS)


@check("software_controller_link_redundant")
def controller_link_redundant(ctx):
    """[debug] `eam lhacheckallnode -devm` : CheckResult = ok pour chaque contrôleur."""
    ctrls, err = controllers(ctx)
    if err:
        return CheckResult(Status.NOCHECK, err.message)
    res = ctx.cli.run_debug("eam lhacheckallnode -devm")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason or "Commande de diagnostic indisponible.")
    rows = parse.nonstandard(res.text)
    if not rows:
        return CheckResult(Status.NOTPASS, "Redondance des liens non vérifiable pour : %s." % ", ".join(ctrls))
    errors, seen = [], set()
    for r in rows:
        seen.add(r.get("Node"))
        if r.get("CheckResult") == "nok":
            errors.append("Contrôleur %s : liens non redondants (code %s)." % (r.get("Node", "--"), r.get("ErrCode", "--")))
    errors += ["Contrôleur %s : redondance des liens non vérifiée." % c for c in ctrls if c not in seen]
    return verdict(errors)


@check("software_container_status")
def container_status(ctx):
    """Pods Kubernetes en Running/Completed.

    SmartKit lit ces données dans le running_data exporté ; dorado_inspect ne l'exporte pas. Sans
    service de conteneurs (commande absente ou aucun pod), le résultat SmartKit est « réussi ».
    """
    res = ctx.cli.run("show container_pod general")
    if not cli_has_privilege(res.text) or parse.no_record(res.text):
        return CheckResult(Status.PASS, "Aucun service de conteneurs.")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    rows = parse.nonstandard(res.text)
    bad = [r for r in rows if (r.get("Status") or r.get("Running Status") or "") not in ("Running", "Completed")]
    if bad:
        return CheckResult(Status.NOTPASS, "Pods en état anormal : %s." % ", ".join(r.get("Name", r.get("ID", "?")) for r in bad))
    return CheckResult(Status.PASS)


DATA_PROTECT_FEATURES = ("HyperDetect", "Data Backup", "DataBackup", "CloudBackup", "Cloud Backup")


def _data_protect_licensed(ctx):
    """common.is_support_data_protect_check : fonctions HyperDetect / sauvegarde sous licence."""
    if "OceanProtect A8000" in ctx.device.model:
        return True
    text = ctx.cli.run("show license").text
    return any(f.lower() in text.lower() for f in DATA_PROTECT_FEATURES)


def _cloudbackup(ctx, what):
    if not _data_protect_licensed(ctx):
        return CheckResult(Status.NOSUPPORT, "Fonction de protection des données absente.")
    return CheckResult(Status.NOCHECK, "%s : contrôle des conteneurs de protection des données non pris en charge "
                                       "par dorado_inspect." % what)


@check("service_pod_container_alarm_info_cloudbackup")
def pod_alarms(ctx):
    return _cloudbackup(ctx, "Alarmes des conteneurs")


@check("service_pod_container_status_cloudbackup")
def pod_status(ctx):
    return _cloudbackup(ctx, "État des pods")


@check("service_pod_container_config_status_cloudbackup")
def pod_config(ctx):
    return _cloudbackup(ctx, "Configuration des pods")


@check("service_pod_container_resource_status_cloudbackup")
def pod_resources(ctx):
    return _cloudbackup(ctx, "Ressources des pods")
