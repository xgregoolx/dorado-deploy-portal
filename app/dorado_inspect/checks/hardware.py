"""Checks matériels (catégorie hardware de la checklist)."""
import os

from .. import parse
from ..cli import has_privilege as cli_has_privilege
from ..model import CheckResult, Status
from . import check, from_cmd, verdict

NORMAL, ONLINE, RUNNING, LINK_UP = "Normal", "Online", "Running", "Link Up"
CPU_FAIL, CPU_WARN = 80, 60  # common.THRESHOLD_CONTRL_CPU_USAGE / LEVEL2_...


def _health_running(rows, kind, running_ok, id_key="ID"):
    errors = []
    for r in rows:
        rid, health, running = r.get(id_key), r.get("Health Status"), r.get("Running Status")
        if health != NORMAL:
            errors.append("%s %s : état de santé anormal (%s)" % (kind, rid, health))
        if running not in running_ok:
            errors.append("%s %s : état de fonctionnement anormal (%s)" % (kind, rid, running))
    return errors


@check("hardware_controller")
def controller(ctx):
    res = ctx.cli.run(r"show controller general|filterColumn include "
                      r"columnList=Controller,Health\sStatus,Running\sStatus,Location,Electronic\sLabel")
    if not res.ok:
        return from_cmd(res)
    rows = [r for r in parse.vertical(res.text) if r.get("Controller")]
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire les informations des contrôleurs.")
    errors = _health_running(rows, "Contrôleur", (ONLINE,), id_key="Controller")

    # Tous les contrôleurs de chaque moteur doivent être présents (A+B ou A+B+C+D),
    # sauf en mono-contrôleur ou sur DPU (check_is_all_ctrl_online).
    single = "single" in ctx.cli.run("show system config_model").text.lower()
    dpu = any("DPU" in (r.get("Location") or "") for r in rows)
    if not single and not dpu:
        engines = {}
        for r in rows:
            cid = r["Controller"].strip()
            engines.setdefault(cid[:-1], []).append(cid[-1])
        for eng, slots in sorted(engines.items()):
            if slots not in (["A", "B"], ["A", "B", "C", "D"]):
                errors.append("Moteur %s : contrôleur(s) peut-être hors ligne (présents : %s)."
                              % (eng, ", ".join(eng + s for s in slots)))
    return verdict(errors)


@check("hardware_enclosure")
def enclosure(ctx):
    res = ctx.cli.run("show enclosure")
    if not res.ok:
        return from_cmd(res)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire les informations des boîtiers.")
    errors = _health_running(rows, "Boîtier", (ONLINE,))
    if not errors:
        ctx.cli.run("show enclosure|filterColumn include columnList=ID,SN")
    return verdict(errors)


@check("hardware_power_supply")
def power_supply(ctx):
    res = ctx.cli.run("show power_supply")
    if not res.ok:
        return from_cmd(res)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire les informations des alimentations.")
    return verdict(_health_running(rows, "Alimentation", (ONLINE,)))


@check("hardware_bbu")
def bbu(ctx):
    res = ctx.cli.run("show bbu general")
    if not res.ok:
        return from_cmd(res)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire les informations des BBU.")
    errors, warnings = [], []
    for r in rows:
        rid, health, running = r.get("ID"), r.get("Health Status"), r.get("Running Status")
        if health == "Low Battery":
            warnings.append("BBU %s : batterie faible." % rid)
        elif health != NORMAL:
            errors.append("BBU %s : état de santé anormal (%s)" % (rid, health))
        if running not in (ONLINE, "Charging", "Discharging"):
            errors.append("BBU %s : état de fonctionnement anormal (%s)" % (rid, running))
    return verdict(errors, warnings)


@check("hardware_disk")
def disk(ctx):
    res = ctx.cli.run("show disk general")
    if not res.ok:
        return from_cmd(res)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.PASS, "Aucun disque listé.")
    errors = ["Disque %s : état anormal (santé %s, fonctionnement %s)"
              % (r.get("ID"), r.get("Health Status"), r.get("Running Status"))
              for r in rows if not (r.get("Health Status") == NORMAL and r.get("Running Status") == ONLINE)]
    return verdict(errors)


