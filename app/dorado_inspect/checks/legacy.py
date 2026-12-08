"""Checks propres aux versions 6.0.x à 6.1.7 (verRegx du catalogue).

Chacun reprend le script SmartKit du même id ; les seuils et versions à risque viennent de
risk_version_config.py, config.py et des modules cbb de pyframe.jar (SmartKit 25.3.0).
Ils ne s'exécutent que si la version de la baie correspond au filtre de l'item.
"""
import re

from .. import parse
from ..model import CheckResult, Status
from . import check, from_cmd, upgrade_package, verdict

DORADO_V6_HIGH = (
    "OceanStor Dorado 6800 V6", "OceanStor Dorado 8000 V6", "OceanStor Dorado 18000 V6",
    "OceanStor Dorado 18500 V6", "OceanStor Dorado 18800 V6", "OceanStor Dorado 18800K V6",
    "OceanStor Dorado 6800", "OceanStor Dorado 8000", "OceanStor Dorado 18000",
    "OceanStor Dorado 18500", "OceanStor Dorado 18800", "OceanStor Dorado 18800K",
    "OceanStor 6810", "OceanStor 18510", "OceanStor 18500K", "OceanStor 18810",
    "OceanProtect X9000", "OceanProtect X9000K")


def sph(value):
    """common_utils.get_patch_value : « SPH12 » -> 12, absent -> 0."""
    m = re.search(r"SPH(\d+)", value or "", re.I)
    return int(m.group(1)) if m else 0


def full_version(ctx):
    """Version complète au format de `show system general` (« 6.0.1.SPH2 »)."""
    return ctx.device.full_version or ctx.device.version


def controller_ips(ctx):
    """(nom, IP) de chaque contrôleur d'après `show upgrade package`."""
    soft, _, err = upgrade_package(ctx)
    if err and not soft:
        return None, err
    return [(r.get("Name", ""), r.get("IP", "")) for r in soft if r.get("IP") not in (None, "", "--")], None


def on_each_controller(ctx, run):
    """Exécute run(cli, nom) sur chaque contrôleur (ExecuteOnAllControllers) -> {nom: CheckResult}."""
    ips, err = controller_ips(ctx)
    if err:
        return None, err
    if not ips:
        return None, CheckResult(Status.NOCHECK, "Impossible de lire les IP des contrôleurs.")
    results = {}
    for name, ip in ips:
        try:
            cli = ctx.controller_cli(ip)
        except Exception as e:  # SSH vers un contrôleur : NOT_FINISHED chez SmartKit
            results[name] = CheckResult(Status.NOCHECK, "Connexion au contrôleur %s (%s) impossible : %s" % (name, ip, e))
            continue
        results[name] = run(cli, name)
    return results, None


def merge_controllers(results):
    """ResultType : un échec l'emporte, puis un contrôleur non vérifié."""
    msgs = ["Contrôleur %s : %s" % (n, r.message) for n, r in sorted(results.items()) if r.message]
    for s in (Status.NOTPASS, Status.NOCHECK):
        if any(r.status == s for r in results.values()):
            return CheckResult(s, "\n".join(msgs))
    return CheckResult(Status.PASS)


# --- Matériel ------------------------------------------------------------------------------

