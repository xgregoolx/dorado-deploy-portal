"""Rapport d'installation (DAT de l'intégrateur), lot 4 du déroulé guidé.

`generate(project, deployment_state)` lit l'état RÉEL des baies et des
switchs (pas les valeurs déclarées dans le projet), corrèle le câblage par
la table d'adresses MAC des switchs (les Dorado n'émettent pas de LLDP sur
leurs ports front-end) et écrit une page HTML autonome, imprimable en PDF :
backups/reports/<id>.html (+ <id>.json, les données brutes).

Chaque partie est collectée indépendamment : une baie ou un switch
injoignable donne une section « non lue » avec l'erreur, pas un échec du
rapport entier.
"""

import html
import json
import os
import re
from datetime import datetime

from app import base_config, fc as fc_mod, inspection
from app.dorado_api import DoradoAPI
from app.hardware_images import detect_model
from app.hardware_layout import _service_role_label, build_chassis
from app.project import SWITCH_PAIRS, active_switches
from app.switch_api import SwitchAPI
from app.switches import SwitchRegistry

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_DIR = os.path.join(PROJECT_ROOT, "backups", "reports")
SWITCHES_FILE = os.path.join(PROJECT_ROOT, "backups", "switches.json")
# Vues matérielles (mêmes composants que les pages Stockage et Réseau), construites
# par `npm run build` (frontend/vite.report.config.ts) et inlinées dans le rapport.
VIEWS_BUNDLE = os.path.join(PROJECT_ROOT, "frontend", "dist", "report", "report-views.js")

ROLE_LABEL = {"iscsi": "iSCSI", "nfs": "NFS", "cifs": "CIFS", "nfs+cifs": "NFS + CIFS", "replication": "Réplication",
              "management": "Management", "maintenance": "Maintenance", "service": "Service", "fc": "FC"}
ROLE_COLOR = {"iscsi": "#2f6fdf", "nfs": "#1f9d6b", "cifs": "#8a4fd8", "nfs+cifs": "#1f9d6b",
              "replication": "#e07b16", "fc": "#b23a48", "management": "#6b7280", "service": "#2f6fdf", None: "#9aa1ab"}
PHYSICAL_PORT = re.compile(r"^\d*GE\d+/\d+/\d+$")
RUNNING = {"10": "connecté", "1": "normal", "27": "en ligne", "33": "à synchroniser", "41": "synchronisé"}


def _norm_mac(mac):
    return re.sub(r"[^0-9a-f]", "", (mac or "").lower())


def _safe(fn, errors, label):
    try:
        return fn()
    except Exception as e:  # une partie illisible ne doit pas empêcher le rapport
        errors.append(f"{label} : {type(e).__name__}: {e}")
        return None


