"""État HyperMetro + quorum en lecture seule, pour la vue topologique façon
DeviceManager (page /hypermetro) : baie locale, baie distante, quorum server
et les trois liaisons entre eux.

Rien n'est écrit. Les deux baies et le conteneur quorum sont interrogés en
parallèle ; une source injoignable donne un état « unknown » sans faire
échouer le reste.

Codes d'état (doc REST 6.1.8 §4.6.48 / §4.6.53 / §4.6.54) :
- domaine HyperMetro RUNNINGSTATUS : 1 normal, 33 à récupérer, 35 invalide ;
  CPTYPE : 1 quorum server, 2 quorum disk, 3 aucun ;
- QuorumServer RUNNINGSTATUS : 27 en ligne, 28 hors ligne ;
- QuorumServerLink / remote_device RUNNINGSTATUS : 10 lien up, 11 lien down.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor

from app.dorado_api import DoradoAPI
from app.hypermetro import QUORUM_CONTAINER
from app.quorum_host import QuorumHost

NORMAL, ABNORMAL, UNKNOWN = "normal", "abnormal", "unknown"

DOMAIN_STATUS = {"1": "Normal", "33": "À récupérer", "35": "Invalide"}
QUORUM_MODE = {"1": "Quorum server", "2": "Quorum disk", "3": "Aucun"}
QS_STATUS = {"27": "En ligne", "28": "Hors ligne"}
LINK_STATUS = {"10": "Lien up", "11": "Lien down"}


def _list(fn):
    return fn() or []


def _read_bay(bay, quorum_ip):
    """Tout ce qu'une baie sait de l'HyperMetro : identité, remote devices,
    domaines, quorum server (celui dont SERVERIPA = quorum_ip) et ses liens."""
    out = {"ip": bay["ip"], "label": bay.get("label") or bay["ip"], "reachable": False}
    try:
        with DoradoAPI(bay["ip"], bay["user"], bay["password"]) as api:
            system = api.get_system_info()
            out.update({
                "reachable": True,
                "esn": system.get("ID"),
                "name": system.get("NAME"),
                "model": system.get("productModeString"),
                "version": system.get("pointRelease") or system.get("PRODUCTVERSION"),
                "health_ok": system.get("HEALTHSTATUS") == "1",
                "mgmt_ips": [l.get("IPV4ADDR") for l in _list(api.get_lifs) if l.get("ROLE") == "6"],
                "remote_devices": _list(api.get_remote_devices),
                "domains": _list(api.get_hypermetro_domains),
            })
            qs = next((q for q in _list(api.get_quorum_servers) if q.get("SERVERIPA") == quorum_ip), None)
            out["quorum_server"] = qs
            out["quorum_links"] = [l for l in _list(api.get_quorum_server_links) if qs and l.get("PARENTID") == qs.get("ID")]
            pairs = _list(lambda: api._request("get", "HyperMetroPair"))
            out["pairs"] = {"total": len(pairs), "normal": sum(1 for p in pairs if p.get("RUNNINGSTATUS") == "1"),
                            "health_ok": sum(1 for p in pairs if p.get("HEALTHSTATUS") == "1")}
            out["consistency_groups"] = len(_list(lambda: api._request("get", "HyperMetro_ConsistentGroup")))
    except Exception as e:  # baie injoignable ou session refusée : état inconnu
        out["error"] = str(e)
    return out


_KV = re.compile(r"^\s*([^:]+?)\s*:+\s*(.*?)\s*$")


def _read_quorum(quorum_cfg):
    """Conteneur quorum (docker, sur la machine quorum locale ou SSH) +
    `quorum_ctl.sh status` (qsadmin) parsé : CA, certificat, whitelist,
    sessions TLS établies par les baies."""
    host = QuorumHost(quorum_cfg or {})
    out = {"container": QUORUM_CONTAINER, "reachable": False, "host": host.label}
    try:
        with host:
            code, raw = host.run("docker inspect -f '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.State.StartedAt}}' "
                                 f"{QUORUM_CONTAINER}", check=False, privileged=True, timeout=30)
            if code != 0:
                out["error"] = raw.strip()[-200:] or "conteneur introuvable"
                return out
            state, health, started = raw.strip().split("|")
            out.update({"state": state, "health": health or None, "started_at": started[:19].replace("T", " ")})
            stdout = host.ctl("status", timeout=60, container=QUORUM_CONTAINER)
    except Exception as e:
        out["error"] = str(e)[-300:]
        return out

    out["reachable"] = True
    ca, cert, whitelist, listen, sessions = {}, {}, [], [], []
    section = None
    for raw in stdout.splitlines():
        line = raw.replace("admin:/>", "").rstrip()
        if not line.strip():
            continue
        if "CA Fingerprint" in line or "Private key algorithm" in line or line.strip().startswith("Status:"):
            section = "ca"
        elif "Cert name:" in line and "White" not in line and section != "wl":
            section = "cert"
        elif "White List Enabled" in line:
            section = "wl"
        elif line.strip().startswith("Index") and "Server IP" in line:
            section = "listen"
            continue
        elif line.strip().startswith("Index") and "Remote IP" in line:
            section = "sessions"
            continue
        if line.strip().startswith("-----"):
            continue
        if section in ("listen", "sessions"):
            cols = line.split()
            if section == "listen" and len(cols) >= 3 and cols[0].isdigit():
                listen.append({"ip": cols[1], "port": cols[2]})
            elif section == "sessions" and len(cols) >= 6 and cols[0].isdigit():
                sessions.append({"local": f"{cols[1]}:{cols[2]}", "remote_ip": cols[3], "remote_port": cols[4], "state": cols[5]})
            continue
        if section == "wl" and "cert sn" in line:
            whitelist.append(line.split()[-1])
            continue
        m = _KV.match(line)
        if not m:
            continue
        # qsadmin écrit « Clé:      : valeur » : on retire le second « : ».
        key, val = m.group(1).strip(), m.group(2).lstrip(": ").strip()
        if section == "ca":
            ca[key] = val
        elif section == "cert":
            cert[key] = val
        elif section == "wl" and key == "White List Enabled":
            out["whitelist_enabled"] = val == "YES"
    out.update({
        "ca": {"status": ca.get("Status"), "cn": ca.get("commonName"), "fingerprint": ca.get("CA Fingerprint"),
               "validity": ca.get("Validity period"), "algorithm": ca.get("Private key algorithm")},
        "cert": {"name": cert.get("Cert name"), "state": cert.get("State"), "expires": cert.get("Expiration Time")},
        "whitelist": whitelist,
        "listen": listen,
        "sessions": sessions,
    })
    return out


def _quorum_edge(bay, quorum):
    """Liaison baie ↔ quorum : vue de la baie (QuorumServer + liens par
    contrôleur) recoupée avec les sessions vues côté quorum."""
    if not bay["reachable"]:
        return {"status": UNKNOWN, "summary": "baie injoignable"}
    qs = bay.get("quorum_server")
    if qs is None:
        return {"status": UNKNOWN, "summary": "aucun quorum server configuré sur la baie"}
    links = [{
        "controller": (l.get("LOCALCONTROLLERNAME") or "").lstrip("0"),
        "port": l.get("LOCALPORTNAME"),
        "status": LINK_STATUS.get(l.get("RUNNINGSTATUS"), l.get("RUNNINGSTATUS")),
        "up": l.get("RUNNINGSTATUS") == "10",
    } for l in bay["quorum_links"]]
    sessions = [s for s in quorum.get("sessions", []) if s["remote_ip"] in bay.get("mgmt_ips", [])]
    up = sum(1 for l in links if l["up"])
    online = qs.get("RUNNINGSTATUS") == "27"
    status = NORMAL if online and links and up == len(links) else ABNORMAL
    summary = f"{QS_STATUS.get(qs.get('RUNNINGSTATUS'), qs.get('RUNNINGSTATUS'))}, {up}/{len(links)} lien(s) up"
    if quorum.get("reachable"):
        summary += f", {sum(1 for s in sessions if s['state'] == 'Established')} session(s) côté quorum"
    return {"status": status, "summary": summary, "quorum_server": {"id": qs.get("ID"), "name": qs.get("NAME"),
            "status": QS_STATUS.get(qs.get("RUNNINGSTATUS"), qs.get("RUNNINGSTATUS")),
            "address": f"{qs.get('SERVERIPA')}:{qs.get('SERVERPORTA')}"}, "links": links, "sessions": sessions}


def _replication_edge(local, remote):
    """Liaison baie ↔ baie : remote device de chaque côté (ESN de l'autre)."""
    sides = []
    for a, b in ((local, remote), (remote, local)):
        if not a["reachable"] or not b.get("esn"):
            sides.append(None)
            continue
        rd = next((r for r in a["remote_devices"] if r.get("SN") == b["esn"]), None)
        sides.append(rd)
    if not local["reachable"] and not remote["reachable"]:
        return {"status": UNKNOWN, "summary": "baies injoignables"}
    if all(s is None for s in sides):
        return {"status": UNKNOWN, "summary": "aucun remote device entre les deux baies"}
    ok = all(s is not None and s.get("RUNNINGSTATUS") == "10" and s.get("HEALTHSTATUS") == "1" for s in sides)
    details = []
    for side, rd in zip(("local", "remote"), sides):
        if rd is not None:
            details.append({"side": side, "id": rd.get("ID"), "name": rd.get("NAME"), "esn": rd.get("SN"),
                            "status": LINK_STATUS.get(rd.get("RUNNINGSTATUS"), rd.get("RUNNINGSTATUS")),
                            "health_ok": rd.get("HEALTHSTATUS") == "1", "links": rd.get("LINKNUM"),
                            "ip_links": rd.get("IPLINKNUM"), "fc_links": rd.get("FCLINKNUM")})
    links = sides[0].get("LINKNUM") if sides[0] else "?"
    return {"status": NORMAL if ok else ABNORMAL,
            "summary": f"remote device {'OK' if ok else 'dégradé ou absent d’un côté'}, {links} lien(s) de réplication",
            "remote_devices": details}


def _node(bay):
    keys = ("label", "ip", "esn", "name", "model", "version", "mgmt_ips", "pairs", "consistency_groups", "error")
    node = {k: bay.get(k) for k in keys}
    node["status"] = UNKNOWN if not bay["reachable"] else (NORMAL if bay.get("health_ok") else ABNORMAL)
    return node


def topology(local_bay, remote_bay, quorum_ip, quorum_cfg=None):
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_local = pool.submit(_read_bay, local_bay, quorum_ip)
        f_remote = pool.submit(_read_bay, remote_bay, quorum_ip)
        f_quorum = pool.submit(_read_quorum, quorum_cfg)
        local, remote, quorum = f_local.result(), f_remote.result(), f_quorum.result()

    domain = None
    if local["reachable"] and remote.get("esn"):
        d = next((d for d in local["domains"] if remote["esn"] in (d.get("REMOTEDEVICES") or "")), None)
        if d:
            try:
                peers = json.loads(d.get("REMOTEDEVICES") or "[]")
            except ValueError:
                peers = []
            domain = {"id": d.get("ID"), "name": d.get("NAME"), "description": d.get("DESCRIPTION"),
                      "status_code": d.get("RUNNINGSTATUS"),
                      "status": DOMAIN_STATUS.get(d.get("RUNNINGSTATUS"), d.get("RUNNINGSTATUS")),
                      "quorum_mode": QUORUM_MODE.get(d.get("CPTYPE"), d.get("CPTYPE")),
                      "quorum_name": d.get("CPSNAME"), "peers": peers,
                      "on_remote": any(x.get("ID") == d.get("ID") for x in remote.get("domains", []))}

    edges = {
        "replication": _replication_edge(local, remote),
        "quorum_local": _quorum_edge(local, quorum),
        "quorum_remote": _quorum_edge(remote, quorum),
    }

    qs_name = (local.get("quorum_server") or remote.get("quorum_server") or {}).get("NAME")
    if not quorum.get("reachable"):
        q_status = UNKNOWN
    elif quorum.get("state") == "running" and quorum.get("health") in (None, "healthy") and quorum.get("cert", {}).get("state") == "Valid":
        q_status = NORMAL
    else:
        q_status = ABNORMAL
    quorum_node = {**quorum, "name": qs_name, "ip": quorum_ip, "status": q_status}

    return {"domain": domain, "local": _node(local), "remote": _node(remote), "quorum": quorum_node, "edges": edges}
