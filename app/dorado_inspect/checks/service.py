"""Checks de services et fonctions (catégorie service de la checklist)."""
import datetime
import re

from .. import parse
from ..cli import has_privilege as cli_has_privilege
from ..model import CheckResult, Status
from . import check, controllers, from_cmd, upgrade_package, verdict
from .software import PASS_THROUGH, _health, micro_pass_through

MIN_LICENSE_DAYS = 1825  # en dessous, SmartKit considère la licence comme temporaire


@check("service_license")
def license_(ctx):
    res = ctx.cli.run("show license")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    for line in res.text.splitlines():
        line = line.strip()
        if not line.startswith("Left Day(s)"):
            continue
        parts = line.split(":")
        if len(parts) != 2 or not parts[1].strip().isdigit():
            return CheckResult(Status.NOCHECK, "Impossible de lire la durée restante de la licence.")
        days = int(parts[1].strip())
        if days < MIN_LICENSE_DAYS:
            return CheckResult(Status.NOTPASS,
                               "Licence temporaire : %d jour(s) restant(s), %d minimum attendus."
                               % (days, MIN_LICENSE_DAYS))
    return CheckResult(Status.PASS)


@check("service_snapshot")
def snapshot(ctx):
    return _health(ctx, "show snapshot general", "Snapshot", parser=parse.nonstandard)


@check("service_remote_replication_v6_1")
def remote_replication(ctx):
    return _health(ctx, "show remote_replication unified", "Réplication distante", empty=Status.PASS)


@check("service_consistency_group")
def consistency_group(ctx):
    return _health(ctx, "show consistency_group general", "Groupe de cohérence", parser=parse.nonstandard)


def _links(ctx, cmd, kind, nosupport_without_privilege=False):
    res = ctx.cli.run(cmd)
    if nosupport_without_privilege and not cli_has_privilege(res.text):
        return CheckResult(Status.NOSUPPORT)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    errors = []
    for link in ("FC", "ISCSI"):
        chunk = parse.section(res.text, link + " Link:")
        if not chunk:
            continue
        rows = parse.horizontal(chunk)
        if not rows:
            errors.append("Impossible de lire les liens %s." % link)
        errors += ["Lien %s %s %s : état de santé anormal (%s)" % (kind, link, r.get("ID"), r.get("Health Status"))
                   for r in rows if r.get("Health Status") != "Normal"]
    return verdict(errors)


@check("service_heterogeneous_array_link")
def heterogeneous_array_link(ctx):
    return _links(ctx, "show remote_device elink", "vers baie hétérogène", nosupport_without_privilege=True)


@check("service_remote_device_link")
def remote_device_link(ctx):
    return _links(ctx, "show remote_device link", "vers baie distante")


def _remote_lun_filter(ctx, cmd, message):
    res = ctx.cli.run_developer(cmd)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    if not parse.horizontal(res.text):
        return CheckResult(Status.NOTPASS, "Impossible de lire les LUN distants.")
    return CheckResult(Status.NOTPASS, message)


@check("service_remote_lun")
def remote_lun(ctx):
    return _remote_lun_filter(ctx, r"show remote_lun status|filterRow column=Health\sStatus predict=not "
                                   r"predict2=equal_to value=Normal", "Des LUN distants sont en état anormal.")


@check("service_remote_lun_single_link")
def remote_lun_single_link(ctx):
    return _remote_lun_filter(ctx, r"show remote_lun single_link|filterRow column=Is\sSingle\sLink "
                                   r"predict=equal_to value=Yes", "Des LUN distants n'ont qu'un seul lien.")


@check("service_remote_lun_path")
def remote_lun_path(ctx):
    errors = []
    for state in ("registration_failed", "unavailable"):
        res = ctx.cli.run("show remote_lun path_status path_priority=%s" % state)
        if not res.ok:
            if not cli_has_privilege(res.text):
                continue
            return from_cmd(res)
        if parse.nonstandard(res.text):
            errors.append("Des chemins de LUN distants sont à l'état %s." % state)
    return verdict(errors)


@check("service_lun_migration")
def lun_migration(ctx):
    res = ctx.cli.run("show lun_migration general")
    if re.search(r"1073846111|1073806606|1073891101", res.text):
        return CheckResult(Status.NOSUPPORT, "Licence absente.")
    if not cli_has_privilege(res.text):
        return CheckResult(Status.NOSUPPORT)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire les migrations de LUN.")
    return verdict(["Migration du LUN %s : état %s" % (r.get("Source LUN ID"), r.get("Running Status"))
                    for r in rows if r.get("Running Status") in ("Fault", "Interrupt")])