# ----------------------------------------------------------------------
# Collecte
# ----------------------------------------------------------------------
def _collect_bay(bay, data):
    out = {"id": bay["id"], "code": bay["code"], "site": bay.get("site"), "ip": bay["ip"], "errors": []}
    try:
        api = DoradoAPI(bay["ip"], bay["user"], bay["password"])
        api.login()
    except Exception as e:
        out["errors"].append(f"connexion {bay['ip']} : {e}")
        return out
    err = out["errors"]
    try:
        s = api.get_system_info()
        out["system"] = {"esn": s.get("ID"), "model": s.get("productModeString") or s.get("PRODUCTMODE"),
                         "version": s.get("pointRelease") or s.get("PRODUCTVERSION"), "wwn": s.get("wwn"),
                         "health_ok": s.get("HEALTHSTATUS") == "1"}
        out["mgmt"] = {}
        for c in ("A", "B"):
            p = _safe(lambda: api.get_management_eth_port(c), err, f"management {c}") or {}
            out["mgmt"][c] = {"ip": p.get("IPV4ADDR"), "mask": p.get("IPV4MASK"), "gateway": p.get("IPV4GATEWAY")}
        lic = _safe(lambda: base_config.license_status(api, s["ID"]), err, "licence") or {}
        active = lic.get("active") or {}
        out["license"] = {"serial": active.get("serial"),
                          "features": [f["name"] for f in active.get("features", []) if f.get("valid")],
                          "expires": min((f["expires"] for f in active.get("features", []) if f.get("expires")), default=None)}
        out["pools"] = (_safe(lambda: base_config.pool_status(api), err, "pool") or {}).get("pools", [])
        out["ntp"] = (_safe(lambda: base_config.ntp_status(api), err, "NTP") or {}).get("servers", [])
        out["dns"] = (_safe(lambda: base_config.dns_status(api), err, "DNS") or {}).get("servers", [])
        out["timezone"] = _safe(api.get_timezone, err, "fuseau horaire") or ""
        lifs = _safe(api.get_lifs, err, "LIF") or []
        out["lifs"] = sorted(({"name": l.get("NAME"), "role": _service_role_label(l), "port": l.get("HOMEPORTNAME"),
                               "ip": l.get("IPV4ADDR"), "mask": l.get("IPV4MASK")} for l in lifs),
                             key=lambda l: (l["role"] or "", l["port"] or ""))
        ports = _safe(api.get_eth_ports, err, "ports") or []
        roles = {}
        for l in out["lifs"]:
            roles.setdefault(l["port"], l)
        out["ports"] = [{"location": p.get("LOCATION"), "mac": p.get("MACADDRESS"), "mtu": p.get("MTU"),
                         "speed": p.get("SPEED"), "up": p.get("RUNNINGSTATUS") == "10",
                         "role": (roles.get(p.get("LOCATION")) or {}).get("role"),
                         "ip": (roles.get(p.get("LOCATION")) or {}).get("ip")} for p in ports]
        out["fc_ports"] = _safe(lambda: fc_mod.ports(api), err, "ports FC") or []
        out["chassis"] = _safe(lambda: build_chassis(
            s, api.get_controllers(), api.get_intf_modules(), api.get_backup_powers(), api.get_power_supplies(),
            ports, api.get_fc_ports(), lifs, model_key=detect_model(s.get("productModeString"))), err, "vue matérielle")
        out["hosts"] = [{"name": h.get("NAME"), "os": h.get("OPERATIONSYSTEM"), "id": h.get("ID")}
                        for h in (_safe(api.get_hosts, err, "hosts") or [])] if hasattr(api, "get_hosts") else []
        if data["replication"] != "none":
            out["remote_devices"] = [{"name": r.get("NAME"), "sn": r.get("SN"), "status": RUNNING.get(r.get("RUNNINGSTATUS"), r.get("RUNNINGSTATUS")),
                                      "health_ok": r.get("HEALTHSTATUS") == "1"} for r in (_safe(api.get_remote_devices, err, "remote devices") or [])]
            if data["replication"] == "hypermetro":
                out["hm_domains"] = [{"name": d.get("NAME"), "status": RUNNING.get(d.get("RUNNINGSTATUS"), d.get("RUNNINGSTATUS")),
                                      "quorum": d.get("CPSNAME") or d.get("CPSID")} for d in (_safe(api.get_hypermetro_domains, err, "domaines HyperMetro") or [])]
                out["hm_pairs"] = len(_safe(api.get_hypermetro_pairs, err, "paires HyperMetro") or [])
            else:
                out["rep_pairs"] = len(_safe(api.get_replication_pairs, err, "paires de réplication") or [])
    finally:
        try:
            api.logout()
        except Exception:
            pass
    last = inspection.history(bay["id"])
    if last:
        r = last[0]
        out["inspection"] = {"id": r.get("id"), "pass_rate": r.get("pass_rate"), "passed": r.get("passed"),
                             "blocking": r.get("blocking", []), "ended": r.get("ended")}
    return out


def _collect_switch(sw_id, sw):
    out = {"id": sw_id, "host": sw["host"], "errors": []}
    try:
        with SwitchAPI(sw["host"], sw["user"], sw["password"], port=sw.get("port", 22)) as api:
            err = out["errors"]
            info = _safe(api.get_system_info, err, "système") or {}
            out["system"] = {k: info.get(k) for k in ("sysname", "model", "software_version", "esn", "hostname") if info.get(k)}
            out["inventory"] = _safe(api.inventory, err, "vue matérielle")
            out["vlans"] = [{"id": v.get("id"), "name": v.get("name") or v.get("description")} for v in (_safe(api.get_vlans, err, "VLAN") or [])]
            mlag = _safe(api.get_mlag, err, "M-LAG") or {}
            out["mlag"] = {"groups": mlag.get("dfs_groups", []), "peer_link_ports": mlag.get("peer_link_ports", [])}
            state = _safe(lambda: api.cli(["display dfs-group 1 m-lag"], enter_system_view=False), err, "état M-LAG") or ""
            m = re.search(r"Heart beat state\s*:\s*(\S+)", state)
            out["mlag"]["heartbeat"] = m.group(1) if m else None
            out["mac_table"] = _safe(api.get_mac_table, err, "table MAC") or {}
            out["lldp"] = _safe(api.get_lldp, err, "LLDP") or {}
            itfs = _safe(api.get_interfaces, err, "interfaces") or []
            out["ports_up"] = sorted(i["name"] for i in itfs if i.get("oper_status") == "up" and i.get("type") in ("10GE", "25GE", "40GE", "100GE"))
    except Exception as e:
        out["errors"].append(f"connexion {sw['host']} : {e}")
    return out