@check("hardware_optical_module")
def optical_module(ctx):
    res = ctx.cli.run(r"show port fibre_module|filterColumn include columnList=PortID,Health\sStatus,Model")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire les modules optiques.")
    errors = ["Module optique du port %s : état de santé anormal (%s)" % (r.get("PortID"), r.get("Health Status"))
              for r in rows if r.get("Health Status") != NORMAL]
    return verdict(errors)


@check("hardware_interface_module")
def interface_module(ctx):
    res = ctx.cli.run("show interface_module")
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire les modules d'interface.")
    return verdict(_health_running(rows, "Module d'interface", (RUNNING,)))


@check("hardware_cpu_usage")
def cpu_usage(ctx):
    res = ctx.cli.run("show controller general")
    if not res.ok:
        return from_cmd(res)
    rows = [r for r in parse.vertical(res.text) if r.get("Controller")]
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire l'utilisation CPU.")
    errors, warnings = [], []
    for r in rows:
        usage = r.get("CPU Usage(%)", "")
        if not (usage.isdigit() and int(usage) <= CPU_FAIL):
            errors.append("Contrôleur %s : CPU à %s%% (seuil %d%%)" % (r["Controller"], usage, CPU_FAIL))
        elif int(usage) > CPU_WARN:
            warnings.append("Contrôleur %s : CPU à %s%% (au-dessus de %d%%)" % (r["Controller"], usage, CPU_WARN))
    return verdict(errors, warnings)


def _ports(ctx, cmd, kind, rates):
    res = ctx.cli.run(cmd)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    errors = []
    for r in parse.horizontal(res.text):
        pid, health, running, rate = r.get("ID"), r.get("Health Status"), r.get("Running Status"), r.get("Working Rate(Mbps)")
        if health != NORMAL:
            errors.append("Port %s %s : état de santé anormal (%s)" % (kind, pid, health))
        if running == LINK_UP and rate not in rates:
            errors.append("Port %s %s : vitesse anormale (%s Mbit/s)" % (kind, pid, rate))
    return verdict(errors)


@check("hardware_port_fc")
def port_fc(ctx):
    # SmartKit relit une fois après 30 s si un port Link Up n'a pas encore de vitesse ;
    # ici « -- » est simplement signalé comme vitesse anormale.
    return _ports(ctx, "show port general physical_type=FC", "FC",
                  ("2000", "4000", "8000", "16000", "32000", "64000"))


@check("hardware_port_iscsi")
def port_iscsi(ctx):
    return _ports(ctx, "show port general physical_type=ETH logic_type=Host_Port", "ETH",
                  ("10", "100", "1000", "10000", "25000", "40000", "100000"))


@check("hardware_port_management")
def port_management(ctx):
    res = ctx.cli.run("show port general physical_type=ETH logic_type=Management_Port")
    if not res.ok:
        return from_cmd(res)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOTPASS, "Impossible de lire les ports de management.")
    errors = []
    for r in rows:
        if r.get("Health Status") != NORMAL:
            errors.append("Port de management %s : état de santé anormal (%s)" % (r.get("ID"), r.get("Health Status")))
        if r.get("Running Status") == LINK_UP and r.get("Working Rate(Mbps)") not in ("100", "1000"):
            errors.append("Port de management %s : vitesse anormale (%s Mbit/s)" % (r.get("ID"), r.get("Working Rate(Mbps)")))
    # SmartKit renvoie NOCHECK au lieu d'un échec si une mise à niveau du firmware de management
    # est en cours (is_upgrading) ; ce cas n'est pas reproduit.
    return verdict(errors)


@check("hardware_fan")
def fan(ctx):
    res = ctx.cli.run("show fan")
    if not res.ok:
        return from_cmd(res)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire les ventilateurs.")
    psu = ctx.cli.run("show power_supply")
    if not psu.ok:
        return from_cmd(psu)
    # Sur certains modèles le ventilateur est intégré à l'alimentation : même ID.
    psu_ids = {r.get("ID", "").lower() for r in parse.horizontal(psu.text)}
    errors = []
    for r in rows:
        fid, health, running = r.get("ID", ""), r.get("Health Status"), r.get("Running Status")
        if health != NORMAL:
            kind = "Alimentation" if fid.lower() in psu_ids else "Ventilateur"
            errors.append("%s %s : état de santé anormal (%s)" % (kind, fid, health))
        if running != RUNNING:
            errors.append("Ventilateur %s : état de fonctionnement anormal (%s)" % (fid, running))
    return verdict(errors)