@check("service_cachePartitionFaultPage")
def cache_blocked_page(ctx):
    if micro_pass_through(ctx):
        return PASS_THROUGH
    ids, err = controllers(ctx)
    if err:
        return err
    errors = []
    for cid in ids:
        res = ctx.cli.run_developer("show cache blocked_page controller=%s" % cid, try_admin=False)
        if not res.ok:
            return CheckResult(Status.NOCHECK, "Impossible de lire les pages bloquées du cache du contrôleur %s." % cid)
        rows = parse.vertical(res.text)
        if not rows:
            return CheckResult(Status.NOCHECK, "Impossible de lire les pages bloquées du cache du contrôleur %s." % cid)
        for r in rows:
            n = r.get("Blocked Counter", "")
            if not n.isdigit():
                return CheckResult(Status.NOCHECK, "Compteur de pages bloquées illisible (contrôleur %s)." % cid)
            if int(n) != 0:
                errors.append("Contrôleur %s : %s page(s) de cache bloquée(s)." % (cid, n))
    return verdict(errors)


POOL_FREE_MIN = 0.01  # standard = "0.01" dans les trois scripts service_pool_capacity_for_*


def _pool_capacity(ctx, feature):
    """Pools LUN dont l'espace libre est ≤ 1 % alors que la fonction est configurée.

    SmartKit (common.compareFreeCapacity) affine ensuite en comparant l'espace libre à la capacité
    des LUN concernés ; ici, un pool sous le seuil suffit à échouer (comportement plus strict).
    """
    res = ctx.cli.run("show storage_pool general")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason or "Impossible de lire les pools.")
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    errors = []
    for r in parse.horizontal(res.text):
        if "Usage Type" in r and r["Usage Type"].lower() != "lun":
            continue
        free, total = parse.to_gb(r.get("Free Capacity")), parse.to_gb(r.get("Total Capacity"))
        if free is None or not total:
            return CheckResult(Status.NOCHECK, "Capacité du pool %s illisible." % r.get("ID"))
        if free / total <= POOL_FREE_MIN:
            errors.append("Pool %s : espace libre %s sur %s (≤ 1 %%) avec %s configuré."
                          % (r.get("ID"), r.get("Free Capacity"), r.get("Total Capacity"), feature))
    return verdict(errors)


@check("service_pool_capacity_for_smartMigration_DoradoV3")
def pool_capacity_migration(ctx):
    res = ctx.cli.run("show lun_migration general")
    if re.search(r"1073846111|1073806606|1073891101", res.text):
        return CheckResult(Status.NOSUPPORT, "Licence absente.")
    if res.status == Status.NOCHECK and cli_has_privilege(res.text):
        return CheckResult(Status.NOCHECK, "Impossible de lire les migrations de LUN.")
    if not cli_has_privilege(res.text):
        return CheckResult(Status.NOSUPPORT)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    return _pool_capacity(ctx, "une migration de LUN")


@check("service_pool_capacity_for_hypermetro_DoradoV3")
def pool_capacity_hypermetro(ctx):
    res = ctx.cli.run("show hyper_metro_pair general")
    if not cli_has_privilege(res.text):
        return CheckResult(Status.NOSUPPORT)
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason or "Impossible de lire les paires HyperMetro.")
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    return _pool_capacity(ctx, "HyperMetro")


@check("service_pool_capacity_for_Sync_HyperReplication_DoradoV3")
def pool_capacity_sync_replication(ctx):
    res = ctx.cli.run("show remote_replication general")
    if res.status == Status.NOCHECK and cli_has_privilege(res.text):
        return CheckResult(Status.NOCHECK, "Impossible de lire les réplications distantes.")
    if not cli_has_privilege(res.text):
        return CheckResult(Status.NOSUPPORT)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    if not any(r.get("Replication Mode") == "Synchronous" for r in parse.horizontal(res.text)):
        return CheckResult(Status.PASS)
    return _pool_capacity(ctx, "une réplication synchrone")


VALUE_ADDED_EVENTS = {"15361": "Succeeded In Creating HyperMetro", "263": "Succeeded In Creating Remote Replication",
                      "253": "Succeeded In Creating A LUN Migration Task", "558": "Successful Upgrade"}


