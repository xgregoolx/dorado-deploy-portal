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
from app.hardware_layout import _service_role_label
from app.project import SWITCH_PAIRS, active_switches
from app.switch_api import SwitchAPI
from app.switches import SwitchRegistry

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_DIR = os.path.join(PROJECT_ROOT, "backups", "reports")
SWITCHES_FILE = os.path.join(PROJECT_ROOT, "backups", "switches.json")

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
# Schéma des connexions (SVG)
# ----------------------------------------------------------------------
def _esc(v):
    return html.escape(str(v if v is not None else "–"))


def diagram(report):
    bays, switches, links = report["bays"], report["switches"], report["links"]
    W, M = 1120, 30
    box_h = 92
    sw_y, bay_y = 40, 330 if switches else 60
    H = bay_y + box_h + 70
    parts = []

    def boxes(items, y, kind):
        n = max(len(items), 1)
        gap = 120
        w = (W - 2 * M - gap * (n - 1)) / n
        pos = {}
        for i, it in enumerate(items):
            x = M + i * (w + gap)
            pos[it["id"]] = (x, w)
            title = (it.get("system") or {}).get("sysname") or it.get("code") or it["id"].upper()
            sub = ((it.get("system") or {}).get("model") or "") + (f" · {it.get('host') or it.get('ip')}")
            parts.append(f'<rect x="{x:.0f}" y="{y}" width="{w:.0f}" height="{box_h}" rx="10" class="box {kind}"/>')
            parts.append(f'<text x="{x + 14:.0f}" y="{y + 26}" class="t1">{_esc(title)}</text>')
            parts.append(f'<text x="{x + 14:.0f}" y="{y + 44}" class="t2">{_esc(sub)}</text>')
        return pos

    sw_pos = boxes(switches, sw_y, "sw") if switches else {}
    bay_pos = boxes(bays, bay_y, "bay")

    # pins : ports reliés, répartis sur le bord bas (switch) / haut (baie)
    def pins(pos, key, y, edge):
        by_owner = {}
        for l in links:
            by_owner.setdefault(l[key], []).append(l)
        coords = {}
        for owner, ls in by_owner.items():
            if owner not in pos:
                continue
            x0, w = pos[owner]
            names = sorted({l["switch_port" if key == "switch" else "bay_port"] for l in ls})
            for i, nm in enumerate(names):
                px = x0 + w * (i + 1) / (len(names) + 1)
                coords[(owner, nm)] = px
                py = y + (box_h if edge == "bottom" else 0)
                parts.append(f'<circle cx="{px:.1f}" cy="{py}" r="3.5" class="pin"/>')
                label = nm.split("/", 1)[-1] if key == "switch" else nm.replace("CTE0.", "")
                ty = py - 8 if edge == "bottom" else py + 14
                anchor = "end" if edge == "bottom" else "start"
                parts.append(f'<text x="{px:.1f}" y="{ty}" class="pl" text-anchor="{anchor}" '
                             f'transform="rotate(-60 {px:.1f} {ty})">{_esc(label)}</text>')
        return coords

    sw_pins = pins(sw_pos, "switch", sw_y, "bottom")
    bay_pins = pins(bay_pos, "bay", bay_y, "top")
    for l in links:
        a, b = sw_pins.get((l["switch"], l["switch_port"])), bay_pins.get((l["bay"], l["bay_port"]))
        if a is None or b is None:
            continue
        y1, y2 = sw_y + box_h, bay_y
        color = ROLE_COLOR.get(l["role"], ROLE_COLOR[None])
        parts.insert(0, f'<path d="M{a:.1f},{y1} C{a:.1f},{(y1 + y2) / 2} {b:.1f},{(y1 + y2) / 2} {b:.1f},{y2}" '
                        f'stroke="{color}" class="link"/>')

    by_id = {s["id"]: s for s in switches}
    for first, second in SWITCH_PAIRS:
        a, b = by_id.get(first), by_id.get(second)
        if not (a and b and a.get("mlag", {}).get("peer_link_ports") and b.get("mlag", {}).get("peer_link_ports")):
            continue
        (x1, w1), (x2, _) = sw_pos[first], sw_pos[second]
        ym = sw_y + box_h / 2 + 18
        hb = a["mlag"].get("heartbeat")
        parts.append(f'<line x1="{x1 + w1:.0f}" y1="{ym}" x2="{x2:.0f}" y2="{ym}" class="peer"/>')
        parts.append(f'<text x="{(x1 + w1 + x2) / 2:.0f}" y="{ym - 8}" class="t2" text-anchor="middle">peer-link'
                     f'{" · " + _esc(hb) if hb else ""}</text>')
    if "sw2" in sw_pos and "sw3" in sw_pos:
        (x1, w1), (x2, _) = sw_pos["sw2"], sw_pos["sw3"]
        il = report["project"].get("interlink") or ""
        ym = sw_y + 22
        parts.append(f'<line x1="{x1 + w1:.0f}" y1="{ym}" x2="{x2:.0f}" y2="{ym}" class="inter"/>')
        parts.append(f'<text x="{(x1 + w1 + x2) / 2:.0f}" y="{ym - 8}" class="t2" text-anchor="middle">inter-salles</text>')
        if il:
            parts.append(f'<text x="{(x1 + w1 + x2) / 2:.0f}" y="{ym + 16}" class="pl" text-anchor="middle">{_esc(il)}</text>')
    if len(bays) == 2 and report["project"]["replication"] != "none":
        (x1, w1), (x2, _) = bay_pos[bays[0]["id"]], bay_pos[bays[1]["id"]]
        ym = bay_y + box_h / 2 + 22
        label = "HyperMetro" if report["project"]["replication"] == "hypermetro" else "HyperReplication"
        parts.append(f'<line x1="{x1 + w1:.0f}" y1="{ym}" x2="{x2:.0f}" y2="{ym}" class="rep"/>')
        parts.append(f'<text x="{(x1 + w1 + x2) / 2:.0f}" y="{ym - 8}" class="t2" text-anchor="middle">{label}</text>')
        q = report["project"].get("quorum_ip")
        if q:
            qx, qy = (x1 + w1 + x2) / 2, bay_y + box_h + 50
            parts.append(f'<line x1="{x1 + w1 - 20:.0f}" y1="{bay_y + box_h}" x2="{qx - 50:.0f}" y2="{qy}" class="rep"/>')
            parts.append(f'<line x1="{x2 + 20:.0f}" y1="{bay_y + box_h}" x2="{qx + 50:.0f}" y2="{qy}" class="rep"/>')
            parts.append(f'<rect x="{qx - 80:.0f}" y="{qy - 2}" width="160" height="30" rx="6" class="box q"/>')
            parts.append(f'<text x="{qx:.0f}" y="{qy + 18}" class="t2" text-anchor="middle">Quorum {_esc(q)}</text>')
            H = max(H, qy + 50)
    for b in bays:
        if b["id"] in bay_pos:
            x, w = bay_pos[b["id"]]
            mg = b.get("mgmt") or {}
            txt = " / ".join(f"{c} {v['ip']}" for c, v in mg.items() if v.get("ip"))
            parts.append(f'<text x="{x + 14:.0f}" y="{bay_y + 62}" class="t2">mgmt {_esc(txt or "?")}</text>')
            fcp = b.get("fc_ports") or []
            if fcp:
                parts.append(f'<text x="{x + 14:.0f}" y="{bay_y + 80}" class="t2">FC {sum(f["up"] for f in fcp)}/{len(fcp)} '
                             f'port(s) up</text>')
    # Fabric SAN : non lue (zoning client), reliée aux baies qui ont des ports FC up.
    fc_bays = [b for b in bays if b["id"] in bay_pos and any(f["up"] for f in b.get("fc_ports") or [])]
    if fc_bays:
        fy = bay_y + box_h + (110 if report["project"].get("quorum_ip") and len(bays) == 2 else 50)
        fx = W / 2
        for b in fc_bays:
            x, w = bay_pos[b["id"]]
            ups = [f["location"].replace("CTE0.", "") for f in b["fc_ports"] if f["up"]]
            bx = x + w / 2
            parts.insert(0, f'<line x1="{bx:.0f}" y1="{bay_y + box_h}" x2="{fx:.0f}" y2="{fy}" class="fc"/>')
            parts.append(f'<text x="{bx + 6:.0f}" y="{bay_y + box_h + 16}" class="pl">{_esc(", ".join(ups))}</text>')
        parts.append(f'<rect x="{fx - 110:.0f}" y="{fy}" width="220" height="30" rx="6" class="box fab"/>')
        parts.append(f'<text x="{fx:.0f}" y="{fy + 20}" class="t2" text-anchor="middle">Fabric SAN FC (client)</text>')
        H = max(H, fy + 70)
    legend = [r for r in ("iscsi", "nfs", "cifs", "replication") if any(l["role"] == r for l in links)]
    if fc_bays:
        legend.append("fc")
    for i, r in enumerate(legend):
        lx = M + i * 130
        parts.append(f'<line x1="{lx}" y1="{H - 20}" x2="{lx + 24}" y2="{H - 20}" stroke="{ROLE_COLOR[r]}" class="link"/>')
        parts.append(f'<text x="{lx + 30}" y="{H - 16}" class="t2">{ROLE_LABEL[r]}</text>')
    style = ("<style>.box{fill:#fff;stroke:#c9ced6;stroke-width:1.2}.box.sw{fill:#f4f7fb}.box.q{fill:#fbf7f0}"
             ".t1{font:600 15px system-ui,sans-serif;fill:#111}.t2{font:12px system-ui,sans-serif;fill:#555}"
             ".pl{font:10px ui-monospace,monospace;fill:#444}.pin{fill:#333}.link{fill:none;stroke-width:2;opacity:.85}"
             ".fc{stroke:#b23a48;stroke-width:2}.box.fab{fill:#fbf0f2}"
             ".peer{stroke:#333;stroke-width:3}.inter{stroke:#333;stroke-width:3;stroke-dasharray:2 4}.rep{stroke:#e07b16;stroke-width:2;stroke-dasharray:6 5}</style>")
    return f'<svg viewBox="0 0 {W} {H:.0f}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Schéma des connexions">{style}{"".join(parts)}</svg>'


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

    s.append("<section><h2>Schéma des connexions</h2>"
             + ("<p class='muted'>Câblage constaté par la table d'adresses MAC des switchs.</p>" if report["switches"] else
                "<p class='muted'>Vue logique : réseau de stockage hors périmètre du portail.</p>")
             + f"<div class='diagram'>{diagram(report)}</div></section>")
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
    .diagram{overflow-x:auto}.diagram svg{width:100%;min-width:760px;height:auto}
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
