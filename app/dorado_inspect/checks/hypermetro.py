"""Checks HyperMetro (catégories service et hypermetro de la checklist)."""
import ipaddress

from .. import parse
from ..cli import has_privilege as cli_has_privilege
from ..model import CheckResult, Status
from . import check, controllers, from_cmd, verdict

LINK_UP = ("Link Up", "Linkup")
PAIR_RUNNING_OK = ("Normal", "Synchronizing", "Paused")


def merge(results):
    """Ordre de priorité de service_hypermetro : échec > non supporté > non vérifié > réussi."""
    statuses = {r.status for r in results}
    msg = "\n".join(r.message for r in results if r.message)
    for s in (Status.NOTPASS, Status.NOSUPPORT, Status.NOCHECK, Status.WARNING):
        if s in statuses:
            return CheckResult(s, msg)
    return CheckResult(Status.PASS, msg)


def _table(ctx, cmd, what, rules, skip_without_privilege=False):
    """Commande tabulaire : `rules(row)` renvoie la liste des anomalies de la ligne."""
    res = ctx.cli.run(cmd)
    if skip_without_privilege and not cli_has_privilege(res.text):
        return CheckResult(Status.PASS)
    if not res.ok:
        return from_cmd(res)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    rows = parse.horizontal(res.text)
    if not rows:
        return CheckResult(Status.NOCHECK, "Impossible de lire : %s." % what)
    return verdict([e for r in rows for e in rules(r)])


def _quorum_links(r):
    if r.get("Link Status", "") != "Link Up":
        return ["Lien vers le serveur de quorum %s : état %s" % (r.get("Link ID", ""), r.get("Link Status", ""))]
    return []


def _quorum_server(r):
    if r.get("Running Status", "") != "Online":
        return ["Serveur de quorum %s : état %s" % (r.get("Server ID", ""), r.get("Running Status", ""))]
    return []


def _domain(r):
    if r.get("Running Status", "") != "Normal":
        return ["Domaine HyperMetro %s : état %s" % (r.get("ID", ""), r.get("Running Status", ""))]
    return []


def _pair(r):
    out = []
    if r.get("Health Status", "") != "Normal":
        out.append("Paire HyperMetro %s : santé %s" % (r.get("ID", ""), r.get("Health Status", "")))
    if r.get("Link Status", "") not in LINK_UP:
        out.append("Paire HyperMetro %s : lien %s" % (r.get("ID", ""), r.get("Link Status", "")))
    if r.get("Running Status", "") not in PAIR_RUNNING_OK:
        out.append("Paire HyperMetro %s : état %s" % (r.get("ID", ""), r.get("Running Status", "")))
    return out


def _cg(r):
    out = []
    if r.get("Health Status", "") != "Normal":
        out.append("Groupe de cohérence HyperMetro %s : santé %s" % (r.get("ID", ""), r.get("Health Status", "")))
    if r.get("Running Status", "") not in PAIR_RUNNING_OK:
        out.append("Groupe de cohérence HyperMetro %s : état %s" % (r.get("ID", ""), r.get("Running Status", "")))
    return out


def _vstore_pair(r):
    out = []
    rid, running = r.get("ID"), r.get("Running Status")
    if r.get("Health Status") != "Normal":
        out.append("Paire vStore HyperMetro %s : santé %s" % (rid, r.get("Health Status")))
    if running not in ("Normal", "Unsynchronized"):
        out.append("Paire vStore HyperMetro %s : état %s" % (rid, running))
    if r.get("Link Status") not in LINK_UP:
        out.append("Paire vStore HyperMetro %s : lien %s" % (rid, r.get("Link Status")))
    if running == "Normal" and r.get("Config Status") != "Normal":
        out.append("Paire vStore HyperMetro %s : configuration %s" % (rid, r.get("Config Status")))
    return out


@check("service_hypermetro")
def hypermetro(ctx):
    return merge([
        _table(ctx, "show quorum_server_link general", "liens de quorum", _quorum_links),
        _table(ctx, r"show quorum_server general|filterColumn include columnList=Server\sID,Running\sStatus",
               "serveurs de quorum", _quorum_server),
        _table(ctx, "show hyper_metro_domain general", "domaines HyperMetro", _domain),
        _table(ctx, "show hyper_metro_consistency_group general", "groupes de cohérence HyperMetro", _cg,
               skip_without_privilege=True),
        _table(ctx, r"show hyper_metro_pair general |filterRow column=Type predict=equal_to value=LUN "
                    r"|filterColumn include columnList=ID,Health\sStatus,Link\sStatus,Running\sStatus",
               "paires HyperMetro", _pair),
        # Absente en 6.1.8 : « ^ » -> pas de privilège -> ignorée, comme dans SmartKit.
        _table(ctx, r"show hyper_metro_vstore_pair general|filterColumn include columnList=ID,Health\sStatus,"
                    r"Running\sStatus,Link\sStatus,Config\sStatus", "paires vStore HyperMetro", _vstore_pair,
               skip_without_privilege=True),
    ])