def _links(bays, switches):
    """Câblage constaté : port switch -> port Dorado, par la MAC apprise."""
    by_mac = {}
    for b in bays:
        for p in b.get("ports", []):
            if p.get("mac"):
                by_mac[_norm_mac(p["mac"])] = (b, p)
    links = []
    for sw in switches:
        for port, macs in sorted(sw.get("mac_table", {}).items()):
            # Ports physiques seulement : le M-LAG synchronise les MAC de l'autre
            # switch sur le peer-link (Eth-Trunk), ce ne sont pas des câbles.
            if not PHYSICAL_PORT.match(port) or port in sw.get("mlag", {}).get("peer_link_ports", []):
                continue
            hit = next((by_mac[_norm_mac(m)] for m in macs if _norm_mac(m) in by_mac), None)
            if hit:
                b, p = hit
                links.append({"switch": sw["id"], "switch_name": (sw.get("system") or {}).get("sysname") or sw["id"].upper(),
                              "switch_port": port, "bay": b["id"], "bay_code": b["code"],
                              "bay_port": p["location"], "role": p.get("role"), "ip": p.get("ip")})
    return links


def collect(project, deployment_state=None):
    data = project.load()
    bays = [_collect_bay(b, data) for b in project.active_bays(data)]
    switches = []
    if data.get("network") == "huawei":
        active = active_switches(data)
        for sw_id, sw in sorted(SwitchRegistry(SWITCHES_FILE).load().items()):
            if sw_id in active:  # SW3/SW4 d'un ancien projet à deux paires : ignorés
                switches.append(_collect_switch(sw_id, sw))
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "project": {"name": data.get("name") or "", "site": (project.active_bays(data)[0].get("site") or ""),
                    "replication": data["replication"], "network": data.get("network"),
                    "protocols": data["common"]["protocols"], "replication_link": data["replication_params"]["link"],
                    "ntp": data["common"]["ntp"], "dns": data["common"]["dns"],
                    "timezone": data["common"].get("timezone") or "",
                    "interlink": data["network_params"].get("interlink") if len(active_switches(data)) > 2 else "",
                    "networks": {r: {"range": n["range"], "gateway": n["gateway"]} for r, n in data["common"]["networks"].items() if n["range"]}
                    | {f"{r} FT2": {"range": n["ft2"]["range"], "gateway": n["ft2"]["gateway"]}
                       for r, n in data["common"]["networks"].items() if (n.get("ft2") or {}).get("range")}
                    | {f"{r}|{b['code']}": {"range": n["range"], "gateway": n["gateway"]}
                       for b in project.active_bays(data) for r, n in (b.get("networks") or {}).items() if n.get("range")}
                    | {f"{r} FT2|{b['code']}": {"range": n["ft2"]["range"], "gateway": n["ft2"]["gateway"]}
                       for b in project.active_bays(data) for r, n in (b.get("networks") or {}).items()
                       if (n.get("ft2") or {}).get("range")},
                    "quorum_ip": data["replication_params"].get("quorum_ip") if data["replication"] == "hypermetro" else None,
                    "hosts": data["hosts"], "lun_groups": data["lun_groups"]},
        "bays": bays,
        "switches": switches,
        "links": _links(bays, switches),
        "deployment": {k: deployment_state.get(k) for k in ("started_at", "finished_at", "status")} | {
            # généré par la dernière étape : le déroulé est terminé si tout le reste l'est
            "status": "done" if all(s["status"] in ("ok", "skipped") for s in deployment_state["steps"]
                                    if s["id"] != "report") else deployment_state.get("status"),
            "steps": [{"title": s["title"], "status": s["status"], "message": s["message"]} for s in deployment_state["steps"]]
        } if deployment_state else None,
    }