@check("hardware_smart_enclosure_num")
def smart_enclosure_num(ctx):
    """6.0.0/6.0.1, haut de gamme à boîtiers « smart » : ≤ 20 boîtiers d'extension (1 moteur), ≤ 12 (2 moteurs)."""
    if ctx.device.version not in ("6.0.0", "6.0.1"):
        return CheckResult(Status.NOSUPPORT)
    if ctx.device.model not in DORADO_V6_HIGH:
        return CheckResult(Status.NOSUPPORT)
    if ctx.rest is None:
        return CheckResult(Status.NOCHECK, "Modèle interne illisible sans session REST.")
    status, body = ctx.rest.call("GET", "/deviceManager/rest/%s/scale_out/get_internal_device_info" % ctx.rest.device_id)
    internal = ((body or {}).get("data") or {}).get("internalProductModel", "")
    if "_I" not in internal and "_N" not in internal:
        return CheckResult(Status.NOSUPPORT)
    lic = ctx.cli.run("show license").text
    inner_hyper = "103" in re.findall(r"Feature ID\s*:\s*(\d*)", lic)
    res = ctx.cli.run("show enclosure")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    rows = parse.horizontal(res.text)
    engines = sum(1 for r in rows if r.get("Logic Type") == "Engine")
    expansions = sum(1 for r in rows if r.get("Logic Type") == "Expansion Enclosure")
    if inner_hyper and engines == 2:
        return CheckResult(Status.NOSUPPORT)

    def below(target):
        return ctx.device.version == "6.0.0" or not ctx.device.hotpatch or sph(ctx.device.hotpatch) < target

    version = ctx.device.hotpatch or ctx.device.version
    if engines == 2 and expansions > 12 and below(6):
        return CheckResult(Status.NOTPASS, "%d boîtiers d'extension sur 2 moteurs (12 au plus en %s)." % (expansions, version))
    if engines == 1 and expansions > 20 and below(2):
        return CheckResult(Status.NOTPASS, "%d boîtiers d'extension (20 au plus en %s)." % (expansions, version))
    return CheckResult(Status.PASS)


# --- Domaines de disques et pools ----------------------------------------------------------

def _pool_domains(ctx):
    res = ctx.cli.run(r"show storage_pool general |filterColumn include columnList=ID,Disk\sDomain\sID")
    if not res.ok:
        return None, CheckResult(Status.NOCHECK, res.reason)
    return [] if parse.no_record(res.text) else parse.horizontal(res.text), None


def _domain_disk_number(ctx, domain_id):
    res = ctx.cli.run("show disk_domain general disk_domain_id=%s" % domain_id)
    if not res.ok:
        return None, res
    rows = parse.vertical(res.text)
    return (rows[0] if rows else {}), res


@check("software_member_disk_num_dorado_v6")
def member_disk_num(ctx):
    """6.0.x (sauf 6.0.1 ≥ SPH2) : ≤ 400 disques membres par domaine."""
    if ctx.device.version == "6.0.1" and sph(ctx.device.hotpatch) >= 2:
        return CheckResult(Status.PASS)
    pools, err = _pool_domains(ctx)
    if err:
        return err
    over = []
    for dd in sorted({p.get("Disk Domain ID") for p in pools}):
        info, res = _domain_disk_number(ctx, dd)
        if info is None:
            return CheckResult(Status.NOCHECK, "Domaine %s illisible." % dd)
        n = info.get("Disk Number", "0")
        if n.isdigit() and int(n) > 400:
            over.append("%s (%s disques)" % (dd, n))
    if over:
        return CheckResult(Status.NOTPASS, "Version %s : plus de 400 disques dans le(s) domaine(s) %s."
                           % (full_version(ctx), ", ".join(over)))
    return CheckResult(Status.PASS)


DISK_DOMAIN_TOTAL_RISK = {"6.0.0": "SPH3", "6.0.RC1": ""}  # risk_version_config (versions 6.x)


@check("software_disk_domain_total_disk_num")
def disk_domain_total_disk_num(ctx):
    """6.0.0 < SPH3, 6.0.RC1 : ≤ 256 disques par domaine."""
    target = DISK_DOMAIN_TOTAL_RISK.get(ctx.device.version)
    if target is None or (target and sph(ctx.device.hotpatch) >= sph(target)):
        return CheckResult(Status.PASS)
    pools, err = _pool_domains(ctx)
    if err:
        return err
    for dd in sorted({p.get("Disk Domain ID") for p in pools}):
        info, _ = _domain_disk_number(ctx, dd)
        if info is None:
            return CheckResult(Status.NOCHECK, "Domaine %s illisible." % dd)
        n = info.get("Disk Number", "0")
        if n.isdigit() and int(n) > 256:
            fix = ("installer le hotpatch %s" % target) if target else "contacter le support"
            return CheckResult(Status.NOTPASS, "Domaine %s : %s disques (256 au plus en %s %s) : %s."
                               % (dd, n, ctx.device.version, ctx.device.hotpatch or "--", fix))
    return CheckResult(Status.PASS)