def nas_domains(ctx):
    """common_cache.get_filesystem_domain_info_cache : [] si la baie ne gère pas le NAS."""
    res = ctx.cli.run("show fs_hyper_metro_domain general")
    if not cli_has_privilege(res.text) or "the current device does not support nas" in res.text.lower():
        return []
    if not res.ok:
        raise Uncheck(res.reason or "Impossible de lire les domaines HyperMetro NAS.")
    return parse.horizontal(res.text)


class Uncheck(Exception):
    """common.UnCheckException : le check s'arrête en NOCHECK avec ce message."""


def hypermetro_mode(domain):
    mode = domain.get("Work Mode", "")
    return not mode or mode.lower() == "hypermetro"


@check("service_hypermetro_quorum_link")
def hypermetro_quorum_link(ctx):
    res = ctx.cli.run(r"show hyper_metro_domain general |filterColumn include columnList=Quorum\sServer\sID,ID")
    if not res.ok:
        return CheckResult(Status.NOSUPPORT, res.reason)
    servers = []
    if not parse.no_record(res.text):
        no_quorum = []
        for r in parse.horizontal(res.text):
            sid = r.get("Quorum Server ID")
            if sid is None or r.get("ID") is None:
                return CheckResult(Status.NOCHECK, "Impossible de lire les domaines HyperMetro.")
            servers.append(sid)
            if sid in ("", "--"):
                no_quorum.append(r["ID"])
        if no_quorum:
            return CheckResult(Status.WARNING, "Domaine(s) HyperMetro sans serveur de quorum : %s." % ", ".join(no_quorum))
    try:
        nas = [d for d in nas_domains(ctx) if hypermetro_mode(d)]
    except Uncheck as e:
        return CheckResult(Status.NOCHECK, str(e))
    no_quorum = [d.get("ID") for d in nas if d.get("Quorum ID") in ("", "--")]
    if no_quorum:
        return CheckResult(Status.WARNING, "Domaine(s) HyperMetro NAS sans serveur de quorum : %s." % ", ".join(no_quorum))
    servers = set(servers) | {d.get("Quorum ID") for d in nas}
    if not servers:
        return CheckResult(Status.PASS)
    ctrls, err = controllers(ctx)
    if err:
        return CheckResult(Status.NOCHECK, err.message)

    links = ctx.cli.run("show quorum_server_link general")
    if not links.ok:
        return CheckResult(Status.NOCHECK, "Impossible de lire les liens vers les serveurs de quorum.")
    if parse.no_record(links.text):
        return CheckResult(Status.NOTPASS, "Aucun lien entre la baie et le serveur de quorum.")
    up, up_rows = {}, []
    for r in parse.horizontal(links.text):
        if r.get("Server Id") not in servers:
            continue
        if r.get("Link Status") is None or r.get("Local Controller") is None:
            return CheckResult(Status.NOCHECK, "Impossible de lire les liens vers les serveurs de quorum.")
        if r["Link Status"] == "Link Up":
            up.setdefault(r["Server Id"], []).append(r["Local Controller"])
            up_rows.append(r)
    missing = {}
    for sid in sorted(servers):
        lack = sorted(set(ctrls) - set(up.get(sid, [])))
        if lack:
            missing[sid] = "Serveur de quorum %s : aucun lien actif depuis le(s) contrôleur(s) %s." % (sid, ", ".join(lack))
    if not missing:
        return CheckResult(Status.PASS)

    # Moteurs 4U/6U : deux liens par le port de management d'un moteur suffisent (logic_engine_info_check).
    enc = ctx.cli.run(r"show enclosure |filterRow column=Logic\sType predict=equal_to value=Engine")
    if not enc.ok:
        return CheckResult(Status.WARNING, "\n".join(missing.values()))
    engines = parse.horizontal(enc.text)
    if not engines or any(not ("4u" in e.get("Type", "").lower() or "6u" in e.get("Type", "").lower()) for e in engines):
        return CheckResult(Status.WARNING, "\n".join(missing.values()))
    per_engine, mgmt_servers = {}, set()
    for r in up_rows:
        if "MGMT" in r.get("Local Port", ""):
            key = (r["Server Id"], r["Local Port"].split(".")[0])
            per_engine[key] = per_engine.get(key, 0) + 1
            mgmt_servers.add(r["Server Id"])
    if not per_engine:
        return CheckResult(Status.WARNING, "\n".join(missing.values()))
    errors = []
    for sid in sorted(mgmt_servers):
        lacking = sorted(e["ID"] for e in engines if per_engine.get((sid, e["ID"]), 0) < 2)
        missing.pop(sid, None)
        if lacking:
            errors.append("Serveur de quorum %s : moins de deux contrôleurs reliés pour le(s) moteur(s) %s."
                          % (sid, ", ".join(lacking)))
    msgs = list(missing.values()) + errors
    return CheckResult(Status.WARNING, "\n".join(msgs)) if msgs else CheckResult(Status.PASS)