@check("hardware_port_sas")
def port_sas(ctx):
    res = ctx.cli.run("show port general physical_type=SAS")
    if not res.ok:
        enc = ctx.cli.run("show enclosure")
        if not cli_has_privilege(res.text) and "NVMe" in enc.text:
            return CheckResult(Status.NOSUPPORT, "Baie NVMe sans port SAS.")
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire les ports SAS.")
    enc = ctx.cli.run("show enclosure")
    if not enc.ok:
        return from_cmd(enc)
    eng0 = next((r["ID"] for r in parse.horizontal(enc.text) if parse.is_engine0(r.get("ID", ""))), "")
    height = ""
    if eng0:
        h = ctx.cli.run("show enclosure enclosure_id=%s|filterColumn include columnList=Height(U)" % eng0)
        if not h.ok:
            return from_cmd(h)
        height = next((r.get("Height(U)", "") for r in parse.vertical(h.text) if r.get("Height(U)")), "")
        if not height:
            return CheckResult(Status.NOCHECK, "Impossible de lire la hauteur du moteur %s." % eng0)
    port0 = [".L0.IOM0.P0", ".R0.IOM0.P0"] if height in ("2", "6") else [".A0.P0", ".B0.P0"]
    errors, normal = [], []
    for r in rows:
        pid, health, running, rate = r.get("ID", ""), r.get("Health Status"), r.get("Running Status"), r.get("Working Rate(Mbps)")
        if health != NORMAL:
            errors.append("Port SAS %s : état de santé anormal (%s)" % (pid, health))
        if running != LINK_UP and pid in [eng0 + p for p in port0]:
            errors.append("Port SAS %s : état de fonctionnement anormal (%s)" % (pid, running))
        if health == NORMAL and running == LINK_UP:
            if any(s in pid for s in (".A", ".B", ".L", ".R")) and ".EXP" not in pid and ".P1" not in pid and "DAE" in pid:
                normal.append(pid)
            if rate not in ("6000", "12000"):
                errors.append("Port SAS %s : vitesse anormale (%s Mbit/s)" % (pid, rate))
    # show system config_model n'existe pas partout : comme SmartKit, absent = multi-contrôleur.
    single = "single" in ctx.cli.run("show system config_model").text.lower()
    if not single:
        for pid in normal:
            sym = _symmetrical(pid)
            if sym and sym not in normal:
                errors.append("Câblage SAS non symétrique : %s est relié mais pas %s." % (pid, sym))
    return verdict(errors)


def _symmetrical(port):
    for a, b in ((".A", ".B"), (".B", ".A"), (".L", ".R"), (".R", ".L")):
        if a in port:
            return port.replace(a, b)
    return ""


RDMA_RATES = ("10", "100", "1000", "10000", "25000", "40000", "100000", "200000")


@check("hardware_rdma_port")
def rdma_port(ctx):
    res = ctx.cli.run("show port general physical_type=RDMA")
    if not res.ok:
        return from_cmd(res)
    text = res.text
    exp, clu = text.find("Expansion Port:"), text.find("Cluster Port:")
    rows = parse.horizontal(text[exp:clu]) + parse.horizontal(text[clu:])
    errors = []
    for r in rows:
        pid = r.get("ID", "")
        if r.get("Health Status", "") != NORMAL:
            errors.append("Port RDMA %s : état de santé anormal (%s)" % (pid, r.get("Health Status", "")))
        if r.get("Running Status", "") != "Link Down" and r.get("Working Rate(Mbps)", "") not in RDMA_RATES:
            errors.append("Port RDMA %s : vitesse anormale (%s Mbit/s)" % (pid, r.get("Working Rate(Mbps)", "")))
    return verdict(errors)


