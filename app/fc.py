"""Ports FC d'une baie : WWPN cibles à transmettre à l'équipe SAN, état des
liens. Le portail ne configure pas la fabric (zoning à la charge du client) ;
il lit seulement ce que la baie voit (cf `fc_port`, doc REST 3.3).

Relevé sur la Dorado du lab (2026-11-05) : RUNNINGSTATUS 10 = link up,
11 = link down ; RUNSPEED en Mbit/s, -1 sans lien ; MAXSPEED en Mbit/s.
"""

FC_LINK_UP = "10"


def format_wwpn(wwn):
    """2008c40d964ca40f -> 20:08:c4:0d:96:4c:a4:0f (forme attendue côté SAN)."""
    raw = (wwn or "").replace(":", "").lower()
    return ":".join(raw[i:i + 2] for i in range(0, len(raw), 2)) if len(raw) == 16 else (wwn or "")


def _gbps(value):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    return v // 1000 if v > 0 else None


def ports(api):
    """[{location, controller, wwpn, up, speed, max_speed, initiators}] triés."""
    out = []
    for p in api.get_fc_ports() or []:
        loc = p.get("LOCATION") or ""
        parts = loc.split(".")
        out.append({
            "location": loc,
            "controller": parts[1] if len(parts) > 1 else "",
            "wwpn": format_wwpn(p.get("WWN")),
            "up": p.get("RUNNINGSTATUS") == FC_LINK_UP,
            "speed": _gbps(p.get("RUNSPEED")),
            "max_speed": _gbps(p.get("MAXSPEED")),
            "initiators": int(p.get("numberOfInitiators") or 0),
        })
    out.sort(key=lambda p: p["location"])
    return out


def describe(port):
    state = f"up {port['speed']} Gb/s" if port["up"] and port["speed"] else ("up" if port["up"] else "down")
    return f"{port['location']} · {port['wwpn']} · {state}"