def _remote_device_ids(ctx, cmd):
    res = ctx.cli.run(cmd)
    if not cli_has_privilege(res.text) or "the current device does not support nas" in res.text.lower():
        return [], None
    if not res.ok:
        return [], from_cmd(res)
    if parse.no_record(res.text):
        return [], None
    return [r["Remote Device ID"] for r in parse.nonstandard(res.text)
            if r.get("Remote Device ID") not in (None, "", "--")], None


def _normal_link(r):
    return r.get("In Remote Device") == "Yes" and r.get("Health Status") == "Normal" and r.get("Running Status") == "Link Up"


@check("service_hypermetro_remote_replication_link_doradov6")
def hypermetro_replication_links(ctx):
    """≥ 2 liens normaux par contrôleur vers chaque baie distante HyperMetro ; un échec devient un avertissement."""
    ids = set()
    for cmd in (r"show hyper_metro_domain general|filterColumn include columnList=Remote\sDevice\sID",
                r"show fs_hyper_metro_domain general|filterColumn include columnList=Remote\sDevice\sID"):
        found, err = _remote_device_ids(ctx, cmd)
        if err:
            return err
        ids |= set(found)
    if not ids:
        return CheckResult(Status.PASS)
    ctrls, err = controllers(ctx)
    if err:
        return CheckResult(Status.NOCHECK, err.message)
    engines = sorted({c[0] for c in ctrls})
    errors = []
    for dev in sorted(ids):
        res = ctx.cli.run("show remote_device link remote_device_id=%s" % dev)
        fc_at, ip_at = res.text.find("FC Link:"), res.text.find("IP Link:")
        if not res.ok or fc_at == -1:
            return CheckResult(Status.NOCHECK, "Impossible de lire les liens vers la baie distante %s." % dev)
        kinds = {}
        fc = parse.horizontal(res.text[fc_at:ip_at] if ip_at != -1 else res.text[fc_at:])
        ip = parse.horizontal(res.text[ip_at:]) if ip_at != -1 else []
        if fc:
            kinds["FC"] = fc
        if ip:
            kinds["IP"] = ip
        if not kinds:
            return CheckResult(Status.NOCHECK, "Impossible de lire les liens vers la baie distante %s." % dev)
        dev_errors = []
        if len(kinds) > 1:
            dev_errors.append("Liens FC et IP mélangés vers la même baie.")
        else:
            if "FC" in kinds and any(r.get("Local Controller") == "--" for r in kinds["FC"]):
                # Carte partagée : par moteur, ≥ 2 liens sur le plan haut (H*) et ≥ 2 sur le plan bas (L*).
                for eng in engines:
                    cards = [r.get("Local Port ID", "").split(".") for r in kinds["FC"]
                             if _normal_link(r) and r.get("Local Port ID", "").split(".")[0] == "CTE" + eng]
                    cards = [p[-2].upper() for p in cards if len(p) >= 4]
                    if sum(c.startswith("H") for c in cards) < 2 or sum(c.startswith("L") for c in cards) < 2:
                        dev_errors.append("Moteur CTE%s : liens FC non redondants sur les deux plans." % eng)
                kinds.pop("FC")
            for kind, rows in kinds.items():
                for c in ctrls:
                    n = sum(1 for r in rows if _normal_link(r) and r.get("Local Controller") == c)
                    if n < 2:
                        dev_errors.append("Contrôleur %s : %d lien(s) %s normal(aux), 2 minimum." % (c, n, kind))
        if dev_errors:
            errors.append("Baie distante %s :\n%s" % (dev, "\n".join(dev_errors)))
    return CheckResult(Status.WARNING, "\n".join(errors)) if errors else CheckResult(Status.PASS)


# --- Contrôles « deux baies » : la baie distante doit être ajoutée (peers) -------------------

ON_REMOTE_MISSING = ("Baie distante %s non ajoutée à l'inspection : ajoutez-la pour vérifier la cohérence "
                     "HyperMetro.")


