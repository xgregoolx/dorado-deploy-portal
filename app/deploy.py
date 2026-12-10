"""Déroulé guidé de déploiement (lot 2) : enchaîne, pour le projet en cours,
les étapes listées par `preflight.build_plan` et s'arrête :
- aux actions physiques ou manuelles (étape « en attente » : l'intégrateur
  agit puis clique sur Continuer) ;
- à la première erreur (Réessayer ou Ignorer).

L'état est écrit sur disque à chaque changement (backups/deploy/state.json) :
après un redémarrage du portail, le déroulé reprend à l'étape où il était.
Chaque étape lit l'état réel avant d'agir (pool présent, licence active,
LIF existantes...) : la relancer ne refait pas ce qui est fait.

Identification des baies sorties d'usine (même IP 192.168.128.101 pour les
deux) : scan ARP, épinglage de chaque MAC trouvée (`ip neigh`), lecture de
l'ESN, comparaison avec l'ESN de la licence déposée pour la baie. Le scan et
l'épinglage passent par app/net_helper.py lancé avec `sudo -n` (seule partie
qui demande root). NON TESTÉ avec deux baies d'usine réelles.
"""

import json
import os
import socket
import subprocess
import sys
import threading
from contextlib import ExitStack
from datetime import datetime

from app import base_config, fc as fc_mod, hosts as hosts_mod, hypermetro, inspection, install_report, luns as luns_mod, preflight, project_files
from app.bays import BayRegistry
from app.dorado_api import DoradoAPI, DoradoAPIError
from app.ip_pool import IPPoolError, IPPoolRegistry
from app.project import (FACTORY_IP, active_switches, bay_network, bay_subnets, ip_service_roles, pair_index,
                         replication_over_ip, subnet_for_ip, switch_pairs)
from app.quorum_host import QuorumHostError
from app.switch_api import SwitchAPI, SwitchAPIError
from app.switch_console import ConsoleError, SwitchConsole, serial_devices
from app.switches import SwitchRegistry
from app.vlans import VlanCatalog

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(PROJECT_ROOT, "backups", "deploy", "state.json")
SWITCHES_FILE = os.path.join(PROJECT_ROOT, "backups", "switches.json")
VLANS_FILE = os.path.join(PROJECT_ROOT, "backups", "vlans.json")
MLAG_PRIORITY = {"sw1": 150, "sw2": 120, "sw3": 150, "sw4": 120}  # 1er de chaque paire maître (validé en lab)
PEER_LINK_TRUNK = 0
# Lien inter-salles (deux paires M-LAG dos à dos) : Eth-Trunk et identifiant
# M-LAG identiques sur les quatre switchs.
INTERLINK_TRUNK = 10
INTERLINK_MLAG_ID = 10
HELPER = [sys.executable, os.path.join(PROJECT_ROOT, "app", "net_helper.py")]
SUDOERS_LINE = f"{os.environ.get('USER', '<utilisateur>')} ALL=(root) NOPASSWD: {HELPER[0]} {HELPER[1]} *"
SERVICE_ROLES = ("iscsi", "nfs", "cifs", "nfs+cifs")



# Changement d'IP du contrôleur de la session : la réponse ne revient jamais.
SESSION_CUT_TIMEOUT = 20


def _auto_ip(pools, role, owner, note):
    """IP prise dans la plage ; réseau en adresses imposées : demande de la saisir."""
    try:
        return pools.allocate(role, owner=owner, note=note)
    except IPPoolError as e:
        raise StepFailed(f"{e} (page Projet), puis Réessayer")


def _reserve_fixed(pools, ip, owner, label, note):
    """Réserve pour `owner` une IP de management saisie dans le projet ; libère
    l'IP qu'il avait reçue auparavant si elle est différente."""
    if ip not in pools.addresses("management"):
        raise StepFailed(f"IP de {label} ({ip}) hors de la plage de management du projet (ou égale à la passerelle)")
    holder = pools.owner_of(ip)
    if holder not in (None, owner):
        raise StepFailed(f"IP de {label} ({ip}) déjà attribuée à {holder}")
    for a in pools.allocations("management"):
        if a["owner"] == owner and a["ip"] != ip:
            pools.release(a["ip"])
    pools.reserve(ip, "management", owner, note=note)
    return ip

class StepFailed(Exception):
    pass


class Gate(Exception):
    """Étape en attente d'une action de l'intégrateur."""

    def __init__(self, text, link=None, fields=None):
        super().__init__(text)
        self.payload = {"text": text, "link": link, "fields": fields or []}


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _port_open(ip, port=8088, timeout=5):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