BIT_ERROR_PORTS = ("RDMA", "SAS", "ETH", "FC", "FCoE", "PCIE")
BIT_ERROR_SPEC, BIT_ERROR_INTERVAL = 60, 30  # common.PORTS_BIT_ERROR_SPEC / _INTERVAL (secondes)


def _bit_errors(text):
    out = {}
    for name in BIT_ERROR_PORTS:
        chunk = parse.section(text, name + " port:")
        if not chunk:
            out[name] = []
            continue
        rows = parse.horizontal(chunk)
        if not rows:
            return None, name
        for r in rows:
            r.pop("Frame Length Errors", None)
        out[name] = rows
    return out, None


def _increased(first, second):
    for a, b in zip(first, second):
        for key, va in a.items():
            va, vb = str(va), str(b.get(key))
            if va.isdigit() and vb.isdigit() and int(va) != int(vb):
                return int(va) < int(vb)
    return False


@check("hardware_port_bit_error")
def port_bit_error(ctx):
    cmd = "show port bit_error"
    res = ctx.cli.run(cmd, cache=False)
    if not res.ok:
        return from_cmd(res)
    first, bad = _bit_errors(res.text)
    if first is None:
        return CheckResult(Status.NOCHECK, "Impossible de lire les compteurs d'erreurs des ports %s." % bad)
    for _ in range(BIT_ERROR_SPEC // BIT_ERROR_INTERVAL):
        ctx.sleep(BIT_ERROR_INTERVAL)
        res = ctx.cli.run(cmd, cache=False)
        if not res.ok:
            return from_cmd(res)
        nxt, bad = _bit_errors(res.text)
        if nxt is None:
            return CheckResult(Status.NOCHECK, "Impossible de lire les compteurs d'erreurs des ports %s." % bad)
        growing = [n for n in BIT_ERROR_PORTS
                   if len(first[n]) == len(nxt[n]) and _increased(first[n], nxt[n])]
        if growing:
            return CheckResult(Status.NOTPASS, "Erreurs de bit en augmentation sur les ports : %s." % ", ".join(growing))
    return CheckResult(Status.PASS)


# --- Firmware des disques (tables du script check_item_hardware_cli_disk_fw_version) ---
FW_NOT_PASS = {"LT1800RO": "H507", "LT0900RO": "H507", "MG06ACA10TE": "080D", "MG06ACA10TA": "080D",
               "MG06ACA800A": "080D", "MG06ACA800E": "080D"}
FW_NOT_PASS_RISK_SN = {"ST600MM0009": "N0F5", "ST1200MM0129": "C0G4", "ST1800MM0129": "C0G4", "ST2400MM0129": "C0G4"}
HSSD_TRIM = {"HSSD-D8394D215TN": "1049", "HSSD-D8394D230TN": "1049", "HSSD-D8394D230TE": "1049",
             "HSSD-D8594D215TN": "1019"}
FW_ST_BAD = ("SN02", "NN02", "K002", "K0B2", "K0C2")
FW_ST_UPGRADE = {"ST18000NM000J": "SN04", "ST16000NM000J": "SN04", "ST14000NM000J": "SN04",
                 "ST18000NM003J": "NN04", "ST14000NM003J": "NN04", "ST18000NM008J": "K006", "ST14000NM008J": "K006"}
FW_LOWER = {"HUC101818CS4200": "AAG4", "HUC101812CS4200": "AAG4", "HUS156060VLS600": "A8G0"}


def _sn_list(name):
    """Listes de numéros de série à risque : fournies à part (data/<name>), absentes sinon."""
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return {l.strip() for l in f if l.strip()}


@check("hardware_cli_disk_fw_version")
def disk_fw_version(ctx):
    res = ctx.cli.run(r"show disk general |filterColumn include columnList=ID,Manufacturer,Model,Firmware\sVersion,Serial\sNumber")
    if not res.ok:
        return CheckResult(res.status if res.status != Status.PASS else Status.NOCHECK, "Impossible de lire les disques.")
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    risk_sn, trim_sn = _sn_list("risk_sn.txt"), _sn_list("hssd_8300_trim.txt")
    errors, warnings = [], []
    for r in parse.nonstandard(res.text):
        did, model, fw, sn = r.get("ID", ""), r.get("Model", ""), r.get("Firmware Version", ""), r.get("Serial Number", "")
        if not fw or fw == "--":
            continue
        if model in FW_NOT_PASS and fw < FW_NOT_PASS[model]:
            errors.append("Disque %s (%s) : firmware %s, mise à niveau vers %s requise." % (did, model, fw, FW_NOT_PASS[model]))
        for table, sns, prefix in ((FW_NOT_PASS_RISK_SN, risk_sn, 8), (HSSD_TRIM, trim_sn, None)):
            if model in table and fw < table[model]:
                key = sn[:prefix] if prefix else sn
                if sns is None:
                    errors.append("Disque %s (%s) : firmware %s < %s ; liste des n° de série à risque non "
                                  "disponible, à vérifier." % (did, model, fw, table[model]))
                elif (len(sn) >= 8 if prefix else True) and key in sns:
                    errors.append("Disque %s (%s) : firmware %s, mise à niveau vers %s requise." % (did, model, fw, table[model]))
        if model in FW_ST_UPGRADE and fw in FW_ST_BAD:
            warnings.append("Disque %s (%s) : mise à niveau du firmware vers %s conseillée." % (did, model, FW_ST_UPGRADE[model]))
        if model in FW_LOWER and fw < FW_LOWER[model]:
            warnings.append("Disque %s (%s) : mise à niveau du firmware vers %s conseillée." % (did, model, FW_LOWER[model]))
    return verdict(errors, warnings)


DISK_USAGE_MAX = 60  # G_AvgDiskUsage (%)


@check("hardware_disk_usage_ratio")
def disk_usage_ratio(ctx):
    # Dorado V6 : `ld show userate` en mode debug ; la sortie est « True|False » puis le taux moyen.
    res = ctx.cli.run_debug("ld show userate d=4294967295 c=5 o=0")
    text = res.text
    if "Usage: ld show userate d=disktype c=cycle" in text:
        return _disk_usage_by_type(ctx)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if res.ok and "not found" not in text and "Usage:" not in text and lines:
        if lines[0] == "True" and len(lines) >= 2:
            try:
                rate = float(lines[1])
            except ValueError:
                return CheckResult(Status.NOCHECK, "Taux d'utilisation des disques illisible : %s" % lines[1])
            if rate <= DISK_USAGE_MAX:
                return CheckResult(Status.PASS, "Taux d'utilisation moyen des disques : %s %%." % lines[1])
            return CheckResult(Status.WARNING, "Taux d'utilisation moyen des disques élevé : %s %% (> %d %%)."
                               % (lines[1], DISK_USAGE_MAX))
        if lines[0] == "False":
            return CheckResult(Status.NOCHECK, "Aucun disque pour mesurer le taux d'utilisation.")
    if not cli_has_privilege(text):
        return CheckResult(Status.NOCHECK, "Le compte doit être super administrateur (mode debug).")
    return CheckResult(Status.NOCHECK, "Impossible de mesurer le taux d'utilisation des disques.")


DISK_TYPES = {"FC": 0, "SAS": 1, "SATA": 2, "SSD": 3, "NL_SAS": 4, "SLC_SSD": 5, "MLC_SSD": 6, "NVME_SSD": 14}


def _disk_usage_by_type(ctx):
    res = ctx.cli.run("show disk general |filterColumn include columnList=Type")
    types = sorted({DISK_TYPES[r["Type"]] for r in parse.horizontal(res.text) if r.get("Type") in DISK_TYPES})
    names = {v: k for k, v in DISK_TYPES.items()}
    warnings = []
    for t in types:
        r = ctx.cli.run_debug("ld show userate d=%d c=5" % t)
        if not r.ok:
            return CheckResult(Status.NOCHECK, "Impossible de mesurer le taux d'utilisation des disques.")
        for line in r.text.splitlines():
            if "Argv Use Rate" in line and ":" in line:
                val = line.split(":")[1].strip()
                if float(val) > DISK_USAGE_MAX:
                    warnings.append("Disques %s : taux d'utilisation moyen %s %%." % (names[t], val))
    return verdict([], warnings)