def _rows(cli, cmd, parser=parse.horizontal, nas=False):
    """Lit une commande sur une baie ; [] si fonction NAS absente ; Uncheck sinon en erreur."""
    res = cli.run(cmd)
    if nas and (not cli_has_privilege(res.text) or "the current device does not support nas" in res.text.lower()):
        return []
    if not res.ok:
        raise Uncheck("%s : %s" % (cmd, res.reason or "échec"))
    return [] if parse.no_record(res.text) else parser(res.text)


def domains(cli, nas=False):
    """{domaine: id du remote device} (getDomainInfo)."""
    out = {}
    for r in _rows(cli, "show fs_hyper_metro_domain general" if nas else "show hyper_metro_domain general", nas=nas):
        if nas and not hypermetro_mode(r):
            continue
        out[r.get("ID", "")] = r.get("Remote Device ID", "")
    return out


def domain_remote_sn(cli, domain_map):
    """{domaine: SN de la baie distante} (getRemoteDeviceInfo)."""
    by_id = {r.get("ID", ""): r.get("SN", "") for r in _rows(cli, "show remote_device general")}
    return {d: by_id[rid] for d, rid in domain_map.items() if rid in by_id}


def hm_remote_sns(ctx):
    """common.getHyperMetroRemoteDeviceSn : SN des baies distantes des domaines HyperMetro SAN."""
    rids = {rid for rid in domains(ctx.cli).values() if rid and rid != "--"}
    if not rids:
        return []
    return sorted({sn for d, sn in domain_remote_sn(ctx.cli, {i: i for i in rids}).items() if sn and sn != "--"})


def added_remotes(ctx):
    """common.checkAddedRemoteDevSn -> (SN ajoutés, CheckResult bloquant ou None).

    Aucune baie distante ajoutée : NOCHECK chez SmartKit, rendu en avertissement en mise en service
    (common_utils.get_result_bureau).
    """
    sns = hm_remote_sns(ctx)
    if not sns:
        return [], None
    added = [sn for sn in sns if ctx.remote(sn)]
    if not added:
        return [], CheckResult(Status.WARNING, ON_REMOTE_MISSING % ", ".join(sns))
    return added, None


def san_pairs(cli):
    return _rows(cli, r"show hyper_metro_pair general |filterRow column=Type predict=equal_to value=LUN|filterColumn "
                      r"include columnList=Local\sID,Remote\sID,ID,Domain\sID", parser=parse.nonstandard)


def nas_pairs(cli):
    return _rows(cli, r"show hyper_metro_pair general |filterRow column=Type predict=equal_to value=FS|filterColumn "
                      r"include columnList=Local\sID,Remote\sID,ID,Domain\sID", parser=parse.nonstandard)


def bureau_result(errors=(), warnings=(), nochecks=()):
    """common_utils.merge_result en mise en service : NOCHECK -> avertissement."""
    if errors:
        return CheckResult(Status.NOTPASS, "\n".join(list(errors) + list(warnings) + list(nochecks)))
    if warnings or nochecks:
        return CheckResult(Status.WARNING, "\n".join(list(warnings) + list(nochecks)))
    return CheckResult(Status.PASS)


def _version(cli):
    res = cli.run("show upgrade package")
    if not res.ok:
        raise Uncheck(res.reason or "show upgrade package")
    at = res.text.find("HotPatch Version")
    soft = parse.horizontal(res.text[:at]) if at != -1 else parse.horizontal(res.text)
    hot = parse.horizontal(res.text[at:]) if at != -1 else []
    return (next((r["Current Version"] for r in soft if r.get("Current Version")), ""),
            next((r["Current Version"] for r in hot if r.get("Current Version")), ""))


def _online_controllers(cli):
    res = cli.run("show controller general")
    if not res.ok:
        raise Uncheck(res.reason or "show controller general")
    return sum(1 for r in parse.vertical(res.text) if r.get("Running Status") == "Online")


def _model(cli):
    return next((r.get("Product Model", "") for r in parse.vertical(cli.run("show system general").text)), "")


def guarded(fn):
    def wrapper(ctx):
        try:
            return fn(ctx)
        except Uncheck as e:
            return CheckResult(Status.NOCHECK, str(e))
    wrapper.__name__ = fn.__name__
    return wrapper


