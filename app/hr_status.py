"""État HyperReplication en lecture seule (page /hyperreplication) : remote
device vu des deux côtés, paires de réplication et groupes de cohérence.
"""

from concurrent.futures import ThreadPoolExecutor

from app.dorado_api import DoradoAPI
from app.luns import REP_STATUS

LINK_UP = "10"


def _read(bay):
    out = {"ip": bay["ip"], "label": bay.get("label") or bay["ip"], "reachable": False}
    try:
        with DoradoAPI(bay["ip"], bay["user"], bay["password"]) as api:
            system = api.get_system_info()
            out.update(
                reachable=True, esn=system.get("ID"), name=system.get("NAME"),
                remote_devices=api.get_remote_devices() or [],
                pairs=api.get_replication_pairs(),
                cgs=api.get_replication_cgs(),
                rep_lifs=[l.get("NAME") for l in api.get_lifs() or [] if l.get("ROLE") == "4"],
            )
    except Exception as e:  # baie injoignable : afficher le reste quand même
        out["error"] = str(e)
    return out


def _remote_device(side, peer_esn):
    if not side["reachable"] or not peer_esn:
        return None
    rd = next((r for r in side["remote_devices"] if r.get("SN") == peer_esn), None)
    if not rd:
        return None
    return {"id": rd.get("ID"), "name": rd.get("NAME"), "links": int(rd.get("LINKNUM") or 0),
            "link_up": rd.get("RUNNINGSTATUS") == LINK_UP, "healthy": rd.get("HEALTHSTATUS") == "1"}


def _pair(p):
    sync = p.get("REPLICATIONMODEL") == DoradoAPI.REPLICATION_SYNC
    return {"id": p.get("ID"), "local": p.get("LOCALRESNAME"), "remote": p.get("REMOTERESNAME"),
            "mode": "sync" if sync else "async",
            "period_s": int(p["TIMINGVAL"]) if not sync and str(p.get("TIMINGVAL") or "").isdigit() else None,
            "status": REP_STATUS.get(p.get("RUNNINGSTATUS"), p.get("RUNNINGSTATUS")),
            "normal": p.get("RUNNINGSTATUS") == "1",
            "primary": str(p.get("ISPRIMARY")).lower() == "true",
            "cg": p.get("CGNAME") if str(p.get("ISINCG")).lower() == "true" else "",
            "secondary_access": {"1": "accès refusé", "2": "lecture seule", "3": "lecture/écriture"}.get(p.get("SECRESACCESS"), "")}


def status(primary_bay, secondary_bay):
    with ThreadPoolExecutor(max_workers=2) as pool:
        prim, sec = pool.map(_read, [primary_bay, secondary_bay])
    rd_p = _remote_device(prim, sec.get("esn"))
    rd_s = _remote_device(sec, prim.get("esn"))
    link_ok = bool(rd_p and rd_s and rd_p["link_up"] and rd_s["link_up"] and rd_p["healthy"])
    # Paires vues depuis la primaire, limitées à celles vers la secondaire.
    pairs = [_pair(p) for p in prim.get("pairs", []) if p.get("REMOTEDEVICESN") in (None, "", sec.get("esn"))]
    cgs = [{"id": c.get("ID"), "name": c.get("NAME"),
            "mode": "sync" if c.get("REPLICATIONMODEL") == DoradoAPI.REPLICATION_SYNC else "async",
            "period_s": int(c["TIMINGVALINSEC"]) if str(c.get("TIMINGVALINSEC") or "").isdigit() else None,
            "status": REP_STATUS.get(c.get("RUNNINGSTATUS"), c.get("RUNNINGSTATUS")),
            "normal": c.get("RUNNINGSTATUS") == "1",
            "pairs": sum(1 for p in pairs if p["cg"] == c.get("NAME"))} for c in prim.get("cgs", [])]

    def side(s, rd):
        return {"ip": s["ip"], "label": s["label"], "reachable": s["reachable"], "error": s.get("error"),
                "esn": s.get("esn"), "name": s.get("name"), "rep_lifs": s.get("rep_lifs", []), "remote_device": rd}

    return {
        "primary": side(prim, rd_p), "secondary": side(sec, rd_s),
        "link": "unknown" if not (prim["reachable"] and sec["reachable"]) else ("normal" if link_ok else "abnormal"),
        "pairs": pairs, "cgs": cgs,
    }