# ----------------------------------------------------------------------
# Utilitaire privilégié (ARP / ip neigh)
# ----------------------------------------------------------------------
def helper(*args, timeout=30):
    try:
        res = subprocess.run(["sudo", "-n", *HELPER, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise StepFailed(f"Utilitaire réseau : {e}")
    try:
        out = json.loads(res.stdout.strip().splitlines()[-1]) if res.stdout.strip() else {}
    except ValueError:
        out = {}
    if res.returncode != 0 or "error" in out:
        msg = out.get("error") or res.stderr.strip() or f"code {res.returncode}"
        if "password is required" in msg or "a password is required" in msg or "sudo:" in msg:
            msg = f"sudo refusé ({msg}). Règle à ajouter (sudo visudo -f /etc/sudoers.d/dorado-portal) : {SUDOERS_LINE}"
        raise StepFailed(f"Utilitaire réseau : {msg}")
    return out


def helper_ready():
    try:
        return bool(helper("check", timeout=10).get("ok"))
    except StepFailed:
        return False


def route_iface(ip):
    try:
        out = subprocess.run(["ip", "-j", "route", "get", ip], capture_output=True, text=True, timeout=5).stdout
        return json.loads(out)[0]["dev"]
    except (OSError, ValueError, IndexError, KeyError, subprocess.TimeoutExpired):
        raise StepFailed(f"Aucune route vers {ip} : poser une IP en 192.168.0.0/16 sur l'interface reliée aux baies")


# ----------------------------------------------------------------------
# Déroulé
# ----------------------------------------------------------------------
class Deployment:
    def __init__(self, project, state=None):
        self.project = project
        self.inputs = {}       # saisies des étapes (mots de passe) : en mémoire seulement
        self.confirmed = set()  # étapes dont l'intégrateur a cliqué sur Continuer
        self._lock = threading.Lock()
        self._thread = None
        self._cancel = threading.Event()
        if state:
            self.state = state
        else:
            data = project.load()
            plan = preflight.build_plan(data, project.active_bays(data))
            self.state = {"started_at": _now(), "finished_at": None, "status": "running", "current": 0,
                          "steps": [{**s, "status": "pending", "message": "", "log": [], "gate": None,
                                     "substeps": None} for s in plan]}

    # -- état ----------------------------------------------------------
    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def public(self):
        return {**self.state, "running": self.running}

    def save(self):
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2, ensure_ascii=False)
        os.replace(tmp, STATE_FILE)

    def log(self, step, msg):
        step["log"].append(f"{datetime.now().strftime('%H:%M:%S')} {msg}")
        self.save()

    def _sleep(self, seconds):
        if self._cancel.wait(seconds):
            raise StepFailed("Arrêté par l'opérateur")

    # -- pilotage -------------------------------------------------------
    def _start_thread(self):
        if self.running:
            raise RuntimeError("Le déploiement est déjà en cours")
        self._cancel.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def start(self):
        self.save()
        self._start_thread()

    def _current(self):
        i = self.state["current"]
        return self.state["steps"][i] if i < len(self.state["steps"]) else None

    def resume(self, inputs=None):
        """Continuer (étape en attente) ou Réessayer (étape en erreur)."""
        with self._lock:
            step = self._current()
            if step is None:
                raise RuntimeError("Déroulé terminé")
            if step["status"] == "waiting":
                self.confirmed.add(step["id"])
            self.inputs.update({k: v for k, v in (inputs or {}).items() if v})
            self._start_thread()

    def skip(self):
        with self._lock:
            if self.running:
                raise RuntimeError("Attendre la fin de l'étape en cours")
            step = self._current()
            if step is None:
                raise RuntimeError("Déroulé terminé")
            step.update(status="skipped", gate=None, message=step["message"] or "ignorée par l'intégrateur")
            self.state["current"] += 1
            self._start_thread()

    def stop(self):
        self._cancel.set()

    def _run(self):
        steps = self.state["steps"]
        self.state["status"] = "running"
        while self.state["current"] < len(steps):
            step = steps[self.state["current"]]
            step.update(status="running", gate=None)
            self.save()
            try:
                step["message"] = self._handler(step)() or ""
                step["status"] = "ok"
                self.state["current"] += 1
            except Gate as g:
                step.update(status="waiting", gate=g.payload, message="")
                self.state["status"] = "waiting"
                break
            except (StepFailed, DoradoAPIError, QuorumHostError, IPPoolError, SwitchAPIError, ConsoleError,
                    OSError, ValueError) as e:
                step.update(status="error", message=str(e))
                self.state["status"] = "error"
                break
            except Exception as e:  # le thread ne doit jamais mourir sans trace
                step.update(status="error", message=f"{type(e).__name__}: {e}")
                self.state["status"] = "error"
                break
            finally:
                self.confirmed.discard(step["id"])
                self.save()
            if self._cancel.is_set():
                self.state["status"] = "stopped"
                break
        else:
            self.state.update(status="done", finished_at=_now())
        self.save()

    def _handler(self, step):
        sid = step["id"]
        if sid == "net.mlag":
            return lambda: self.step_mlag(step, ("sw1", "sw2"))
        if sid == "net.mlag2":
            return lambda: self.step_mlag(step, ("sw3", "sw4"))
        if sid == "net.interlink":
            return lambda: self.step_interlink(step)
        if sid == "net.ports":
            return lambda: self.step_port_vlans(step)
        if sid.startswith("net."):
            return lambda: self.step_switch(step, sid.split(".", 1)[1])
        if "." in sid:
            bay_id, what = sid.split(".", 1)
            return lambda: getattr(self, f"step_bay_{what}")(step, bay_id)
        return lambda: getattr(self, f"step_{sid}")(step)

    # -- aides projet ----------------------------------------------------
    def _data(self):
        return self.project.load()

    def _bay(self, bay_id):
        return next(b for b in self.project.active_bays(self._data()) if b["id"] == bay_id)

    def _set_bay_ip(self, bay_id, ip):
        data = self._data()
        for b in data["bays"]:
            if b["id"] == bay_id:
                b["ip"] = ip
        self.project._write(data)
        self.project._sync_bays(data)

    # -- réseau : switchs Huawei -----------------------------------------
    def _ctx(self):
        return self.state.setdefault("context", {})

    def _reserve_project_ips(self, pools):
        """Réserve d'avance toutes les IP de management imposées dans le projet
        (switchs, contrôleurs) : une attribution automatique ne peut pas les
        prendre avant que leur équipement passe dans le déroulé. Une IP en
        conflit est laissée : l'étape de son équipement le signalera."""
        data = self._data()
        wanted = [(b[f"mgmt_ip_{c}"], f"{b['id']}:ctrl{c.upper()}/MGMT") for b in self.project.active_bays(data)
                  for c in ("a", "b", "c", "d") if b.get(f"mgmt_ip_{c}")]
        if data.get("network") == "huawei":
            wanted += [(data["network_params"][f"{sw}_ip"], f"{sw}:MEth0/0/0") for sw in active_switches(data)
                       if data["network_params"].get(f"{sw}_ip")]
        addresses = set(pools.addresses("management"))
        for ip, owner in wanted:
            if ip in addresses and pools.owner_of(ip) is None:
                pools.reserve(ip, "management", owner, note="IP saisie dans le projet")

    def _switch_target(self, sw_id):
        """IP de management (MEth0/0/0) du switch dans le pool de management, masque, nom."""
        pools = IPPoolRegistry(self.project.pool_file)
        mask = (pools.summary().get("management") or {}).get("netmask")
        if not mask:
            raise StepFailed("Masque de management inconnu : déclarer la plage de management en CIDR")
        self._reserve_project_ips(pools)
        owner = f"{sw_id}:MEth0/0/0"
        mine = [a for a in pools.allocations("management") if a["owner"] == owner]
        fixed = self._data()["network_params"].get(f"{sw_id}_ip")
        if fixed:
            # IP posée à la main sur le switch (projet) : réservée telle quelle.
            ip = _reserve_fixed(pools, fixed, owner, sw_id.upper(), "switch (IP saisie dans le projet)")
        else:
            ip = mine[0]["ip"] if mine else _auto_ip(pools, "management", owner, "switch (déploiement)")
        # Nom du switch : site de la baie de sa salle (paire 1 -> baie 1, paire 2 -> baie 2).
        bays = self.project.active_bays(self._data())
        bay = bays[min(pair_index(sw_id), len(bays) - 1)]
        site = "".join(c for c in (bay.get("site") or "") if c.isalnum() or c in "-_")
        return ip, mask, (f"{site}_" if site else "") + sw_id.upper()

    def _register_switch(self, sw_id, ip):
        np = self._data()["network_params"]
        registry = SwitchRegistry(SWITCHES_FILE)
        switches = registry.load()
        switches[sw_id] = {"label": f"{sw_id.upper()} ({ip})", "host": ip, "user": np["user"],
                           "password": np["password"], "port": 22}
        registry._save(switches)

    def _switch_api(self, sw_id):
        sw = SwitchRegistry(SWITCHES_FILE).get(sw_id)
        return SwitchAPI(sw["host"], sw["user"], sw["password"], port=sw.get("port", 22))

    def _netconf_ok(self, ip, user, password):
        if not _port_open(ip, 22, timeout=3):
            return None
        try:
            with SwitchAPI(ip, user, password) as api:
                return api.get_system_info()
        except SwitchAPIError:
            return None

    def step_switch(self, step, sw_id):
        np = self._data()["network_params"]
        ip, mask, sysname = self._switch_target(sw_id)
        two = len(switch_pairs(self._data())) > 1
        n = ("1er" if sw_id in ("sw1", "sw3") else "2e") + (f" switch de la salle {pair_index(sw_id) + 1}" if two else " switch")
        info = self._netconf_ok(ip, np["user"], np["password"])
        if info:
            self.log(step, f"{sw_id.upper()} déjà joignable en NETCONF sur {ip} : amorçage console inutile")
        else:
            if step["id"] not in self.confirmed:
                raise Gate(f"Brancher le câble console sur le {n} ({sw_id.upper()}, port CONSOLE, adaptateur USB-série du poste) "
                           "et son port de management MEth0/0/0 sur le réseau de management, puis cliquer sur Continuer.")
            devices = serial_devices()
            if not devices:
                raise Gate("Aucun adaptateur USB-série détecté sur le poste : le brancher, puis Continuer.")
            with SwitchConsole(devices[0], np["password"], np["user"], log=lambda m: self.log(step, m)) as con:
                con.login()
                esn = con.esn()
                self.log(step, f"console {devices[0]} : switch ESN {esn or 'inconnu'}")
                seen = self._ctx().setdefault("switch_esn", {})
                other = next((k for k, v in seen.items() if k != sw_id and v and v == esn), None)
                if other:
                    raise Gate(f"La console est toujours sur {other.upper()} (ESN {esn}) : la brancher sur le {n} ({sw_id.upper()}), "
                               "puis Continuer.")
                seen[sw_id] = esn
                con.bootstrap(sysname, np["user"], np["password"], ip, mask)
            for _ in range(12):
                info = self._netconf_ok(ip, np["user"], np["password"])
                if info:
                    break
                self._sleep(5)
            else:
                raise StepFailed(f"{sysname} configuré mais injoignable en NETCONF sur {ip} : vérifier le câble "
                                 "MEth0/0/0 et la route du poste vers le réseau de management, puis Réessayer")
        self._register_switch(sw_id, ip)
        vlans = VlanCatalog(VLANS_FILE).list()
        created = []
        with self._switch_api(sw_id) as api:
            present = {int(v["id"]) for v in api.get_vlans() if str(v.get("id", "")).isdigit()}
            for v in vlans:
                if int(v["vid"]) not in present:
                    api.create_vlan(v["vid"], v.get("name") or None)
                    created.append(str(v["vid"]))
        if created:
            self.log(step, f"VLAN créés : {', '.join(created)}")
        model = (info or {}).get("model") or ""
        return f"{sysname} {model} · {ip} · " + (f"VLAN {', '.join(created)} créés" if created else f"{len(vlans)} VLAN présents")

    def step_mlag(self, step, pair):
        np = self._data()["network_params"]
        first, second = pair
        ports = [p for p in np["peer_link2" if first == "sw3" else "peer_link"].split(",") if p]
        ips = {sw: SwitchRegistry(SWITCHES_FILE).get(sw)["host"] for sw in pair}
        for sw, other in ((first, second), (second, first)):
            with self._switch_api(sw) as api:
                state = api.get_mlag()
                has_group = any(g.get("group_id") == "1" for g in state["dfs_groups"])
                has_trunk = any(t["name"] == f"Eth-Trunk{PEER_LINK_TRUNK}" for t in state["eth_trunks"])
                if not has_group:
                    self.log(step, f"{sw.upper()} : DFS-group 1, priorité {MLAG_PRIORITY[sw]}, dual-active {ips[sw]} -> {ips[other]}")
                    api.create_dfs_group(1, priority=MLAG_PRIORITY[sw],
                                         dual_active=[f"dual-active detection source ip {ips[sw]} peer {ips[other]}"])
                if not has_trunk:
                    self.log(step, f"{sw.upper()} : peer-link Eth-Trunk {PEER_LINK_TRUNK} sur {', '.join(ports)}")
                    api.create_peer_link(PEER_LINK_TRUNK, ports, mode=None)
                if has_group and has_trunk:
                    self.log(step, f"{sw.upper()} : M-LAG déjà configuré")
        # Le cœur M-LAG met jusqu'à ~1 min à s'appairer.
        out = ""
        for _ in range(18):
            with self._switch_api(first) as api:
                out = api.cli(["display dfs-group 1 m-lag"], enter_system_view=False)
            if "Heart beat state" in out and "OK" in out.split("Heart beat state", 1)[1][:40]:
                return f"M-LAG {first.upper()}/{second.upper()} opérationnel (heartbeat OK, {first.upper()} maître)"
            self._sleep(10)
        tail = " ".join(l.strip() for l in out.splitlines() if "state" in l.lower())[:300]
        raise StepFailed(f"M-LAG configuré mais pas appairé ({tail or 'pas de réponse'}) : vérifier les câbles du "
                         "peer-link et les firmwares (identiques sur les deux switchs), puis Réessayer")

    def project_vlans(self):
        """VLAN de stockage du projet : catalogue + VLAN des réseaux de chaque baie
        (service, réplication, 2e sous-réseau)."""
        data = self._data()
        roles = ip_service_roles(data) + (["replication"] if replication_over_ip(data) else [])
        vids = {int(v["vid"]) for v in VlanCatalog(VLANS_FILE).list()}
        for b in self.project.active_bays(data):
            for r in roles:
                vids |= {int(s["vlan"]) for s in bay_subnets(data, b, r) if s.get("vlan")}
        return sorted(vids)

    def step_interlink(self, step):
        """Lien inter-salles : Eth-Trunk M-LAG dos à dos entre les deux paires,
        en trunk sur tous les VLAN de stockage (hosts et réplication des deux
        salles). Même Eth-Trunk et même identifiant M-LAG sur les quatre switchs."""
        np = self._data()["network_params"]
        ports = [p for p in np["interlink"].split(",") if p]
        if not ports:
            raise StepFailed("Ports du lien inter-salles non saisis (section Switchs du projet)")
        vids = self.project_vlans()
        if not vids:
            raise StepFailed("Aucun VLAN de stockage déclaré : rien à faire passer entre les salles")
        trunk = f"Eth-Trunk{INTERLINK_TRUNK}"
        for sw in active_switches(self._data()):
            with self._switch_api(sw) as api:
                present = {str(v.get("id")) for v in api.get_vlans()}
                for vid in vids:
                    if str(vid) not in present:
                        api.create_vlan(vid, None)
                        self.log(step, f"{sw.upper()} : VLAN {vid} créé")
                exists = any(t["name"] == trunk for t in api.get_mlag()["eth_trunks"])
                if not exists:
                    self.log(step, f"{sw.upper()} : {trunk} (M-LAG {INTERLINK_MLAG_ID}) sur {', '.join(ports)}")
                    api.create_mlag_member(INTERLINK_TRUNK, INTERLINK_MLAG_ID, ports)
                api.set_trunk_vlans(INTERLINK_TRUNK, vids)
                self.log(step, f"{sw.upper()} : {trunk} en trunk, VLAN {', '.join(map(str, vids))}")
        # LACP : le trunk ne monte qu'une fois les deux salles configurées et câblées.
        down = []
        for _ in range(12):
            down = []
            for sw in active_switches(self._data()):
                with self._switch_api(sw) as api:
                    if api.eth_trunk_up_ports(INTERLINK_TRUNK) == 0:
                        down.append(sw.upper())
            if not down:
                return f"lien inter-salles {trunk} actif sur les quatre switchs · VLAN {', '.join(map(str, vids))}"
            self._sleep(10)
        raise StepFailed(f"{trunk} configuré mais sans port actif sur {', '.join(down)} : vérifier le câblage "
                         f"inter-salles ({', '.join(ports)} sur chaque switch) et les optiques, puis Réessayer")

    # -- réseau : VLAN des ports Dorado ----------------------------------
    def port_vlan_plan(self):
        """Câblage constaté (table MAC des switchs) et VLAN voulu par port.
        Retourne (liens avec VLAN, ports Dorado attendus mais non vus)."""
        data = self._data()
        roles = ip_service_roles(data) + (["replication"] if replication_over_ip(data) else [])
        vlan_of = {}  # (id baie, rôle) -> VLAN : une baie peut avoir ses propres réseaux
        for b in self.project.active_bays(data):
            v = {r: int(bay_network(data, b, r)["vlan"]) for r in roles if bay_network(data, b, r)["vlan"]}
            if "nfs+cifs" not in v and ("nfs" in v or "cifs" in v):
                v["nfs+cifs"] = v.get("nfs") or v["cifs"]
            vlan_of.update({(b["id"], r): vid for r, vid in v.items()})
        bays = []
        for b in self.project.active_bays(data):
            with self._api(b["id"]) as api:
                lifs = api.get_lifs() or []
                ports = api.get_eth_ports() or []
            from app.hardware_layout import _service_role_label
            role_of = {l.get("HOMEPORTNAME"): (_service_role_label(l), l.get("IPV4ADDR")) for l in lifs}
            bays.append({"id": b["id"], "code": b["code"], "ports": [
                {"location": p.get("LOCATION"), "mac": p.get("MACADDRESS"),
                 "role": role_of.get(p.get("LOCATION"), (None, None))[0], "ip": role_of.get(p.get("LOCATION"), (None, None))[1]}
                for p in ports]})
        switches = []
        for sw_id in SwitchRegistry(SWITCHES_FILE).load():
            with self._switch_api(sw_id) as api:
                switches.append({"id": sw_id, "system": {}, "mac_table": api.get_mac_table(),
                                 "mlag": {"peer_link_ports": api.get_mlag().get("peer_link_ports", [])}})
        def vlan(link):
            # 2e sous-réseau (FT2) : son VLAN, d'après l'IP de la LIF du port.
            if link["role"] in roles and link.get("ip"):
                bay = next(b for b in self.project.active_bays(data) if b["id"] == link["bay"])
                sub = subnet_for_ip(bay_subnets(data, bay, link["role"]), link["ip"])
                if sub and sub["ft"] != 1:
                    return int(sub["vlan"]) if sub["vlan"] else None
            return vlan_of.get((link["bay"], link["role"]))

        links = [dict(l, vlan=vlan(l)) for l in install_report._links(bays, switches)]
        seen = {(l["bay"], l["bay_port"]) for l in links}
        unseen = [f"{b['code']} {p['location']}" for b in bays for p in b["ports"]
                  if (b["id"], p["role"]) in vlan_of and (b["id"], p["location"]) not in seen]
        return links, unseen

    def step_port_vlans(self, step):
        links, unseen = self.port_vlan_plan()
        todo = [l for l in links if l["vlan"]]
        if unseen and step["id"] not in self.confirmed:
            raise Gate("Ports Dorado non vus sur les switchs (pas encore de trafic, câble ou lien down) : "
                       f"{', '.join(unseen)}. Vérifier le câblage puis Continuer (les tables sont relues), "
                       "ou Ignorer pour les affecter plus tard dans l'onglet Switchs.",
                       link={"label": "Ouvrir l'onglet Switchs", "href": "/switch"})
        by_switch = {}
        for l in todo:
            by_switch.setdefault(l["switch"], []).append(l)
        for sw_id, ls in by_switch.items():
            with self._switch_api(sw_id) as api:
                present = {str(v.get("id")) for v in api.get_vlans()}
                for vid in sorted({l["vlan"] for l in ls}):
                    if str(vid) not in present:
                        name = next(l["role"] for l in ls if l["vlan"] == vid)
                        api.create_vlan(vid, name)
                        self.log(step, f"{sw_id.upper()} : VLAN {vid} créé ({name})")
                for l in ls:
                    api.set_port_access_vlan(l["switch_port"], l["vlan"])
                    self.log(step, f"{sw_id.upper()} {l['switch_port']} -> VLAN {l['vlan']} "
                                   f"({l['bay_code']} {l['bay_port']}, {l['role']})")
        msg = f"{len(todo)} port(s) affecté(s) sur {len(by_switch)} switch(s)"
        skipped = [l for l in links if not l["vlan"]]
        if skipped:
            msg += f" · {len(skipped)} sans VLAN déclaré (laissés tels quels)"
        if unseen:
            msg += f" · non vus : {', '.join(unseen)}"
        return msg

    # -- baie : identification et management -----------------------------
    def _mgmt_target(self, bay_id):
        """IP définitives de la baie dans le pool de management (A, B, plus C et D
        si saisies dans le projet), masque, passerelle."""
        pools = IPPoolRegistry(self.project.pool_file)
        mask = (pools.summary().get("management") or {}).get("netmask")
        if not mask:
            raise StepFailed("Masque de management inconnu : déclarer la plage de management en CIDR (ex. 10.0.10.128/27)")
        self._reserve_project_ips(pools)
        ips = {}
        bay = self._bay(bay_id)
        for ctrl in ("A", "B", "C", "D"):
            owner = f"{bay_id}:ctrl{ctrl}/MGMT"
            fixed = bay.get(f"mgmt_ip_{ctrl.lower()}")
            if ctrl in ("C", "D") and not fixed:
                continue  # baie à deux contrôleurs, ou C/D laissés tels quels
            if fixed:
                # IP imposée par le client (projet) : réservée telle quelle.
                ips[ctrl] = _reserve_fixed(pools, fixed, owner, f"{bay['code']} contrôleur {ctrl}",
                                           "déploiement (IP saisie dans le projet)")
                continue
            mine = [a for a in pools.allocations("management") if a["owner"] == owner]
            ips[ctrl] = mine[0]["ip"] if mine else _auto_ip(pools, "management", owner, "déploiement")
        gateway = self._data()["common"]["networks"]["management"].get("gateway") or None
        return ips, mask, gateway

    def _passwords(self, bay):
        """Mots de passe à essayer : celui de la baie, puis celui de l'autre baie du projet."""
        others = [b["password"] for b in self.project.active_bays(self._data()) if b["id"] != bay["id"]]
        return list(dict.fromkeys([bay["password"], *others]))

    def _login_factory(self, step, bay):
        """Session sur la baie actuellement épinglée sur l'IP d'usine ; initialise
        le mot de passe si la baie sort d'usine. Retourne (api connectée, mot de passe)."""
        init = DoradoAPI(FACTORY_IP, bay["user"], "").check_default_user_init()
        if str(init.get("isPasswordInitialized")).lower() == "false":
            self.log(step, f"baie sortie d'usine : initialisation du mot de passe {bay['user']}")
            first = DoradoAPI(FACTORY_IP, bay["user"], "")
            first.login_initial_password_state(bay["user"])
            first.initialize_user_pwd(bay["user"], bay["password"], old_password="")
        for pwd in self._passwords(bay):  # au plus 2 essais (verrouillage après échecs répétés)
            api = DoradoAPI(FACTORY_IP, bay["user"], pwd)
            try:
                api.login()
                return api, pwd
            except (DoradoAPIError, OSError):
                continue
        raise StepFailed(f"Connexion refusée sur {FACTORY_IP} avec les mots de passe du projet")

    def _fix_password(self, step, api, owner_bay, used):
        """La baie a été initialisée avec le mot de passe d'une autre baie du projet :
        on lui donne le sien."""
        if used == owner_bay["password"]:
            return
        try:
            api._request("put", f"user/{owner_bay['user']}",
                         json={"PASSWORD": owner_bay["password"], "OLDPASSWORD": used})
            self.log(step, f"{owner_bay['code']} : mot de passe aligné sur celui du projet")
        except DoradoAPIError as e:
            self.log(step, f"{owner_bay['code']} : mot de passe NON aligné ({e}) ; elle accepte celui de l'autre baie")

    def _align_mgmt(self, step, api, bay, ips, mask, gateway, connected):
        """Baie déjà sur une IP de management : met chaque contrôleur (A, B, et C/D
        si saisis) sur l'IP voulue par le projet. Le contrôleur par lequel le
        portail est connecté passe en dernier (son changement coupe la session).
        Retourne (contrôleurs changés, contrôleur de la session s'il a changé)."""
        ports = {}
        for ctrl in ips:
            port = api.get_management_eth_port(ctrl)
            if port is None:
                if ctrl in ("C", "D"):
                    raise StepFailed(f"IP de management saisie pour le contrôleur {ctrl}, mais {bay['code']} "
                                     f"n'a pas de port MGMT {ctrl} : vider ce champ dans le projet, puis Réessayer")
                raise StepFailed(f"Port MGMT du contrôleur {ctrl} introuvable sur {bay['code']}")
            ports[ctrl] = port.get("IPV4ADDR") or ""
        todo = [c for c in ips if ports[c] != ips[c]]
        # Vérifié avant toute modification : la baie refuse de changer l'IP d'une
        # LIF de management utilisée (liens quorum HyperMetro).
        blocked = {c: users for c in todo if (users := api.management_lif_users(c))}
        if blocked:
            detail = "; ".join(f"contrôleur {c} : {', '.join(u)}" for c, u in blocked.items())
            raise StepFailed(f"{bay['code']} : IP de management à changer ({', '.join(f'{c} {ports[c]} -> {ips[c]}' for c in todo)}) "
                             f"mais utilisée par HyperMetro ({detail}). La baie refuse le changement tant que le "
                             "serveur quorum passe par ces IP : retirer le quorum du domaine et ses liens, ou saisir "
                             "les IP actuelles dans le projet, puis Réessayer")
        session = next((c for c in todo if ports[c] == connected), None)
        changed = []
        for ctrl in [c for c in todo if c != session] + ([session] if session else []):
            self.log(step, f"contrôleur {ctrl} : {ports[ctrl] or '–'} -> {ips[ctrl]}/{mask}")
            try:
                api.set_management_ip(ctrl, ips[ctrl], mask, gateway=gateway,
                                      read_timeout=SESSION_CUT_TIMEOUT if ctrl == session else None)
            except (DoradoAPIError, OSError):
                if ctrl != session:
                    raise  # la session coupée par son propre changement est attendue
            changed.append(f"{ctrl} {ips[ctrl]}")
        return changed, session

    def _wait_mgmt(self, bay, ip):
        for _ in range(18):
            if _port_open(ip):
                return
            self._sleep(10)
        raise StepFailed(f"{bay['code']} ne répond pas sur {ip} après le changement d'IP (route vers le réseau de management ?)")

    def step_bay_identify(self, step, bay_id):
        bay = self._bay(bay_id)
        expected = (bay.get("license") or {}).get("esn")
        if not expected:
            raise StepFailed("Pas de licence déposée pour cette baie (son ESN sert à la reconnaître)")
        ips, mask, gateway = self._mgmt_target(bay_id)

        # Déjà sur son IP définitive (reprise, ou baie pré-configurée) ?
        for ip in dict.fromkeys([bay["ip"], ips["A"]]):
            if ip != FACTORY_IP and _port_open(ip):
                api = DoradoAPI(ip, bay["user"], bay["password"])
                api.login()
                changed, session = [], None
                try:
                    esn = api.get_system_info()["ID"]
                    if esn != expected:
                        raise StepFailed(f"La baie sur {ip} a l'ESN {esn}, la licence de {bay['code']} est pour {expected}")
                    changed, session = self._align_mgmt(step, api, bay, ips, mask, gateway, connected=ip)
                finally:
                    if not session:  # session coupée par le changement d'IP de son contrôleur : rien à fermer
                        try:
                            api.logout()
                        except Exception:
                            pass
                if changed:
                    # Le portail joint ensuite la baie par l'IP définitive du contrôleur A.
                    self._wait_mgmt(bay, ips["A"])
                    with DoradoAPI(ips["A"], bay["user"], bay["password"]) as api:
                        esn = api.get_system_info()["ID"]
                    self._set_bay_ip(bay_id, ips["A"])
                    return f"ESN {esn} (déjà configurée) · management aligné : {', '.join(changed)}"
                if bay["ip"] != ip:
                    self._set_bay_ip(bay_id, ip)
                return f"{ip} : ESN {esn} (déjà sur son IP de management)"

        iface = route_iface(FACTORY_IP)
        macs = helper("discover", FACTORY_IP, iface)["macs"]
        if not macs:
            raise StepFailed(f"Aucune baie ne répond sur {FACTORY_IP} via {iface} (câble, IP du poste ?)")
        self.log(step, f"ARP {FACTORY_IP} sur {iface} : {len(macs)} baie(s) ({', '.join(macs)})")
        others = {(b.get("license") or {}).get("esn"): b for b in self.project.active_bays(self._data())}
        found = []
        try:
            for mac in macs:
                helper("pin", FACTORY_IP, mac, iface)
                api, used = self._login_factory(step, bay)
                try:
                    esn = api.get_system_info()["ID"]
                    found.append(f"{mac} = {esn}")
                    owner = others.get(esn)
                    if owner:
                        self._fix_password(step, api, owner, used)
                    if esn != expected:
                        self.log(step, f"{mac} : ESN {esn}" + (f" ({owner['code']}, traitée à son tour)" if owner else " (hors projet)"))
                        continue
                    self.log(step, f"{bay['code']} reconnue : MAC {mac}, ESN {esn}")
                    for ctrl in ("C", "D"):
                        if ctrl in ips and api.get_management_eth_port(ctrl) is None:
                            raise StepFailed(f"IP de management saisie pour le contrôleur {ctrl}, mais {bay['code']} "
                                             f"n'a pas de port MGMT {ctrl} : vider ce champ dans le projet, puis Réessayer")
                    for ctrl in ("D", "C", "B", "A"):  # A en dernier : changer A coupe la session
                        if ctrl not in ips:
                            continue
                        self.log(step, f"contrôleur {ctrl} -> {ips[ctrl]}/{mask}")
                        try:
                            api.set_management_ip(ctrl, ips[ctrl], mask, gateway=gateway,
                                                  read_timeout=SESSION_CUT_TIMEOUT if ctrl == "A" else None)
                        except (DoradoAPIError, OSError):
                            if ctrl != "A":
                                raise
                    break
                finally:
                    try:
                        api.logout()
                    except Exception:
                        pass
            else:
                raise StepFailed(f"Aucune baie avec l'ESN {expected} sur {FACTORY_IP} : " + "; ".join(found))
        finally:
            helper("unpin", FACTORY_IP, iface)

        self._wait_mgmt(bay, ips["A"])
        with DoradoAPI(ips["A"], bay["user"], bay["password"]) as api:
            esn = api.get_system_info()["ID"]
        self._set_bay_ip(bay_id, ips["A"])
        return f"ESN {esn} · management " + ", ".join(f"{c} {ip}" for c, ip in ips.items())

    # -- baie : configuration de base ------------------------------------
    def _api(self, bay_id):
        b = self._bay(bay_id)
        return DoradoAPI(b["ip"], b["user"], b["password"])

    def step_bay_base(self, step, bay_id):
        bay = self._bay(bay_id)
        common = self._data()["common"]
        done = []
        with self._api(bay_id) as api:
            esn = api.get_system_info()["ID"]
            try:
                active = api.get_active_license()
            except DoradoAPIError:
                active = None
            if active:
                done.append("licence déjà active")
            else:
                lic = bay.get("license") or {}
                path = os.path.join(base_config.LICENSE_DIR, lic.get("file", ""))
                if not lic or not os.path.exists(path):
                    raise StepFailed("Fichier de licence du projet introuvable")
                base_config.check_license_file(path, esn)
                self.log(step, f"licence {lic['file']} : import et activation")
                api.import_license(path)
                done.append("licence importée")

            pools = api.get_storage_pools() or []
            pool_name, raid = common["pool_name"], common["pool_raid"]
            raid_label = base_config.RAID_LEVELS.get(raid, raid)
            if pools:
                done.append(f"pool {pools[0]['NAME']} présent")
                if pools[0]["NAME"] != pool_name:
                    self.log(step, f"pool existant {pools[0]['NAME']} conservé (le projet prévoit {pool_name})")
            else:
                self.log(step, f"création du pool {pool_name} (tous les disques, {raid_label})")
                data = api.create_storage_pool(pool_name, use_all_disks=True, raid_level=int(raid))
                task_id = (data or {}).get("taskId") if isinstance(data, dict) else None
                if task_id is not None:
                    task = api.wait_v2_task(task_id, timeout=900)
                    if task and task.get("taskStatus") != "success":
                        raise StepFailed(f"Création du pool en échec : {task.get('taskStatus')}")
                done.append(f"pool {pool_name} créé ({raid_label})")

            for label, wanted, read, write in (
                ("NTP", common["ntp"], lambda: base_config.ntp_status(api)["servers"], api.set_ntp),
                ("DNS", common["dns"], lambda: base_config.dns_status(api)["servers"], api.set_dns),
            ):
                if wanted and sorted(read()) != sorted(wanted):
                    self.log(step, f"{label} : {', '.join(wanted)}")
                    write(wanted)
                    done.append(f"{label} appliqué")
                else:
                    done.append(f"{label} conforme")

            timezone = common.get("timezone")
            if timezone and api.get_timezone() != timezone:
                self.log(step, f"fuseau horaire : {timezone}")
                api.set_timezone(timezone)
                done.append(f"fuseau {timezone} appliqué")
            elif timezone:
                done.append("fuseau conforme")
        return " · ".join(done)

    def step_bay_lifs(self, step, bay_id):
        data = self._data()
        bay = self._bay(bay_id)
        need_service = bool(ip_service_roles(data))
        need_rep = replication_over_ip(data)
        with self._api(bay_id) as api:
            lifs = api.get_lifs() or []
        from app.hardware_layout import _service_role_label
        roles = [_service_role_label(l) for l in lifs]
        service = sum(r in SERVICE_ROLES for r in roles)
        rep = roles.count("replication")
        missing = ([] if service or not need_service else ["interfaces de service"]) + \
                  ([] if rep or not need_rep else ["interfaces de réplication"])
        summary = f"{service} LIF de service, {rep} LIF de réplication"
        if not missing and (step["id"] in self.confirmed or service or rep):
            return summary
        text = (f"Choisir les ports de {bay['code']} dans l'onglet Matériel (vue arrière) et créer les interfaces, "
                "puis cliquer sur Continuer.")
        if step["id"] in self.confirmed:
            text = f"Toujours manquant sur {bay['code']} : {', '.join(missing)}. " + text
        raise Gate(text, link={"label": f"Ouvrir le matériel de {bay['code']}", "href": f"/bay/{bay_id}#materiel"})

    def step_bay_fc(self, step, bay_id):
        """WWPN cibles à transmettre à l'équipe SAN, attente du zoning, état des liens."""
        data = self._data()
        bay = self._bay(bay_id)
        with self._api(bay_id) as api:
            ports = fc_mod.ports(api)
            hosts_wwpn = [i for i in (api.get_initiators("fc") or []) if i.get("RUNNINGSTATUS") == hosts_mod.INITIATOR_ONLINE]
        if not ports:
            raise StepFailed(f"Aucun port FC sur {bay['code']} : carte FC absente ? (protocole FC coché dans le projet)")
        step["substeps"] = [{"key": p["location"], "label": p["location"], "status": "ok" if p["up"] else "warn",
                             "detail": fc_mod.describe(p).split(" · ", 1)[1]} for p in ports]
        up = [p for p in ports if p["up"]]
        uses = (["hosts"] if "fc" in data["common"]["protocols"] else []) + \
               (["réplication"] if data["replication"] != "none" and not replication_over_ip(data) else [])
        if step["id"] not in self.confirmed:
            raise Gate(f"Transmettre à l'équipe SAN les {len(ports)} WWPN cibles de {bay['code']} (liste ci-dessous, "
                       f"usage : {' et '.join(uses)}), faire câbler les ports et réaliser le zoning, puis Continuer. "
                       f"Actuellement {len(up)} port(s) up.")
        for p in ports:
            self.log(step, fc_mod.describe(p))
        if not up:
            raise StepFailed(f"Aucun port FC up sur {bay['code']} : vérifier câbles, SFP et fabric, puis Réessayer")
        msg = f"{len(up)}/{len(ports)} port(s) FC up"
        if "fc" in data["common"]["protocols"]:
            msg += f" · {len(hosts_wwpn)} WWPN de serveur(s) en ligne"
        return msg

    # -- vérification ------------------------------------------------------
    def step_inspection(self, step):
        data = self._data()
        bays = self.project.active_bays(data)
        results = []
        for bay in bays:
            peers = [b for b in bays if b["id"] != bay["id"]] if data["replication"] == "hypermetro" else []
            self.log(step, f"{bay['code']} : inspection")
            inspection.start(bay, peers, finish=True)
            while True:
                self._sleep(3)
                st = inspection.current_state(bay["id"])
                if not st.get("running"):
                    break
            if st.get("error"):
                raise StepFailed(f"{bay['code']} : {st['error']}")
            r = st.get("result") or {}
            results.append(f"{bay['code']} {r.get('pass_rate', '?')} %" + (f" ({len(r['blocking'])} bloquant(s))" if r.get("blocking") else ""))
            for item in r.get("blocking", []):
                self.log(step, f"{bay['code']} : {item['id']} {item['message']}")
        return " · ".join(results) + " (rapports dans l'onglet Inspection de chaque baie)"

    # -- hosts -------------------------------------------------------------
    def step_hosts(self, step):
        data = self._data()
        if not data["hosts"]:
            raise Gate("Aucun host déclaré : les déclarer (nom, OS, initiateurs) dans l'onglet Hosts, puis Continuer. "
                       "Ignorer si les hosts seront connectés plus tard.",
                       link={"label": "Ouvrir l'onglet Hosts", "href": f"/bay/{self.project.active_bays(data)[0]['id']}#hosts"})
        done, errors = [], []
        for bay in self.project.active_bays(data):
            targets = [h for h in data["hosts"] if bay["id"] in h["bays"]]
            if not targets:
                continue
            with self._api(bay["id"]) as api:
                for h in targets:
                    actions, errs = hosts_mod.apply_host(api, h, bay["id"])
                    self.log(step, f"{bay['code']} / {h['name']} : {', '.join(actions) or 'rien à faire'}")
                    errors += [f"{bay['code']} / {h['name']} : {e}" for e in errs]
            done.append(f"{bay['code']} : {len(targets)} host(s)")
        if errors:
            raise StepFailed("; ".join(errors))
        return " · ".join(done)

    # -- réplication -------------------------------------------------------
    def step_replication(self, step):
        data = self._data()
        kind = data["replication"]
        bays = self.project.active_bays(data)
        password = self.inputs.get("remote_password")
        if not password:
            raise Gate(f"Mot de passe du compte « {data['replication_params']['remote_user']} » (remote device "
                       f"administrator) qui sera créé sur {bays[1]['code']}. Il n'est pas enregistré.",
                       fields=[{"name": "remote_password", "label": "Mot de passe remote device", "type": "password"}])
        params = {**data["replication_params"], **self.project.quorum_host(),
                  "local_bay": bays[0]["id"], "remote_bay": bays[1]["id"], "remote_password": password}
        registry = BayRegistry(self.project.bays_file)
        job = hypermetro.HyperMetroJob(params, registry.get(bays[0]["id"]), registry.get(bays[1]["id"]),
                                       dry_run=False, kind=kind)
        step["substeps"] = job.steps
        self.log(step, f"{kind} {bays[0]['code']} -> {bays[1]['code']}")
        job.run()  # synchrone ; ses étapes sont suivies en direct via substeps
        failed = [s for s in job.steps if s["status"] == "error"]
        if failed:
            raise StepFailed(f"{failed[0]['label']} : {failed[0]['detail']}")
        return f"{sum(s['status'] == 'ok' for s in job.steps)}/{len(job.steps)} étapes OK"

    # -- mapping -----------------------------------------------------------
    def step_mapping(self, step):
        data = self._data()
        if not data["lun_groups"]:
            raise Gate("Aucun groupe de LUN déclaré : les déclarer dans l'onglet LUN, puis Continuer. "
                       "Ignorer s'il n'y a pas de LUN à présenter maintenant.",
                       link={"label": "Ouvrir l'onglet LUN", "href": f"/bay/{self.project.active_bays(data)[0]['id']}#luns"})
        registry = BayRegistry(self.project.bays_file)
        errors = []
        for group in data["lun_groups"]:
            bays = group["bays"]
            with ExitStack() as stack:
                apis = {}
                for b in bays:
                    bay = registry.get(b)
                    apis[b] = stack.enter_context(DoradoAPI(bay["ip"], bay["user"], bay["password"]))
                domain_id = None
                if group["hypermetro"]:
                    domain_id = luns_mod.find_domain_id(apis[bays[0]], apis[bays[1]].get_system_info()["ID"])
                logs = luns_mod.apply_group(apis, group, domain_id)
            for b, log in logs.items():
                self.log(step, f"{group['name']} / {b} : {', '.join(log['actions']) or 'rien à faire'}")
                errors += [f"{group['name']} / {b} : {e}" for e in log["errors"]]
        if errors:
            raise StepFailed("; ".join(errors))
        return f"{len(data['lun_groups'])} groupe(s) de LUN appliqué(s)"

    # -- rapport -----------------------------------------------------------
    def step_report(self, step):
        self.log(step, "lecture de l'état réel des baies et des switchs")
        report_id, report = install_report.generate(self.project, self.state)
        errors = [e for item in report["bays"] + report["switches"] for e in item["errors"]]
        for e in errors:
            self.log(step, f"lecture incomplète : {e}")
        archive_id = project_files.archive(self.project)
        step["link"] = {"label": "Ouvrir le rapport d'installation", "href": f"/api/reports/{report_id}", "external": True}
        return (f"rapport {report_id} ({len(report['links'])} lien(s) constaté(s)"
                + (f", {len(errors)} lecture(s) incomplète(s)" if errors else "") + f") · projet archivé ({archive_id})")


# ----------------------------------------------------------------------
# Instance unique
# ----------------------------------------------------------------------
_current = None
_lock = threading.Lock()


def load(project):
    """Déroulé courant (relu sur disque au premier appel)."""
    global _current
    with _lock:
        if _current is None and os.path.exists(STATE_FILE):
            with open(STATE_FILE, encoding="utf-8") as f:
                state = json.load(f)
            for s in state["steps"]:
                if s["status"] == "running":  # portail redémarré en pleine étape
                    s.update(status="error", message="interrompue (redémarrage du portail) : Réessayer")
                    state["status"] = "error"
            _current = Deployment(project, state)
        return _current


def start(project):
    global _current
    load(project)
    with _lock:
        if _current is not None and _current.state["status"] != "done":
            raise RuntimeError("Un déploiement est déjà commencé : le reprendre depuis la page Déploiement "
                               "(ou l'effacer avec « Nouveau déploiement »)")
        _current = Deployment(project)
        _current.start()
        return _current


def reset():
    global _current
    with _lock:
        if _current is not None and _current.running:
            raise RuntimeError("Arrêter le déploiement en cours d'abord")
        _current = None
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)


def running():
    return _current is not None and _current.running