@check("hypermetro_hc_ver_cpu_consistency_doradoV6")
@guarded
def hc_ver_cpu_consistency(ctx):
    san = domains(ctx.cli)
    nas = domains(ctx.cli, nas=True)
    all_domains = dict(nas, **san)
    if not _rows(ctx.cli, "show hyper_metro_pair general", parser=parse.nonstandard):
        return CheckResult(Status.PASS, "Aucune paire HyperMetro.")
    remote_of = domain_remote_sn(ctx.cli, all_domains)
    added, blocking = added_remotes(ctx)
    if blocking:
        return blocking
    local = (_model(ctx.cli), _version(ctx.cli), _online_controllers(ctx.cli))
    errors, warnings, notes = [], [], []
    for dom, sn in sorted(remote_of.items()):
        pairs = [p for p in (san_pairs(ctx.cli) if dom in san else nas_pairs(ctx.cli)) if p.get("Domain ID") == dom]
        if not pairs:
            continue
        if sn not in added:
            notes.append(ON_REMOTE_MISSING % sn)
            continue
        rcli = ctx.remote(sn)
        remote = (_model(rcli), _version(rcli), _online_controllers(rcli))
        if local[0] != remote[0]:
            errors.append("Modèles différents : %s (local) / %s (baie %s)." % (local[0], remote[0], sn))
        if local[1] != remote[1]:
            errors.append("Versions différentes : %s (local) / %s (baie %s)." % (" ".join(local[1]), " ".join(remote[1]), sn))
        if local[2] != remote[2]:
            warnings.append("Nombre de contrôleurs en ligne différent : %d (local) / %d (baie %s). Prévoir des "
                            "performances équivalentes des deux côtés." % (local[2], remote[2], sn))
    if errors:
        return CheckResult(Status.NOTPASS, "\n".join(errors + warnings + notes))
    if warnings:
        return CheckResult(Status.WARNING, "\n".join(warnings + notes))
    return CheckResult(Status.PASS, "\n".join(notes))


def _quorum_detail(cli, dom, nas):
    cmd = ("show fs_hyper_metro_domain general domain_id=%s" if nas else "show hyper_metro_domain general domain_id=%s") % dom
    res = cli.run(cmd)
    if not cli_has_privilege(res.text) or "the current device does not support nas" in res.text.lower():
        return {}
    if not res.ok:
        raise Uncheck("%s : %s" % (cmd, res.reason))
    for r in parse.vertical(res.text):
        name = r.get("Quorum Server Name", "") or r.get("Quorum Name", "")
        return {"name": "" if name == "--" else name, "mode": r.get("Quorum Mode", "")}
    return {}


def _arb_sn(cli):
    """`arb showall` (mode debug) : {nom du serveur de quorum: SN}."""
    res = cli.run_debug("arb showall")
    if not res.ok:
        raise Uncheck("arb showall : %s" % (res.reason or "échec"))
    lines, out = [l.strip() for l in res.text.splitlines()], {}
    for prev, line in zip(lines, lines[1:]):
        if line.startswith("name:") and prev.startswith("sn:"):
            name = line.split(":", 1)[1].strip()[:-1]
            if name:
                out[name] = prev.split(":", 1)[1].strip()[:-1]
    return out


@check("hypermetro_quorum_consistence_bureau")
@guarded
def quorum_consistence(ctx):
    san, nas = domains(ctx.cli), domains(ctx.cli, nas=True)
    if not san and not nas:
        return CheckResult(Status.PASS)
    added, blocking = added_remotes(ctx)
    if blocking:
        return blocking
    local_sn = _arb_sn(ctx.cli)
    errors, warnings, notes = [], [], []
    for domain_map, is_nas in ((san, False), (nas, True)):
        for dom, sn in sorted(domain_remote_sn(ctx.cli, domain_map).items()):
            if sn not in added:
                notes.append(ON_REMOTE_MISSING % sn)
                continue
            rcli = ctx.remote(sn)
            loc, rem = _quorum_detail(ctx.cli, dom, is_nas), _quorum_detail(rcli, dom, is_nas)
            ln, rn, lm, rm = loc.get("name", ""), rem.get("name", ""), loc.get("mode", ""), rem.get("mode", "")
            static = lm == "Static Priority" and rm == "Static Priority"
            if not ln and not rn and static:
                errors.append("Domaine %s : aucun serveur de quorum, mode priorité statique." % dom)
                continue
            if ln and rn and static:
                errors.append("Domaine %s : serveur de quorum configuré mais mode priorité statique." % dom)
                continue
            if not ln and not rn and lm != "Static Priority" and rm != "Static Priority":
                errors.append("Domaine %s : aucun serveur de quorum et mode non statique." % dom)
                continue
            mismatch = False
            if bool(ln) != bool(rn):
                errors.append("Domaine %s : serveur de quorum absent côté %s." % (dom, "local" if not ln else "distant"))
                mismatch = True
            if lm != rm:
                errors.append("Domaine %s : mode de quorum différent (%s / %s)." % (dom, lm, rm))
                mismatch = True
            if mismatch:
                continue
            remote_sn = _arb_sn(rcli)
            if local_sn.get(ln, "") != remote_sn.get(rn, ""):
                errors.append("Domaine %s : serveurs de quorum différents (SN %s / %s)."
                              % (dom, local_sn.get(ln, "?"), remote_sn.get(rn, "?")))
    return bureau_result(errors, warnings, notes)