HOT_SPARE = {"Low": 1, "High": 2, "None": 0}


@check("software_domain_config_check")
def domain_config_check(ctx):
    """6.0.1 < SPH5 : domaines sur plusieurs moteurs (cbb cli_domain_config_check)."""
    if ctx.device.version != "6.0.1" or (ctx.device.hotpatch or "") not in ("SPH0", "SPH1", "SPH2", "SPH3", "SPH4", "", "--"):
        return CheckResult(Status.PASS)
    pools, err = _pool_domains(ctx)
    if err:
        return err
    multi, spare = [], {}
    for dd in sorted({p.get("Disk Domain ID") for p in pools}):
        info, res = _domain_disk_number(ctx, dd)
        if info is None:
            return CheckResult(Status.NOCHECK, res.reason)
        if len(info.get("Controller enclosure", "").split(",")) < 2:
            continue
        multi.append(dd)
        strat = info.get("Hot Spare Strategy", "")
        spare[dd] = HOT_SPARE.get(strat, int(strat) if strat.isdigit() else 0)
    if not multi:
        return CheckResult(Status.PASS)
    cls = ctx.cli.run_debug("sys showcls")
    if not cls.ok:
        return CheckResult(Status.NOCHECK, cls.reason)
    if len({r.get("group") for r in parse.horizontal(cls.text)}) < 2:
        return CheckResult(Status.PASS)
    enc = ctx.cli.run("show enclosure")
    if not enc.ok:
        return CheckResult(Status.NOCHECK, enc.reason)
    smart = {r.get("ID") for r in parse.horizontal(enc.text) if "smart" in r.get("Type", "")}
    errors = []
    for dd in multi:
        disks = ctx.cli.run("show disk in_domain disk_domain_id=%s" % dd)
        if not disks.ok:
            return CheckResult(Status.NOCHECK, disks.reason)
        members = [r.get("ID", "").split(".")[0] for r in parse.horizontal(disks.text)]
        n, limit = len(members), 25 + spare[dd]
        if smart & set(members):
            if n <= limit * 2:
                errors.append("Domaine %s : %d disques sur boîtiers smart, plus de %d requis." % (dd, n, limit * 2))
        elif limit < n <= limit * 2:
            errors.append("Domaine %s : %d disques, hors des plages autorisées (≤ %d ou > %d)." % (dd, n, limit, limit * 2))
    return verdict(errors)


STORAGE_POOL_PARAM_RISK = {"6.0.RC1": "", "6.0.0": "SPH11", "6.0.1": "SPH8", "6.1.RC1": "", "6.1.RC2": ""}


@check("software_storagepool_param")
def storagepool_param(ctx):
    """Pools du domaine 0 : cacheInstId = 0 sur chaque contrôleur (`storagepool showstoragepoolinfo`)."""
    target = STORAGE_POOL_PARAM_RISK.get(ctx.device.version)
    if target is None or (target and sph(ctx.device.hotpatch) >= sph(target)):
        return CheckResult(Status.PASS)
    fix = ("Installer le hotpatch %s %s." % (ctx.device.version, target) if target else
           "Mettre à niveau en %s." % ("6.0.1.SPH8" if ctx.device.version == "6.0.RC1" else "6.1.RC3"))
    pools, err = _pool_domains(ctx)
    if err:
        return err
    if not pools:
        return CheckResult(Status.PASS)
    ids = [p.get("ID") for p in pools if p.get("Disk Domain ID") == "0"]
    if not ids:
        return CheckResult(Status.NOTPASS, fix)

    def per_ctrl(cli, name):
        bad = []
        for pid in ids:
            res = cli.run_debug("storagepool showstoragepoolinfo %s" % pid)
            m = re.findall(r"cacheInstId\s*:\s*\((\w+)\)", res.text)
            if not m:
                return CheckResult(Status.NOCHECK, "cacheInstId illisible (pool %s)." % pid)
            if m[0] != "0":
                bad.append("pool %s : cacheInstId %s" % (pid, m[0]))
        return CheckResult(Status.NOTPASS, ", ".join(bad)) if bad else CheckResult(Status.PASS)

    results, err = on_each_controller(ctx, per_ctrl)
    if err:
        return err
    out = merge_controllers(results)
    if out.status == Status.NOTPASS:
        out.message = fix + "\n" + out.message
    return out