# ----------------------------------------------------------------------
# Vues matérielles
# ----------------------------------------------------------------------
def _esc(v):
    return html.escape(str(v if v is not None else "–"))


def _views_bundle():
    try:
        with open(VIEWS_BUNDLE, encoding="utf-8") as f:
            return f.read().replace("</script", "<\\/script")
    except OSError:
        return None


def hardware_data(report):
    """Données des vues matérielles : châssis des baies, inventaire des switchs et,
    par port switch, le rôle du port Dorado câblé dessus (table MAC)."""
    links = {}
    for l in report["links"]:
        links.setdefault(l["switch"], {})[l["switch_port"]] = {"role": l["role"], "remote": f"{l['bay_code']} {l['bay_port']}"}
    return {
        "bays": [{"id": b["id"], "chassis": b["chassis"]} for b in report["bays"] if b.get("chassis")],
        "switches": [{"id": sw["id"], "inventory": sw["inventory"], "peer_link_ports": (sw.get("mlag") or {}).get("peer_link_ports", []),
                      "links": links.get(sw["id"], {})} for sw in report["switches"] if sw.get("inventory")],
    }


def _rooms(report):
    """Équipements groupés par salle : avec deux paires de switchs, SW1/SW2 + 1re baie
    en salle 1 et SW3/SW4 + 2e baie en salle 2 ; sinon un seul groupe."""
    bays, switches = report["bays"], report["switches"]
    if not any(sw["id"] in SWITCH_PAIRS[1] for sw in switches):
        return [(None, switches, bays)]
    out = []
    for i, pair in enumerate(SWITCH_PAIRS):
        room_bays = bays[i:i + 1]
        site = room_bays[0].get("site") if room_bays else None
        out.append((f"Salle {i + 1}" + (f" · {site}" if site else ""), [sw for sw in switches if sw["id"] in pair], room_bays))
    return out


def _liaisons(report):
    p, rows = report["project"], []
    by_id = {sw["id"]: sw for sw in report["switches"]}
    for i, pair in enumerate(SWITCH_PAIRS):
        a, b = (by_id.get(x) for x in pair)
        if not (a and b):
            continue
        ml = a.get("mlag") or {}
        ports = ", ".join(ml.get("peer_link_ports", []))
        names = " ↔ ".join((x.get("system") or {}).get("sysname") or x["id"].upper() for x in (a, b))
        rows.append((f"Peer-link M-LAG {names}", (f"<code>{_esc(ports)}</code>" if ports else "non configuré")
                     + (f" · heartbeat <b>{_esc(ml['heartbeat'])}</b>" if ml.get("heartbeat") else "")))
    if len(report["switches"]) > 2:
        rows.append(("Lien inter-salles", f"<code>{_esc(p['interlink'])}</code> · Eth-Trunk 10 (M-LAG)" if p.get("interlink") else "non déclaré"))
    if len(report["bays"]) == 2 and p["replication"] != "none":
        label = "HyperMetro" if p["replication"] == "hypermetro" else "HyperReplication"
        codes = " ↔ ".join(b["code"] for b in report["bays"])
        rows.append((f"{label} {codes}", f"lien {_esc((p.get('replication_link') or 'ip').upper())}"
                     + (f" · quorum <code>{_esc(p['quorum_ip'])}</code>" if p.get("quorum_ip") else "")))
    for b in report["bays"]:
        ups = [f["location"].replace("CTE0.", "") for f in b.get("fc_ports") or [] if f["up"]]
        if ups:
            rows.append((f"Fabric SAN FC {b['code']}", f"{len(ups)} port(s) up : <code>{_esc(', '.join(ups))}</code> (zoning client)"))
    return rows