def _lun_info(cli, lun_id):
    res = cli.run("show lun general lun_id=%s" % lun_id)
    if not res.ok:
        return None
    for r in parse.vertical(res.text):
        return {"loc": r.get("Disk Location", ""), "comp": r.get("Compression Enabled", ""),
                "dedup": r.get("Dedup Enabled", "")}
    return {}


@check("hypermetro_lun_configuration_doradov6")
@guarded
def lun_configuration(ctx):
    san = domains(ctx.cli)
    if not san:
        return CheckResult(Status.PASS)
    pairs = san_pairs(ctx.cli)
    if not pairs:
        return CheckResult(Status.PASS)
    added, blocking = added_remotes(ctx)
    if blocking:
        return blocking
    errors, warnings, notes = [], [], []
    for dom, sn in sorted(domain_remote_sn(ctx.cli, san).items()):
        dom_pairs = [p for p in pairs if p.get("Domain ID") == dom]
        if not dom_pairs:
            continue
        if sn not in added:
            notes.append(ON_REMOTE_MISSING % sn)
            continue
        rcli = ctx.remote(sn)
        for p in dom_pairs:
            loc, rem = _lun_info(ctx.cli, p.get("Local ID")), _lun_info(rcli, p.get("Remote ID"))
            if loc is None or rem is None:
                notes.append("Paire %s : LUN illisible." % p.get("ID"))
                continue
            if loc.get("comp") != rem.get("comp"):
                warnings.append("Paire %s : compression différente entre les deux LUN." % p.get("ID"))
            if loc.get("dedup") != rem.get("dedup"):
                warnings.append("Paire %s : déduplication différente entre les deux LUN." % p.get("ID"))
            if "External" in (loc.get("loc"), rem.get("loc")):
                errors.append("Paire %s : LUN sur une baie hétérogène (External)." % p.get("ID"))
    if errors:
        return CheckResult(Status.NOTPASS, "\n".join(errors + notes))
    if warnings:
        return CheckResult(Status.WARNING, "\n".join(warnings + notes + ["Alignez les attributs des deux LUN de chaque paire."]))
    return bureau_result(nochecks=notes)


@check("hypermetro_fs_info_consistency_for_nas")
@guarded
def fs_info_consistency(ctx):
    nas = {r.get("ID"): r.get("Remote Device ID") for r in _rows(ctx.cli, "show fs_hyper_metro_domain general", nas=True)}
    if not nas:
        return CheckResult(Status.PASS)
    remote_of = domain_remote_sn(ctx.cli, nas)
    added, blocking = added_remotes(ctx)
    if blocking:
        return blocking
    warnings, notes = [], []

    def fs(cli, fid):
        res = cli.run("show file_system general file_system_id=%s" % fid)
        if not cli_has_privilege(res.text):
            return None
        if not res.ok:
            raise Uncheck(res.reason)
        for r in parse.vertical(res.text):
            return r.get("Block Size")
        return None

    for dom, sn in sorted(remote_of.items()):
        if sn not in added:
            notes.append(ON_REMOTE_MISSING % sn)
            continue
        for p in nas_pairs(ctx.cli):
            lb, rb = fs(ctx.cli, p.get("Local ID")), fs(ctx.remote(sn), p.get("Remote ID"))
            if lb != rb:
                warnings.append("FS %s / %s : Block Size différent (%s / %s)." % (p.get("Local ID"), p.get("Remote ID"), lb, rb))
    if warnings:
        return CheckResult(Status.WARNING, "\n".join(warnings + notes))
    return bureau_result(nochecks=notes)