@check("software_disk_domain_change_dedup_mode")
def disk_domain_change_dedup_mode(ctx):
    res = ctx.cli.run("show event|filterRow column=ID predict=equal_to value=0x200F010A00CF")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text) or not parse.nonstandard(res.text):
        return CheckResult(Status.PASS)
    return CheckResult(Status.NOTPASS, "Le mode de déduplication d'un domaine de disques a été modifié "
                                       "(événement 0x200F010A00CF).")


# --- Réseau ---------------------------------------------------------------------------------

BOND_MTU_VERSIONS = ("6.0.RC1", "6.0.0", "6.0.0.SPH1", "6.0.0.SPH2", "6.0.0.SPH3", "6.0.0.SPH4", "6.0.0.SPH5",
                     "6.0.0.SPH6", "6.0.0.SPH7", "6.0.0.SPH8", "6.0.1", "6.0.1.SPH1", "6.0.1.SPH2", "6.1.RC1")


@check("software_net_check_bond_mtu")
def net_check_bond_mtu(ctx):
    if full_version(ctx) not in BOND_MTU_VERSIONS:
        return CheckResult(Status.PASS)
    res = ctx.cli.run("show bond_port")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    bad = [r.get("ID", "") for r in parse.nonstandard(res.text)
           if r.get("Running Status", "").strip() == "Link Up" and r.get("MTU", "").strip() != "1500"]
    if bad:
        return CheckResult(Status.NOTPASS, "Version %s : ports agrégés Link Up avec un MTU différent de 1500 : %s."
                           % (full_version(ctx), ", ".join(bad)))
    return CheckResult(Status.PASS)


@check("software_check_ip_conflict_with_scaleout")
def ip_conflict_with_scaleout(ctx):
    """Aucune IP en 172.16.[0-3].[1-8] (réseau scale-out interne) ; 6.0.1 ≥ SPH6 corrigé."""
    if ctx.device.version not in ("6.0.0", "6.0.1", "6.1.RC1"):
        return CheckResult(Status.PASS)
    if ctx.device.version == "6.0.1" and sph(ctx.device.hotpatch) >= 6:
        return CheckResult(Status.PASS)
    risky = re.compile(r"172.16.[0-3].[1-8]$")
    ports = ctx.cli.run("show port ip")
    if not ports.ok:
        return CheckResult(Status.NOCHECK, ports.reason)
    t = ports.text
    host = t.find("---------------  Host Port:----------------")
    mgmt = t.find("------------  Management Port:-------------")
    maint = t.find("------------  Maintenance Port:------------")
    rows = parse.horizontal(t[host:mgmt]) + parse.horizontal(t[mgmt:maint]) + parse.horizontal(t[maint:])
    lifs = ctx.cli.run("show logical_port general")
    if not lifs.ok:
        return CheckResult(Status.NOCHECK, lifs.reason)
    errors = []
    bad_ports = [r.get("Port ID") for r in rows if risky.match(r.get("IPv4 Address", ""))]
    if bad_ports:
        errors.append("Ports en conflit avec le réseau scale-out interne (172.16.0-3.1-8) : %s." % ", ".join(bad_ports))
    bad_lifs = [r.get("Logical Port Name") for r in parse.horizontal(lifs.text) if risky.match(r.get("IPv4 Address", ""))]
    if bad_lifs:
        errors.append("Ports logiques en conflit avec le réseau scale-out interne : %s." % ", ".join(bad_lifs))
    return verdict(errors)