def hardware_section(report):
    bundle = _views_bundle()
    parts = []
    for title, switches, bays in _rooms(report):
        if title:
            parts.append(f"<h3 class='room'>{_esc(title)}</h3>")
        for sw in switches:
            sysi = sw.get("system") or {}
            name = sysi.get("sysname") or sw["id"].upper()
            parts.append(f"<div class='hw-item'><div class='hw-title'><b>{_esc(name)}</b> <span class='muted'>"
                         f"{_esc(sysi.get('model') or 'switch')} · {_esc(sw['host'])} · façade</span></div>"
                         + (f"<div class='hw' data-hw='switch:{_esc(sw['id'])}'></div>" if sw.get("inventory") else
                            "<p class='muted'>Vue non disponible (switch non lu).</p>") + "</div>")
        for b in bays:
            sysi = b.get("system") or {}
            parts.append(f"<div class='hw-item'><div class='hw-title'><b>{_esc(b['code'])}</b> <span class='muted'>"
                         f"{_esc(sysi.get('model') or 'baie')} · {_esc(b['ip'])} · vue arrière</span></div>"
                         + (f"<div class='hw' data-hw='bay:{_esc(b['id'])}'></div>" if b.get("chassis") else
                            "<p class='muted'>Vue non disponible (baie non lue).</p>") + "</div>")
    liaisons = _liaisons(report)
    if liaisons:
        parts.append("<h3>Liaisons</h3>" + _kv(liaisons))
    if bundle is None:
        parts.insert(0, "<div class='warn'>Vues matérielles absentes : le bundle <code>frontend/dist/report/report-views.js</code> "
                        "est introuvable (lancer <code>npm run build</code> dans frontend/).</div>")
    else:
        data = json.dumps(hardware_data(report), ensure_ascii=False).replace("</", "<\\/")
        parts.append(f"<script type='application/json' id='hw-data'>{data}</script><script>{bundle}</script>")
    return "".join(parts)


# ----------------------------------------------------------------------
# Page HTML
# ----------------------------------------------------------------------
def _table(headers, rows):
    if not rows:
        return '<p class="muted">Aucun.</p>'
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _kv(pairs):
    return "<dl>" + "".join(f"<dt>{_esc(k)}</dt><dd>{v}</dd>" for k, v in pairs) + "</dl>"


def _errors(item):
    if not item.get("errors"):
        return ""
    return '<div class="warn"><b>Lecture incomplète :</b><ul>' + "".join(f"<li>{_esc(e)}</li>" for e in item["errors"]) + "</ul></div>"


def _initiator(i):
    if isinstance(i, dict):
        return fc_mod.format_wwpn(i.get("id")) if i.get("kind") == "fc" else i.get("id")
    return i