@check("software_nas_pair_status")
@guarded
def nas_pair_status(ctx):
    errors = []
    bad = [r.get("Link ID") for r in _rows(ctx.cli, "show quorum_server_link general") if r.get("Link Status") != "Link Up"]
    if bad:
        errors.append("Liens de quorum anormaux : %s." % ", ".join(bad))
    bad = [r.get("Server ID") for r in _rows(ctx.cli, r"show quorum_server general|filterColumn include "
                                                       r"columnList=Server\sID,Running\sStatus")
           if r.get("Running Status") != "Online"]
    if bad:
        errors.append("Serveurs de quorum anormaux : %s." % ", ".join(bad))
    bad = [r.get("ID") for r in _rows(ctx.cli, "show fs_hyper_metro_domain general", nas=True)
           if r.get("Running Status") != "Normal"]
    if bad:
        errors.append("Domaines HyperMetro NAS anormaux : %s." % ", ".join(bad))
    bad = [r.get("ID") for r in _rows(ctx.cli, r"show hyper_metro_pair general |filterRow column=Type predict=equal_to "
                                               r"value=FS |filterColumn include columnList=ID,Health\sStatus,"
                                               r"Link\sStatus,Running\sStatus")
           if r.get("Health Status") != "Normal" or r.get("Running Status") not in PAIR_RUNNING_OK
           or r.get("Link Status") not in LINK_UP]
    if bad:
        errors.append("Paires HyperMetro NAS anormales : %s." % ", ".join(bad))
    return verdict(errors)


@check("software_rep_vstore_pair")
@guarded
def rep_vstore_pair(ctx):
    res = ctx.cli.run("show vstore_pair general")
    if not cli_has_privilege(res.text):
        return CheckResult(Status.PASS)
    if not res.ok:
        raise Uncheck(res.reason)
    rows = [] if parse.no_record(res.text) else parse.horizontal(res.text)
    if rows and "Rep Type" in rows[0]:
        rows = [r for r in rows if r.get("Rep Type") == "hyper_metro"]
    bad = [r.get("ID") for r in rows if r.get("Health Status") != "Normal"]
    if bad:
        return CheckResult(Status.NOTPASS, "Paires vStore en état anormal : %s." % ", ".join(bad))
    if not rows:
        return CheckResult(Status.PASS)
    vstores = []
    for r in rows:
        detail = ctx.cli.run(r"show vstore_pair general pair_id=%s|filterColumn include columnList=Local\sVstore\sID" % r.get("ID"))
        if not detail.ok:
            raise Uncheck(detail.reason)
        vstores += [d.get("Local Vstore ID") for d in parse.vertical(detail.text)]
    mismatched = []
    for vid in vstores:
        _, (fs, pairs) = ctx.cli.run_vstore(vid, [
            r"show file_system general |filterRow column=Description predict=not predict2=equal_to "
            r"value=Created\sfrom\sKubernetes\sCSI |filterRow column=Clone predict=equal_to value=No logicOp=and "
            r"column=Audit\sLog\sFS predict=equal_to value=No",
            "show hyper_metro_pair general |filterRow column=Type predict=equal_to value=FS"])
        if not fs.ok or not pairs.ok:
            raise Uncheck("Lecture impossible dans le vStore %s." % vid)
        if len(parse.nonstandard(fs.text)) != len(parse.nonstandard(pairs.text)):
            mismatched.append(vid)
    if mismatched:
        return CheckResult(Status.NOTPASS, "vStore(s) %s : tous les systèmes de fichiers ne sont pas en paire HyperMetro."
                           % ", ".join(mismatched))
    return CheckResult(Status.PASS)


@check("software_3rdmultipath_hyper_metro_config_Dorado_V6_bureau")
def third_party_multipath(ctx):
    """Multipath tiers des hôtes HyperMetro.

    SmartKit compare les initiateurs de la baie aux hôtes ajoutés à l'inspection. Sans hôte ajouté,
    son script ne relève ni échec ni point non vérifié : le résultat est « réussi ».
    """
    res = ctx.cli.run("show hyper_metro_pair general")
    if not res.ok:
        if any("license" in l.lower() for l in res.text.splitlines()):
            return CheckResult(Status.PASS)
        return from_cmd(res)
    if parse.no_record(res.text) or not parse.horizontal(res.text):
        return CheckResult(Status.PASS)
    return CheckResult(Status.PASS, "Paires HyperMetro présentes : la configuration multipath des hôtes n'est pas "
                                    "vérifiée (aucun hôte ajouté à l'inspection).")