CROSS_BOND_RISK = {"6.0.0": "--", "6.0.RC1": "--", "6.0.1": "SPH8"}


@check("software_cross_intf_bonding_ipv")
def cross_intf_bonding_ipv6(ctx):
    """Bonds répartis sur plusieurs cartes portant de l'IPv6 (cbb check_ipvsix_on_cross_intf_bonding)."""
    if ctx.device.model in DORADO_V6_HIGH or ctx.device.version not in CROSS_BOND_RISK:
        return CheckResult(Status.PASS)
    target = CROSS_BOND_RISK[ctx.device.version]
    if target != "--" and ctx.device.hotpatch not in ("", "--") and sph(ctx.device.hotpatch) >= sph(target):
        return CheckResult(Status.PASS)
    res = ctx.cli.run("show bond_port")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    bonds = {}
    for r in parse.horizontal(res.text):
        members = r.get("Port ID List", "")
        if members == "--":
            continue
        members = members.split(",")
        if len({".".join(m.split(".")[:-1]) for m in members}) == 1:
            continue  # même carte : pas de risque
        bonds[r.get("Name")] = members
    if not bonds:
        return CheckResult(Status.PASS)
    ip = ctx.cli.run("show port ip")
    if not ip.ok:
        return CheckResult(Status.NOCHECK, ip.reason)
    host = parse.horizontal(ip.text[ip.text.find("Host Port:"):ip.text.find("Management Port:")])
    v6_ports = {r.get("Port ID") for r in host if ":" in r.get("IPv6 Address", "--") and r.get("Type") == "Host Port"}
    bad = sorted(n for n, members in bonds.items() if v6_ports & set(members))
    if bad:
        return CheckResult(Status.NOTPASS, "Ports agrégés inter-cartes avec IPv6 sur des ports hôtes : %s." % ", ".join(bad))
    lifs = ctx.cli.run(r"show logical_port general |filterColumn include columnList=Logical\sPort\sName,"
                       r"Failover\sGroup\sID,Home\sPort\sID,IPv6\sAddress,Current\sPort\sID")
    if not lifs.ok:
        return CheckResult(Status.NOCHECK, lifs.reason)
    v6_lifs = [r for r in parse.horizontal(lifs.text) if ":" in r.get("IPv6 Address", "--")]
    if not v6_lifs:
        return CheckResult(Status.PASS)
    vlans = ctx.cli.run("show vlan general")
    if not vlans.ok:
        return CheckResult(Status.NOCHECK, vlans.reason)
    vlan_port = {r.get("Name"): r.get("Port ID", "") for r in parse.horizontal(vlans.text)}
    bad = [r.get("Logical Port Name") for r in v6_lifs
           if r.get("Home Port ID") in bonds or vlan_port.get(r.get("Home Port ID")) in bonds]
    if bad:
        return CheckResult(Status.NOTPASS, "Ports logiques IPv6 sur des ports agrégés inter-cartes : %s." % ", ".join(bad))
    errors = []
    by_group = {}
    for r in v6_lifs:
        by_group.setdefault(r.get("Failover Group ID"), []).append(r.get("Logical Port Name"))
    for fg, names in sorted(by_group.items()):
        if fg == "0":
            errors.append("Ports logiques IPv6 dans le failover group par défaut : %s." % ", ".join(names))
            continue
        m = ctx.cli.run("show failover_group member failover_group_id=%s" % fg)
        if not m.ok:
            return CheckResult(Status.NOCHECK, m.reason)
        t = m.text
        in_fg = {r.get("Name") for r in parse.horizontal(t[t.find("Bond Port:"):t.find("VLAN:")])}
        in_fg |= {r.get("Port ID") for r in parse.horizontal(t[t.find("VLAN:"):])}
        risky = sorted(in_fg & set(bonds))
        if risky:
            errors.append("Failover group %s (%s) : ports agrégés inter-cartes %s." % (fg, ", ".join(names), ", ".join(risky)))
    return verdict(errors)