@check("service_value_added_create_time")
def value_added_create_time(ctx):
    soft, _, err = upgrade_package(ctx)
    if err:
        return CheckResult(Status.NOCHECK, err.message)
    cur, hist = soft[0].get("Current Version", "").strip(), soft[0].get("History Version", "").strip()
    if not (cur == "6.0.0" and hist == "6.0.RC1"):
        return CheckResult(Status.PASS)

    def earliest(obj):
        res = ctx.cli.run("show event object_type=%s" % obj)
        if not res.ok:
            return None
        times = [r.get("Occurred On", "") for r in parse.horizontal(res.text)
                 if VALUE_ADDED_EVENTS[obj] in r.get("Name", "")]
        if any(t in ("", "--") for t in times):
            return None
        return min(times) if times else ""

    upgrade = earliest("558")
    if upgrade is None:
        return CheckResult(Status.NOCHECK, "Date de mise à niveau illisible.")
    errors, unknown = [], False
    for obj in ("15361", "263", "253"):
        t = earliest(obj)
        if t is None:
            unknown = True
        elif t and upgrade >= t:
            errors.append("%s avant la mise à niveau depuis 6.0.RC1." % VALUE_ADDED_EVENTS[obj])
    if errors:
        return verdict(errors)
    return CheckResult(Status.NOCHECK, "Dates de création illisibles.") if unknown else CheckResult(Status.PASS)


CERT_WARN_DAYS, CERT_FAIL_DAYS = 365, 180


def _cert_types(text):
    return re.findall(r"type=([^?\s]\S+)", text)


def _cert_times(res):
    """(Expire Time minimal, CA Expire Time minimal) de `show certificate … detail=yes`, ou None."""
    if "enter a correct parameter" in res.text.lower() or "^" in res.text:
        return None
    rows = parse.vertical(res.text)
    if not rows:
        raise ValueError("Impossible de lire l'expiration du certificat.")

    def earliest(values):
        values = set(values)
        if "--" in values and len(values) > 1:
            values.discard("--")
        return min(values)

    return earliest(r.get("Expire Time", "") for r in rows), earliest(r.get("CA Expire Time", "") for r in rows)


def _days_left(today, value):
    try:
        return (datetime.datetime.strptime(value, "%Y-%m-%d") - today).days
    except (TypeError, ValueError):
        return None


@check("service_cli_cert_expire_check")
def cert_expire(ctx):
    """Certificats (système puis chaque vStore) : < 180 j = échec, < 365 j = avertissement."""
    sysgen = ctx.cli.run("show system general")
    rows = parse.vertical(sysgen.text) if sysgen.ok else []
    m = re.match(r"\d{4,}-\d{1,2}-\d{1,2}", rows[0].get("Time", "")) if rows else None
    if not m:
        return CheckResult(Status.NOCHECK, "Impossible de lire la date de la baie.")
    today = datetime.datetime.strptime(m.group(), "%Y-%m-%d")
    certs = []  # (vStore, type, expiration, expiration CA)
    try:
        for t in _cert_types(ctx.cli.run("show certificate general type=").text):
            times = _cert_times(ctx.cli.run("show certificate general type=%s detail=yes" % t))
            if times:
                certs.append(("", t) + times)
        # vStores : Dorado V6 en 6.1 et plus.
        if ctx.device.version >= "6.1" or ctx.device.version.startswith("V7"):
            vs = ctx.cli.run("show vstore")
            if not vs.ok:
                return CheckResult(Status.NOTPASS, "Impossible de lire les vStores.")
            for v in parse.horizontal(vs.text):
                vid = v.get("ID")
                enter, (types_res,) = ctx.cli.run_vstore(vid, ["show certificate general type="])
                if "successfully" not in enter:
                    return CheckResult(Status.NOTPASS, "Impossible de lire les certificats du vStore %s." % vid)
                types = _cert_types(types_res.text)
                if types:
                    _, details = ctx.cli.run_vstore(vid, ["show certificate general type=%s detail=yes" % t for t in types])
                    for t, d in zip(types, details):
                        times = _cert_times(d)
                        if times:
                            certs.append((vid, t) + times)
    except ValueError as e:
        return CheckResult(Status.NOCHECK, str(e))
    errors, warnings = [], []
    for vid, t, exp, ca_exp in certs:
        where = " (vStore %s)" % vid if vid else ""
        for label, value in (("certificat", exp), ("certificat de l'autorité", ca_exp)):
            days = _days_left(today, value)
            if days is None or days >= CERT_WARN_DAYS:
                continue
            msg = "%s%s : %s expire le %s (%d jours)." % (t, where, label, value, days)
            (warnings if days > CERT_FAIL_DAYS else errors).append(msg)
    return verdict(errors, warnings)