@check("hypermetro_host_nmp_hyprMtr_lun_info_bureau")
def host_nmp_lun_info(ctx):
    """LUN HyperMetro mappés : SmartKit attend la découverte des LUN par les hôtes ajoutés."""
    res = ctx.cli.run(r"show hyper_metro_pair general |filterRow column=Type predict=equal_to value=LUN "
                      r"|filterColumn include columnList=WWN,Local\sID", timeout=180)
    if parse.no_record(res.text):
        return CheckResult(Status.PASS)
    pairs = parse.nonstandard(res.text)
    if not pairs:
        return CheckResult(Status.PASS)
    mapped = []
    for p in pairs:
        lun = ctx.cli.run("show lun general lun_id=%s" % p.get("Local ID"))
        if any(r.get("Exposed To Initiator") == "Yes" for r in parse.vertical(lun.text)):
            mapped.append(p.get("Local ID"))
    if not mapped:
        return CheckResult(Status.PASS)
    return CheckResult(Status.NOCHECK, "LUN HyperMetro mappés (%s) : SmartKit vérifie leur découverte par le "
                                       "multipath des hôtes ajoutés à l'inspection, ce que dorado_inspect ne fait "
                                       "pas. Lancez l'inspection avant de mapper les LUN HyperMetro." % ", ".join(mapped))


def _arb_issues(cli, sn, domain, detail_cmd, nas):
    """checkDomainQuoServerLinkIp : liens de quorum Link Up, sur au moins deux sous-réseaux."""
    pairs = _rows(cli, r"show hyper_metro_pair general |filterRow column=Domain\sID predict=equal_to value=%s"
                       r"|filterColumn include columnList=Local\sID,Remote\sID,ID,Domain\sID" % domain)
    if not [p for p in pairs if p.get("ID")]:
        return []
    res = cli.run(detail_cmd % domain)
    if nas and (not cli_has_privilege(res.text) or "the current device does not support nas" in res.text.lower()):
        return []
    if not res.ok:
        raise Uncheck(res.reason)
    detail = next(iter(parse.vertical(res.text)), {})
    issues = []
    for key in (("Quorum Server ID", "Quorum ID"), ("Standby Quorum ID",)):
        sid = next((detail[k] for k in key if k in detail), "")
        if sid in ("", "--"):
            if key[0] == "Quorum Server ID":
                return issues
            continue
        links = _rows(cli, "show quorum_server_link general server_id=%s" % sid)
        if not links:
            issues.append("Baie %s : aucun lien vers le serveur de quorum %s." % (sn, sid))
            continue
        up = []
        for l in links:
            if l.get("Link Status") != "Link Up":
                issues.append("Baie %s : lien %s vers le serveur de quorum %s pas Link Up." % (sn, l.get("Link ID"), sid))
            else:
                up.append(l.get("Local Port", ""))
        if len(up) < 2:
            continue
        ports = {r.get("Logical Port Name"): r for r in _rows(
            cli, r"show logical_port general|filterColumn include columnList=Logical\sPort\sName,IPv4\sAddress,"
                 r"IPv4\sMask,IPv6\sAddress,IPv6\sMask", parser=parse.nonstandard) if r.get("Logical Port Name") in up}
        nets = set()
        for r in ports.values():
            for addr, mask in ((r.get("IPv4 Address"), r.get("IPv4 Mask")), (r.get("IPv6 Address"), r.get("IPv6 Mask"))):
                if addr and addr != "--" and mask and mask != "--":
                    try:
                        nets.add(ipaddress.ip_interface("%s/%s" % (addr, mask)).network)
                    except ValueError:
                        pass
        if len(nets) < 2:
            issues.append("Baie %s : les liens vers le serveur de quorum %s (%s) sont sur le même réseau ; prévoir "
                          "deux réseaux d'arbitrage distincts." % (sn, sid, ", ".join(sorted(ports))))
    return issues


@check("hypermetro_arbnetwork_config_doradov6")
@guarded
def arbnetwork_config(ctx):
    """Réseau d'arbitrage des deux baies ; tout écart est un avertissement (merge_result en « suggestion »)."""
    san = {d: r for d, r in domains(ctx.cli).items()
           if [p for p in san_pairs(ctx.cli) if p.get("Domain ID") == d]}
    nas = {d: r for d, r in domains(ctx.cli, nas=True).items()
           if [p for p in nas_pairs(ctx.cli) if p.get("Domain ID") == d]}
    if not san and not nas:
        return CheckResult(Status.PASS)
    added, blocking = added_remotes(ctx)
    if blocking:
        return blocking
    warnings, notes = [], []
    for domain_map, nas_mode, cmd in ((san, False, "show hyper_metro_domain general domain_id=%s"),
                                      (nas, True, "show fs_hyper_metro_domain general domain_id=%s")):
        for dom, sn in sorted(domain_remote_sn(ctx.cli, domain_map).items()):
            warnings += _arb_issues(ctx.cli, ctx.device.serial, dom, cmd, nas_mode)
            if sn not in added:
                notes.append(ON_REMOTE_MISSING % sn)
                continue
            warnings += _arb_issues(ctx.remote(sn), sn, dom, cmd, nas_mode)
    return bureau_result(warnings=warnings, nochecks=notes)