NIC_BOND_MODELS = ("OceanStor Dorado 18800K V6", "OceanStor Dorado 18000 V6", "OceanStor Dorado 18500 V6",
                   "OceanStor Dorado 18800 V6", "OceanStor Dorado 8000 V6", "OceanStor Dorado 6800 V6")


@check("software_nic_bond_mode_sph6")
def nic_bond_mode_sph6(ctx):
    if ctx.device.model not in NIC_BOND_MODELS or ctx.device.version != "6.0.1" or sph(ctx.device.hotpatch) >= 6:
        return CheckResult(Status.PASS)
    res = ctx.cli.run("show bond_port")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    if parse.horizontal(res.text):
        return CheckResult(Status.NOTPASS, "Ports agrégés présents en 6.0.1 < SPH6 : installer le hotpatch SPH6 ou plus.")
    return CheckResult(Status.PASS)


# --- Logiciel -------------------------------------------------------------------------------

@check("software_force_write_back_switch")
def force_write_back_switch(ctx):
    res = ctx.cli.run_developer("show system force_write_back")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.vertical(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire l'état de l'écriture forcée.")
    for r in rows:
        if r.get("State") == "force_writeback":
            return CheckResult(Status.NOTPASS, "Écriture différée forcée activée (force_writeback).")
    return CheckResult(Status.PASS)


@check("software_check_dr_star_version")
def check_dr_star_version(ctx):
    res = ctx.cli.run("show dr_star general")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    ids = [r.get("ID") for r in parse.nonstandard(res.text) if r.get("ID")]
    if ids:
        return CheckResult(Status.NOTPASS, "DR Star configuré en 6.0.0 (non supporté) : %s." % ", ".join(ids))
    return CheckResult(Status.PASS)


@check("software_cli_lun_capacity_check")
def cli_lun_capacity(ctx):
    """6.0.1 < SPH5 : aucun LUN ≥ 31,875 To (32 640 Go)."""
    if "6.0.1" not in ctx.device.version or sph(ctx.device.hotpatch) >= 5:
        return CheckResult(Status.PASS)
    res = ctx.cli.run("show lun general")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    big = [r.get("ID", "--") for r in parse.nonstandard(res.text) if (parse.to_gb(r.get("Capacity")) or 0) >= 32640]
    if big:
        return CheckResult(Status.NOTPASS, "LUN de 31,875 To ou plus en 6.0.1 < SPH5 : %s." % ", ".join(big))
    return CheckResult(Status.PASS)


@check("software_daemon_process")
def daemon_process(ctx):
    """[developer/minisystem] `ps -C daemon` sur chaque contrôleur : le processus daemon doit tourner."""
    def per_ctrl(cli, name):
        res = cli.run_minisystem("ps -C daemon")
        if not res.ok and not res.text.strip():
            return CheckResult(Status.NOCHECK, res.reason or "mode minisystem inaccessible")
        if "impossible de passer" in res.text:
            return CheckResult(Status.NOCHECK, res.text.strip())
        lines = [l for l in res.text.splitlines() if "ps -C daemon" not in l]
        if "daemon" not in "\n".join(lines):
            return CheckResult(Status.NOTPASS, "processus daemon absent")
        return CheckResult(Status.PASS)

    results, err = on_each_controller(ctx, per_ctrl)
    if err:
        return err
    return merge_controllers(results)


MEMORY_LEAK_MODELS = ("OceanStor Dorado 8000 V6", "OceanStor Dorado 18000 V6", "OceanStor Dorado 6800 V6",
                      "OceanStor Dorado 18500 V6", "OceanStor Dorado 18800 V6", "OceanStor Dorado 18800K V6",
                      "6810 V5", "18510 V5", "18810 V5", "6810F V5", "18510F V5", "18810F V5",
                      "6800 V5", "18500 V5", "18800 V5")


@check("software_memory_leakage")
def memory_leakage(ctx):
    """6.1.0 < SPH3, haut de gamme avec module d'interface SAS : fuite mémoire corrigée par hotpatch."""
    if ctx.device.model not in MEMORY_LEAK_MODELS:
        return CheckResult(Status.PASS)
    mods = ctx.cli.run("show interface_module")
    if not any("SAS" in r.get("Model", "") for r in parse.horizontal(mods.text)):
        return CheckResult(Status.PASS)
    if ctx.device.version != "6.1.0":
        return CheckResult(Status.PASS)
    if sph(ctx.device.hotpatch) < 3:
        ctx.cli.run("show controller general")
        return CheckResult(Status.NOTPASS, "Risque de fuite mémoire : installer le hotpatch 6.1.0.SPH3 ou plus.")
    return CheckResult(Status.PASS)


# --- Services -------------------------------------------------------------------------------

@check("service_remote_replication")
def remote_replication_60(ctx):
    res = ctx.cli.run("show remote_replication general")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire les réplications distantes.")
    return verdict(["Réplication distante %s : état de santé anormal (%s)" % (r.get("ID"), r.get("Health Status"))
                    for r in rows if r.get("Health Status") != "Normal"])


QOS_RISK_VERSIONS = ("6.0.0", "6.0.0.SPH1", "6.0.0.SPH2", "6.0.0.SPH3", "6.0.0.SPH4", "6.0.0.SPH5")


@check("service_lower_limits_of_QoS_policies")
def qos_lower_limits(ctx):
    """6.0.0 ≤ SPH5 : aucune politique SmartQoS avec limite basse (Min Bandwidth, Min IOPS, Latency)."""
    if "Dorado" not in ctx.device.model or full_version(ctx) not in QOS_RISK_VERSIONS:
        return CheckResult(Status.PASS)
    res = ctx.cli.run("show smartqos_policy general")
    if not res.ok:
        return CheckResult(Status.NOCHECK, res.reason)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    lower = []
    for r in parse.horizontal(res.text):
        if r.get("ID") is None:
            continue
        d = ctx.cli.run("show smartqos_policy general smartqos_policy_id=%s" % r["ID"])
        if not d.ok:
            return CheckResult(Status.NOCHECK, d.reason)
        for row in parse.vertical(d.text):
            for key in ("Min Bandwidth(MBps)", "Min IOPS", "Latency(ms)"):
                if key not in row:
                    return CheckResult(Status.NOCHECK, "Politique SmartQoS %s : champ %s absent." % (r["ID"], key))
            if any(row[k] != "--" for k in ("Min Bandwidth(MBps)", "Min IOPS", "Latency(ms)")):
                lower.append(r["ID"])
                break
    if lower:
        return CheckResult(Status.NOTPASS, "Politiques SmartQoS avec limite basse en %s : %s."
                           % (full_version(ctx), ", ".join(lower)))
    return CheckResult(Status.PASS)


@check("service_check_if_create_rep_in")
def check_if_create_rep_in(ctx):
    """6.0.0 < SPH6 : licences HyperMetro (63) et HyperReplication (24) ensemble interdites."""
    if ctx.device.version != "6.0.0" or sph(ctx.device.hotpatch) >= 6:
        return CheckResult(Status.PASS)
    res = ctx.cli.run("show license")
    if not res.ok:
        return from_cmd(res)
    features = {r.get("Feature ID") for r in parse.vertical(res.text)}
    if {"63", "24"} <= features:
        return CheckResult(Status.NOTPASS, "HyperMetro et HyperReplication sous licence en %s %s : installer le "
                                           "hotpatch SPH6 avant de créer des réplications."
                           % (ctx.device.version, ctx.device.hotpatch or "--"))
    return CheckResult(Status.PASS)