def render(report):
    p = report["project"]
    title = p["name"] or "Projet sans nom"
    when = report["generated_at"].replace("T", " ")
    rep = {"none": "Aucune", "hypermetro": "HyperMetro", "hyperreplication": "HyperReplication"}[p["replication"]]
    s = []
    s.append(f"<header><div class='kicker'>Rapport d'installation</div><h1>{_esc(title)}</h1>"
             f"<p class='muted'>{_esc(p['site'] or '')} · généré le {_esc(when)}</p></header>")

    ok_bays = sum(1 for b in report["bays"] if not b["errors"])
    insp = [b.get("inspection", {}).get("pass_rate") for b in report["bays"] if b.get("inspection")]
    dep = report.get("deployment") or {}
    s.append("<section><h2>Synthèse</h2>" + _kv([
        ("Baies", f"{len(report['bays'])} ({ok_bays} lue(s) sans erreur)"),
        ("Protocoles d'accès", _esc(", ".join(ROLE_LABEL.get(x, x) for x in p.get("protocols", [])) or "–")),
        ("Réplication", _esc(rep) + (f" sur lien {_esc((p.get('replication_link') or 'ip').upper())}" if p["replication"] != "none" else "")),
        ("Réseau de stockage", "Switchs Huawei" if p["network"] == "huawei" else "Autre constructeur / pas de switch"),
        ("Switchs", str(len(report["switches"])) if report["switches"] else "–"),
        ("Liens constatés", f"{len(report['links'])} port(s) Dorado reliés à un switch" if report["switches"] else "–"),
        ("Inspection", ", ".join(f"{r} %" for r in insp) if insp else "non lancée"),
        ("Déploiement", _esc({"done": "terminé", "error": "en erreur", "waiting": "en attente", "running": "en cours",
                              "stopped": "arrêté"}.get(dep.get("status"), "hors déroulé guidé"))),
    ]) + "</section>")

    s.append("<section><h2>Vue matérielle</h2>"
             + ("<p class='muted'>État lu sur les équipements. Liseré coloré d'un port switch : rôle du port Dorado câblé dessus "
                "(corrélé par la table d'adresses MAC) ; « PL » = peer-link M-LAG.</p>" if report["switches"] else
                "<p class='muted'>État lu sur les baies ; réseau de stockage hors périmètre du portail.</p>")
             + hardware_section(report) + "</section>")
    if report["switches"]:
        s.append("<section><h2>Câblage</h2>" + _table(
            ["Switch", "Port switch", "Baie", "Port baie", "Rôle", "IP"],
            [[_esc(l["switch_name"]), f"<code>{_esc(l['switch_port'])}</code>", _esc(l["bay_code"]), f"<code>{_esc(l['bay_port'])}</code>",
              _esc(ROLE_LABEL.get(l["role"], l["role"] or "–")), f"<code>{_esc(l['ip'])}</code>"] for l in report["links"]]) + "</section>")

    s.append("<section><h2>Variables communes</h2>" + _kv([
        ("NTP", _esc(", ".join(p["ntp"]) or "–")), ("DNS", _esc(", ".join(p["dns"]) or "–")),
        ("Fuseau horaire", _esc(p.get("timezone") or "–")),
        *[(f"Réseau {ROLE_LABEL.get(r.split('|')[0], r.split('|')[0])}" + (f" {r.split('|')[1]}" if "|" in r else ""), f"<code>{_esc(n['range'])}</code>" + (f" · passerelle <code>{_esc(n['gateway'])}</code>" if n["gateway"] else ""))
          for r, n in p["networks"].items()],
    ]) + "</section>")

    for b in report["bays"]:
        sysi = b.get("system") or {}
        mg = b.get("mgmt") or {}
        lic = b.get("license") or {}
        body = _errors(b) + _kv([
            ("Modèle", _esc(sysi.get("model"))), ("ESN", f"<code>{_esc(sysi.get('esn'))}</code>"),
            ("Version", _esc(sysi.get("version"))), ("Santé", "normale" if sysi.get("health_ok") else "<b class='bad'>à vérifier</b>"),
            *[(f"Management {c}", f"<code>{_esc(v.get('ip'))}/{_esc(v.get('mask'))}</code>" + (f" gw <code>{_esc(v['gateway'])}</code>" if v.get("gateway") else ""))
              for c, v in mg.items()],
            ("Licence", _esc(lic.get("serial")) + (f" · expiration {_esc(lic['expires'])}" if lic.get("expires") else "")),
            ("Fonctions licenciées", _esc(", ".join(lic.get("features", [])) or "–")),
            ("NTP / DNS", _esc(", ".join(b.get("ntp", [])) or "–") + " / " + _esc(", ".join(b.get("dns", [])) or "–")),
            ("Fuseau horaire", _esc(b.get("timezone") or "–")),
        ])
        body += "<h3>Storage pool</h3>" + _table(["Nom", "RAID", "Capacité", "Libre", "État"],
                                                 [[_esc(x["name"]), _esc(x["raid"]), f"{x['total_tb']} To", f"{x['free_tb']} To",
                                                   "en ligne" if x.get("online") else "<b class='bad'>hors ligne</b>"] for x in b.get("pools", [])])
        body += "<h3>Interfaces logiques</h3>" + _table(["Nom", "Rôle", "Port", "IP"],
                                                        [[f"<code>{_esc(l['name'])}</code>", _esc(ROLE_LABEL.get(l["role"], l["role"])),
                                                          f"<code>{_esc(l['port'])}</code>", f"<code>{_esc(l['ip'])}/{_esc(l['mask'])}</code>"]
                                                         for l in b.get("lifs", [])])
        if b.get("fc_ports"):
            body += "<h3>Ports FC</h3>" + _table(["Port", "WWPN", "État", "Débit", "Initiateurs connectés"],
                                                 [[f"<code>{_esc(f['location'])}</code>", f"<code>{_esc(f['wwpn'])}</code>",
                                                   "up" if f["up"] else "<span class='muted'>down</span>",
                                                   f"{f['speed']} Gb/s" if f["speed"] else "–", str(f["initiators"])]
                                                  for f in b["fc_ports"]])
        if "remote_devices" in b:
            body += "<h3>Réplication</h3>" + _table(["Remote device", "ESN distant", "État"],
                                                    [[_esc(r["name"]), f"<code>{_esc(r['sn'])}</code>", _esc(r["status"])] for r in b["remote_devices"]])
            if "hm_domains" in b:
                body += _table(["Domaine HyperMetro", "État", "Quorum"], [[_esc(d["name"]), _esc(d["status"]), _esc(d["quorum"])] for d in b["hm_domains"]])
                body += f"<p class='muted'>{b.get('hm_pairs', 0)} paire(s) HyperMetro.</p>"
            else:
                body += f"<p class='muted'>{b.get('rep_pairs', 0)} paire(s) de réplication.</p>"
        i = b.get("inspection")
        if i:
            body += (f"<h3>Inspection</h3><p>Taux de réussite <b>{_esc(i['pass_rate'])} %</b> ({_esc(i['ended'])})"
                     f" · rapport détaillé : <code>backups/inspections/{_esc(b['id'])}/{_esc(i['id'])}.html</code></p>")
            if i["blocking"]:
                body += _table(["Point bloquant", "Message"], [[_esc(x["id"]), _esc(x["message"])] for x in i["blocking"]])
        s.append(f"<section><h2>{_esc(b['code'])} <span class='muted'>{_esc(b['ip'])}</span></h2>{body}</section>")

    for sw in report["switches"]:
        sysi = sw.get("system") or {}
        ml = sw.get("mlag") or {}
        body = _errors(sw) + _kv([
            ("Modèle", _esc(sysi.get("model"))), ("Version", _esc(sysi.get("software_version"))),
            ("IP de management", f"<code>{_esc(sw['host'])}</code>"),
            ("VLAN", _esc(", ".join(f"{v['id']}{' ' + v['name'] if v.get('name') else ''}" for v in sw.get("vlans", [])) or "–")),
            ("M-LAG", (f"DFS-group {', '.join(g['group_id'] + ' (priorité ' + str(g.get('priority')) + ')' for g in ml.get('groups', []))}"
                       if ml.get("groups") else "non configuré")
             + (f" · peer-link {_esc(', '.join(ml.get('peer_link_ports', [])))}" if ml.get("peer_link_ports") else "")
             + (f" · heartbeat <b>{_esc(ml.get('heartbeat'))}</b>" if ml.get("heartbeat") else "")),
            ("Ports actifs", _esc(", ".join(sw.get("ports_up", [])) or "–")),
        ])
        lldp = sw.get("lldp") or {}
        if lldp:
            body += "<h3>Voisins LLDP</h3>" + _table(["Port", "Équipement", "Port distant", "IP"],
                                                      [[f"<code>{_esc(k)}</code>", _esc(v.get("system_name")), _esc(v.get("port_description") or v.get("port_id")),
                                                        _esc(v.get("mgmt_address"))] for k, v in sorted(lldp.items())])
        s.append(f"<section><h2>{_esc(sysi.get('sysname') or sw['id'].upper())} <span class='muted'>{_esc(sw['host'])}</span></h2>{body}</section>")

    hosts = p.get("hosts") or []
    s.append("<section><h2>Hosts et LUN déclarés</h2>" + _table(
        ["Host", "OS", "Groupe", "Baies", "Initiateurs"],
        [[_esc(h.get("name")), _esc(h.get("os")), _esc(h.get("group") or "–"), _esc(", ".join(h.get("bays", []))),
          "<br>".join(f"<code>{_esc(_initiator(i))}</code>" for i in h.get("initiators", []))] for h in hosts])
        + _table(["Groupe de LUN", "LUN", "Mapping", "Réplication"],
                 [[_esc(g.get("name")), str(len(g.get("luns", []))), _esc(g.get("host_group") or "–"),
                   "HyperMetro" if g.get("hypermetro") else _esc(g.get("rep_mode") or "–")] for g in p.get("lun_groups") or []])
        + "</section>")

    if dep:
        icons = {"ok": "✔", "skipped": "–", "error": "✖", "waiting": "…", "pending": "·", "running": "…"}
        s.append("<section><h2>Journal du déploiement</h2>"
                 f"<p class='muted'>Commencé le {_esc((dep.get('started_at') or '').replace('T', ' '))}"
                 + (f", terminé le {_esc(dep['finished_at'].replace('T', ' '))}" if dep.get("finished_at") else "") + "</p>"
                 + _table(["", "Étape", "Résultat"], [[icons.get(x["status"], ""), _esc(x["title"]),
                                                       _esc(x["message"] or {"skipped": "ignorée", "pending": "non exécutée"}.get(x["status"], ""))]
                                                      for x in dep["steps"]]) + "</section>")

    s.append("<section class='sign'><h2>Réception</h2><div class='sig'><div>Intégrateur<br><span>Nom, date, signature</span></div>"
             "<div>Client<br><span>Nom, date, signature</span></div></div></section>")

    css = """
    :root{--fg:#15171a;--muted:#5d6570;--line:#e2e5ea;--bg:#fff;--accent:#c7000b}
    *{box-sizing:border-box}body{margin:0;background:#f5f6f8;color:var(--fg);font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
    main{max-width:1180px;margin:0 auto;padding:32px 20px 60px}
    header{border-bottom:3px solid var(--accent);padding-bottom:14px;margin-bottom:24px}
    .kicker{text-transform:uppercase;letter-spacing:.08em;font-size:12px;color:var(--accent);font-weight:600}
    h1{margin:4px 0 2px;font-size:28px}h2{font-size:18px;margin:0 0 12px}h3{font-size:14px;margin:18px 0 8px}
    section{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:20px;margin-bottom:16px;break-inside:avoid}
    .muted{color:var(--muted);font-weight:400}.bad{color:#b42318}
    dl{display:grid;grid-template-columns:max-content 1fr;gap:6px 18px;margin:0}dt{color:var(--muted)}dd{margin:0}
    .tw{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line);vertical-align:top}
    th{color:var(--muted);font-weight:600;background:#fafbfc}code{font:12px ui-monospace,SFMono-Regular,Menlo,monospace}
    .hw-item{margin:14px 0 18px}.hw-title{margin-bottom:6px}.hw{overflow-x:auto}.hw svg{display:block;width:100%;min-width:760px;height:auto}
    h3.room{margin-top:22px;padding-top:12px;border-top:1px solid var(--line)}h3.room:first-of-type{margin-top:4px;padding-top:0;border:0}
    .hw-legend{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:6px;font-size:12px;color:var(--muted)}
    .hw-legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
    .warn{background:#fff8e6;border:1px solid #f1d38a;border-radius:8px;padding:8px 12px;margin-bottom:12px;font-size:13px}.warn ul{margin:4px 0 0 18px;padding:0}
    .sig{display:grid;grid-template-columns:1fr 1fr;gap:24px}.sig div{border:1px dashed var(--line);border-radius:8px;padding:14px;min-height:110px;font-weight:600}
    .sig span{font-weight:400;color:var(--muted);font-size:12px}
    @media print{body{background:#fff}main{padding:0}section{border:none;padding:8px 0;border-top:1px solid var(--line);border-radius:0}}
    """
    return (f"<!doctype html><html lang='fr'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>Rapport d'installation · {_esc(title)}</title><style>{css}</style></head><body><main>{''.join(s)}</main></body></html>")


# ----------------------------------------------------------------------
# Fichiers
# ----------------------------------------------------------------------
def generate(project, deployment_state=None):
    report = collect(project, deployment_state)
    os.makedirs(REPORT_DIR, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", report["project"]["name"] or "projet").strip("_") or "projet"
    report_id = f"{slug}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    with open(os.path.join(REPORT_DIR, report_id + ".json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    with open(os.path.join(REPORT_DIR, report_id + ".html"), "w", encoding="utf-8") as f:
        f.write(render(report))
    return report_id, report


def list_reports():
    if not os.path.isdir(REPORT_DIR):
        return []
    out = []
    for name in sorted(os.listdir(REPORT_DIR), reverse=True):
        if name.endswith(".html"):
            rid = name[:-5]
            out.append({"id": rid, "size": os.path.getsize(os.path.join(REPORT_DIR, name)),
                        "created": datetime.fromtimestamp(os.path.getmtime(os.path.join(REPORT_DIR, name))).isoformat(timespec="seconds")})
    return out


def report_path(report_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", report_id or ""):
        raise KeyError(report_id)
    path = os.path.join(REPORT_DIR, report_id + ".html")
    if not os.path.exists(path):
        raise KeyError(report_id)
    return path