@check("service_fc_fastwrite_check")
def fc_fastwrite(ctx):
    res = ctx.cli.run("show remote_device link")
    if not cli_has_privilege(res.text):
        return CheckResult(Status.NOSUPPORT)
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    text = res.text
    fc_at, iscsi_at, ip_at = text.find("FC Link"), text.find("ISCSI Link"), text.find("IP Link")
    if fc_at == -1:
        return CheckResult(Status.NOCHECK, "Impossible de lire les liens vers les baies distantes.")
    fc_end = iscsi_at if iscsi_at != -1 else (ip_at if ip_at != -1 else len(text))
    fc_rows = parse.nonstandard(text[fc_at:fc_end])
    iscsi_rows = parse.nonstandard(text[iscsi_at:ip_at if ip_at != -1 else len(text)]) if iscsi_at != -1 else []
    fc_ids = [r.get("ID", "") for r in fc_rows if r.get("In Remote Device", "").upper() == "YES"]
    iscsi_ids = [r.get("ID", "") for r in iscsi_rows if r.get("In Remote Device", "").upper() == "YES"]
    warnings = []
    if fc_ids:
        no_fw = set()
        for lid in fc_ids:
            r = ctx.cli.run("show remote_device link link_type=FC link_id=%s" % lid)
            if not r.ok:
                return CheckResult(Status.NOCHECK, r.reason)
            no_fw |= {d.get("Local Port ID", "") for d in parse.vertical(r.text)
                      if d.get("Fast Write Enable", "").upper() == "NO"}
        ports = ctx.cli.run("show port general physical_type=FC")
        if not ports.ok:
            return CheckResult(Status.NOCHECK, ports.reason)
        capable = set()
        for p in parse.nonstandard(ports.text):
            if not p.get("ID"):
                continue
            d = ctx.cli.run("show port general port_id=%s" % p["ID"])
            if not d.ok:
                return CheckResult(Status.NOCHECK, d.reason)
            capable |= {x.get("ID", "") for x in parse.vertical(d.text) if x.get("Fast Write Supported", "").upper() == "YES"}
        risk = sorted(no_fw & capable)
        if risk:
            warnings.append("Ports FC %s : FastWrite désactivé sur des liens de réplication. Activez-le pour les "
                            "longues distances." % ", ".join(risk))
    if iscsi_ids:
        off = []
        for lid in iscsi_ids:
            r = ctx.cli.run("show remote_device link link_type=iSCSI link_id=%s" % lid)
            if not r.ok:
                return CheckResult(Status.NOCHECK, r.reason)
            if any(d.get("Fast Write Enabled", "").upper() == "NO" for d in parse.vertical(r.text)):
                off.append(lid)
        if off:
            warnings.append("Liens iSCSI %s : FastWrite désactivé. Activez-le pour les longues distances." % ", ".join(off))
    return verdict([], warnings)


@check("software_remote_lun_single_link")
def remote_lun_redundant_paths(ctx):
    """LUN distants (baies hétérogènes) : chemins actifs sur les deux contrôleurs d'un moteur."""
    res = ctx.cli.run("show remote_lun status")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    normal = [r for r in parse.nonstandard(res.text) if r.get("Health Status") == "Normal"]
    by_device = {}
    for r in normal:
        if r.get("Device ID"):
            by_device.setdefault(r["Device ID"], []).append(r.get("LUN WWN"))
    # Parcours alterné des baies, 400 LUN au plus (comme le script).
    order = [luns[i] for i in range(max([len(v) for v in by_device.values()] or [0]))
             for luns in by_device.values() if i < len(luns)][:400]
    single = []
    for wwn in order:
        p = ctx.cli.run("show remote_lun path remote_lun_wwn=%s" % wwn)
        if not p.ok:
            return CheckResult(Status.NOCHECK, p.reason)
        ctrls, ports = {}, {}
        for path in parse.nonstandard(p.text):
            if path.get("Path Priority") != "Active":
                continue
            m = re.search(r"^(\d)(\w)", path.get("Local Controller", ""))
            if m:
                ctrls.setdefault(m.group(1), set()).add(m.group(2))
                continue
            m = re.search(r"^CTE(\d).\w+.(\w)\w+", path.get("Local Port ID", ""))
            if m:
                ports.setdefault(m.group(1), set()).add(m.group(2))
        ok = any(({"A", "C"} & c) and ({"B", "D"} & c) for c in ctrls.values()) or any(len(c) == 2 for c in ports.values())
        if not ok:
            single.append(wwn)
    return verdict(["LUN distant %s : pas de chemin redondant sur un autre contrôleur." % w for w in single])


def _redundant_ports(port_ids):
    """checkRedundantPort : ports des deux plans (A/C/R et B/D/L, ou cartes H et L)."""
    second, third = set(), set()
    for pid in port_ids:
        seg = pid.split(".")
        if len(seg) > 2 and seg[1].upper() == "IOM":
            third.add(seg[2][0].upper())
        elif len(seg) > 1 and seg[1]:
            second.add(seg[1][0].upper())
    return bool((second & {"A", "C", "R"} or third & {"H"}) and (second & {"B", "D", "L"} or third & {"L"}))


@check("software_NasRedundantLinkCheck_V6_1")
def nas_redundant_link(ctx):
    """[developer] Ports logiques NFS en service : failover group avec des membres sur les deux plans.

    En 6.1+, seul le NFS v3 compte comme service NAS actif (check_nas_business_for_v6).
    """
    if any(m in ctx.device.model for m in ("OceanStor Dorado 2000", "OceanStor Dorado 2020")):
        return CheckResult(Status.NOSUPPORT)
    ctrls, err = controllers(ctx)
    if err:
        return CheckResult(Status.NOCHECK, "Impossible de lire les contrôleurs.")
    unreadable, active = [], False
    for cid in ctrls:
        res = ctx.cli.run_developer("show nfs server_info controller=%s" % cid)
        if not cli_has_privilege(res.text):
            active = False
            break
        if not res.ok:
            unreadable.append(cid)
            continue
        if parse.no_record(res.text):
            continue
        rows = parse.vertical(res.text)
        if not rows:
            unreadable.append(cid)
            continue
        n3 = rows[0].get("NFS3 Connection Count", "0")
        if (int(n3) if n3.isdigit() else 0) > 0:
            active = True
            break
    if not active:
        if unreadable:
            return CheckResult(Status.NOCHECK, "Connexions NFS illisibles sur : %s." % ", ".join(unreadable))
        return CheckResult(Status.PASS, "Aucune connexion NFS v3 active.")

    res = ctx.cli.run_developer(r"show logical_port general |filterColumn include "
                                r"columnList=Logical\sPort\sName,Failover\sGroup\sID,Support\sProtocol")
    if not cli_has_privilege(res.text) or not res.ok:
        return CheckResult(Status.NOCHECK, "Impossible de lire les ports logiques.")
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    lifs = parse.horizontal(res.text)
    if not lifs:
        return CheckResult(Status.NOCHECK, "Impossible de lire les ports logiques.")
    bonds = None
    verdicts, not_redundant = {}, {}
    for lif in lifs:
        group, proto = lif.get("Failover Group ID", ""), lif.get("Support Protocol", "")
        if group in ("--", "12290") or "NFS" not in proto:
            continue
        if group not in verdicts:
            members, ok = [], False
            for kind in ("eth_port", "bond_port", "vlan"):
                r = ctx.cli.run_developer("show failover_group member failover_group_id=%s type=%s" % (group, kind))
                if not cli_has_privilege(r.text) or not r.ok:
                    return CheckResult(Status.NOCHECK, "Impossible de lire le failover group %s." % group)
                for row in ([] if parse.no_record(r.text) else parse.horizontal(r.text)):
                    if row.get("Running Status") != "Link Up":
                        continue
                    if kind == "eth_port":
                        members.append(row.get("ID", ""))
                    elif kind == "bond_port":
                        members += row.get("Port ID List", "").split(",")
                    elif row.get("Port Type") == "Bond":
                        if bonds is None:
                            b = ctx.cli.run_developer("show bond_port")
                            if not cli_has_privilege(b.text) or not b.ok:
                                return CheckResult(Status.NOCHECK, "Impossible de lire les ports agrégés.")
                            bonds = {x.get("Name"): x.get("Port ID List", "").split(",")
                                     for x in ([] if parse.no_record(b.text) else parse.horizontal(b.text))
                                     if x.get("Running Status") == "Link Up"}
                        members += bonds.get(row.get("Port ID"), [])
                    else:
                        members.append(row.get("Port ID", ""))
                if _redundant_ports(members):
                    ok = True
                    break
            verdicts[group] = ok
        if not verdicts[group]:
            not_redundant[lif.get("Logical Port Name")] = group
    return verdict(["Port logique %s : failover group %s sans membre redondant sur l'autre plan." % kv
                    for kv in sorted(not_redundant.items())])
