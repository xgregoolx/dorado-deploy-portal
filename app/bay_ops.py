"""Opérations de cycle de vie d'une baie (onglet « Sauvegarde et reset » de la
page baie) : sauvegarde, restauration, nettoyage de configuration, retour
usine. Chaque opération est un job en arrière-plan à étapes, comme le
workflow HyperMetro : lecture de l'état réel, seulement ce qui manque,
relançable, `dry_run` = rien n'est écrit. Un seul job de ce type à la fois.

Restauration (`RestoreJob`), dans l'ordre :
  connexion (IP du projet, sinon IP usine 192.168.128.101 ; mot de passe
  initialisé si la baie sort d'usine ; ESN vérifié) -> IP de management ->
  licence -> storage pool -> NTP/DNS -> interfaces logiques -> hosts ->
  LUN non répliquées -> nettoyage de la baie voisine (objets de réplication
  orphelins qui pointent vers la baie réinitialisée/remplacée) -> liaison de
  réplication (workflow HyperMetro ou HyperReplication) -> LUN répliquées,
  la baie voisine servant de source des données.

Nettoyage (`CleanupJob`) : sauvegarde automatique, puis suppression par REST
de toute la configuration sauf IP de management, licence, NTP/DNS et compte
admin. Retour usine (`FactoryResetJob`) : sauvegarde automatique, CLI
`restore system factory_mode`, rallumage du cluster par l'iBMC, attente,
initialisation du mot de passe, puis restauration automatique en option.
"""

import json
import os
import socket
import threading
import time
from datetime import datetime

from app import bay_backup, base_config, hosts as hosts_mod, luns as luns_mod
from app import hypermetro
from app.bays import BayRegistry
from app.dorado_api import DoradoAPI, DoradoAPIError
from app.dorado_cli import (FACTORY_IP_A, IBMC_DEFAULT_PASSWORD, IBMC_DEFAULT_USER, DoradoCLIError,
                            factory_reset, ibmc_power_on)
from app.hardware_layout import _service_role_label
from app.ip_pool import IPPoolRegistry
from app.quorum_host import QuorumHostError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(PROJECT_ROOT, "backups", "bay_ops")
POOL_FILE = os.path.join(PROJECT_ROOT, "backups", "ip_allocations.json")
LINK_UP = "10"
FACTORY_MASK = "255.255.0.0"


class StepError(Exception):
    pass


def _now():
    return datetime.now().strftime("%H:%M:%S")


def _port_open(ip, port=8088, timeout=5):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def factory_network_ok():
    """La machine du portail doit avoir une adresse dans 192.168.0.0/16 (le
    réseau usine des Dorado), sinon l'iBMC et la baie en usine sont
    injoignables (PROGRESS.md §13.1 : IP secondaire à reposer après chaque
    redémarrage). Retourne (ok, détail)."""
    import ipaddress
    import subprocess
    out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True).stdout
    factory = ipaddress.ip_network("192.168.0.0/16")
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3 and parts[2] == "inet":
            iface = ipaddress.ip_interface(parts[3])
            if iface.ip in factory:
                return True, f"{parts[3]} sur {parts[1]}"
    return False, ("la machine du portail n'a pas d'adresse dans 192.168.0.0/16 : la baie en usine "
                   "(192.168.128.101) et son iBMC seraient injoignables. À poser avant : "
                   "sudo ip addr add 192.168.128.10/16 dev <interface du réseau de management>")


def _parse_port(location):
    """CTE0.A.IOM0.P1 -> ("A", "IOM0", "P1") ; CTE0.A.P4 -> ("A", None, "P4")."""
    parts = location.split(".")
    if len(parts) == 4:
        return parts[1], parts[2], parts[3]
    if len(parts) == 3:
        return parts[1], None, parts[2]
    raise StepError(f"Port non reconnu : {location}")


class BayJob:
    kind = ""
    STEPS = []

    def __init__(self, project, bay_id, dry_run=False, opts=None):
        self.project = project
        self.bay_id = bay_id
        self.dry_run = dry_run
        self.opts = opts or {}
        self.steps = [{"key": k, "label": l, "status": "pending", "detail": "", "log": []} for k, l in self.STEPS]
        self.running = False
        self.started_at = self.finished_at = None
        self._cancel = threading.Event()
        self.ctx = {}
        self._root = self  # job affiché et enregistré (le retour usine quand il lance la restauration)

    # -- état ----------------------------------------------------------
    def state(self):
        return {"kind": self.kind, "bay": self.bay_id, "running": self.running, "dry_run": self.dry_run,
                "started_at": self.started_at, "finished_at": self.finished_at,
                "options": {k: v for k, v in self.opts.items() if "password" not in k},
                "steps": self.steps, "result": self.ctx.get("result")}

    def log(self, key, msg):
        next(s for s in self.steps if s["key"] == key)["log"].append(f"{_now()} {msg}")

    def _attach(self, key, steps):
        """Sous-étapes d'un job lancé par cette étape : même liste, donc
        suivies en direct par l'interface."""
        next(s for s in self.steps if s["key"] == key)["substeps"] = steps

    def _save(self):
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(os.path.join(STATE_DIR, f"{self.bay_id}.json"), "w", encoding="utf-8") as f:
                json.dump(self.state(), f, indent=2, ensure_ascii=False)
        except OSError:
            pass

    def cancel(self):
        self._cancel.set()

    def _sleep(self, seconds):
        if self._cancel.wait(seconds):
            raise StepError("Annulé par l'opérateur")

    def _apply(self, key, what):
        if self.dry_run:
            self.log(key, f"[à faire] {what}")
            return False
        self.log(key, what)
        return True

    def bay(self):
        data = self.project.load()
        return next(b for b in self.project.active_bays(data) if b["id"] == self.bay_id)

    def api(self, ip=None):
        b = self.bay()
        return DoradoAPI(ip or self.ctx.get("ip") or b["ip"], b["user"], b["password"])

    def run(self):
        self.running = True
        self.started_at = datetime.now().isoformat(timespec="seconds")
        try:
            for step in self.steps:
                step["status"] = "running"
                self._root._save()  # état sur disque à chaque étape : lisible après un redémarrage du portail
                try:
                    done, detail = getattr(self, f"step_{step['key']}")(step["key"])
                    step["status"] = "ok" if done else ("todo" if self.dry_run else "warn")
                    step["detail"] = detail
                except (StepError, DoradoAPIError, DoradoCLIError, QuorumHostError, OSError, ValueError) as e:
                    step["status"] = "error"
                    step["detail"] = str(e)
                    break
                except Exception as e:  # ne jamais laisser le thread mourir sans trace
                    step["status"] = "error"
                    step["detail"] = f"{type(e).__name__}: {e}"
                    break
        finally:
            self.running = False
            self.finished_at = datetime.now().isoformat(timespec="seconds")
            self._root._save()

    # -- partagé : sauvegarde automatique ------------------------------
    def step_backup(self, key):
        with self.api() as api:
            backup = bay_backup.capture(api, self.bay_id, self.project.load())
        backup_id = bay_backup.save(backup)
        self.ctx["backup_id"] = backup_id
        s = bay_backup.summary(backup)
        return True, (f"sauvegarde {backup_id} : {s['lifs']} interfaces, {s['hosts']} hosts, "
                      f"{s['lun_groups']} groupes de LUN ({s['luns']} LUN)")


# ======================================================================
# Restauration
# ======================================================================
class RestoreJob(BayJob):
    kind = "restore"
    STEPS = [
        ("connect", "Connexion à la baie (IP du projet ou IP usine)"),
        ("mgmt", "IP de management"),
        ("license", "Licence"),
        ("pool", "Storage pool"),
        ("ntp_dns", "NTP et DNS"),
        ("lifs", "Interfaces logiques (service et réplication)"),
        ("hosts", "Hosts, groupes de hosts, initiateurs"),
        ("luns", "LUN non répliquées et mapping"),
        ("partner_cleanup", "Baie voisine : objets de réplication orphelins"),
        ("replication_link", "Liaison de réplication (remote device, quorum, domaine)"),
        ("replicated_luns", "LUN répliquées (paires, groupes de cohérence, mapping)"),
    ]

    def __init__(self, project, bay_id, backup_id, dry_run=False, opts=None):
        super().__init__(project, bay_id, dry_run, {**(opts or {}), "backup_id": backup_id})
        self.backup = bay_backup.load(backup_id)

    def _partner(self):
        data = self.project.load()
        others = [b for b in self.project.active_bays(data) if b["id"] != self.bay_id]
        return others[0] if others and data["replication"] != "none" else None

    # -- connexion -----------------------------------------------------
    def _try_login(self, ip, user, password):
        api = DoradoAPI(ip, user, password)
        try:
            api.login()
            return api
        except (DoradoAPIError, OSError) as e:
            self.ctx.setdefault("login_errors", []).append(f"{ip} : {e}")
            return None

    def step_connect(self, key):
        b = self.bay()
        api = None
        restored = (self.backup["mgmt"].get("A") or {}).get("ip")  # reprise après le changement d'IP
        for ip in dict.fromkeys(x for x in [b["ip"], restored, FACTORY_IP_A] if x):
            if not _port_open(ip):
                self.log(key, f"{ip} : port 8088 fermé")
                continue
            if ip == FACTORY_IP_A:
                init = DoradoAPI(ip, b["user"], "").check_default_user_init()
                if str(init.get("isPasswordInitialized")).lower() == "false":
                    if not self._apply(key, f"{ip} : baie sortie d'usine, initialisation du mot de passe {b['user']}"):
                        return False, "baie sortie d'usine (mot de passe à initialiser)"
                    first = DoradoAPI(ip, b["user"], "")
                    first.login_initial_password_state(b["user"])
                    first.initialize_user_pwd(b["user"], b["password"], old_password="")
            api = self._try_login(ip, b["user"], b["password"])  # un seul essai par IP (verrouillage IP de la baie)
            if api:
                self.ctx["ip"] = ip
                break
        if api is None:
            raise StepError("Baie injoignable : " + " ; ".join(self.ctx.get("login_errors", ["aucune IP ne répond"])))
        try:
            esn = api.get_system_info()["ID"]
        finally:
            api.logout()
        expected = self.backup["system"]["esn"]
        if esn != expected and not self.opts.get("replacement"):
            raise StepError(f"La baie qui répond sur {self.ctx['ip']} a l'ESN {esn}, la sauvegarde est celle de {expected}. "
                            "Cocher « baie de remplacement » si c'est voulu (une autre baie usine sur la même IP ?)")
        self.ctx["esn"] = esn
        if self.ctx["ip"] not in (b["ip"], FACTORY_IP_A):
            self._set_bay_ip(self.ctx["ip"])
        return True, f"{self.ctx['ip']} : ESN {esn}" + (" (baie de remplacement)" if esn != expected else "")

    # -- management ----------------------------------------------------
    def _set_bay_ip(self, ip):
        data = self.project.load()
        for b in data["bays"]:
            if b["id"] == self.bay_id:
                b["ip"] = ip
        self.project._write(data)
        self.project._sync_bays(data)

    def step_mgmt(self, key):
        target = self.backup["mgmt"]
        with self.api() as api:
            current = {c: (api.get_management_eth_port(c) or {}).get("IPV4ADDR") for c in ("A", "B")}
        todo = [c for c in ("B", "A") if c in target and current.get(c) != target[c]["ip"]]
        if not todo:
            return True, ", ".join(f"{c} {v['ip']}" for c, v in target.items())
        if not self._apply(key, "changement : " + ", ".join(f"{c} {current.get(c)} -> {target[c]['ip']}" for c in todo)):
            return False, "IP de management à restaurer"
        for c in todo:  # B d'abord : changer A coupe la session en cours
            t = target[c]
            try:
                with self.api() as api:
                    api.set_management_ip(c, t["ip"], t["mask"], gateway=t["gateway"] or None)
            except (DoradoAPIError, OSError):
                if c != "A":
                    raise
            self.log(key, f"contrôleur {c} -> {t['ip']}")
        new_ip = target["A"]["ip"]
        for _ in range(12):
            self._sleep(10)
            if _port_open(new_ip):
                break
        self.ctx["ip"] = new_ip
        self._set_bay_ip(new_ip)
        with self.api() as api:
            api.get_system_info()
        return True, f"management restauré, portail reconnecté sur {new_ip}"

    # -- licence / pool / NTP / DNS ------------------------------------
    def step_license(self, key):
        with self.api() as api:
            try:
                active = api.get_active_license()
            except DoradoAPIError:  # erreur tant qu'aucune licence n'est active (baie usine)
                active = None
            if active:
                return True, "licence déjà active"
            lic = self.backup["license"].get("file")
            if lic and self.ctx["esn"] == self.backup["system"]["esn"]:
                os.makedirs(base_config.LICENSE_DIR, exist_ok=True)
                path = os.path.join(base_config.LICENSE_DIR, lic["name"])
                if not os.path.exists(path):
                    import base64
                    with open(path, "wb") as f:
                        f.write(base64.b64decode(lic["content_b64"]))
            else:
                cands = base_config.license_candidates(self.ctx["esn"])
                if not cands:
                    raise StepError(f"Aucun fichier de licence pour l'ESN {self.ctx['esn']} : le déposer dans l'onglet "
                                    "Licence, pool, NTP, DNS puis relancer")
                path = os.path.join(PROJECT_ROOT, cands[0]["path"])
            base_config.check_license_file(path, self.ctx["esn"])
            if not self._apply(key, f"import et activation de {os.path.basename(path)}"):
                return False, "licence à importer"
            api.import_license(path)
        return True, f"licence {os.path.basename(path)} importée"

    def step_pool(self, key):
        pool = self.backup.get("pool")
        with self.api() as api:
            existing = api.get_storage_pools() or []
            if existing:
                return True, f"pool {existing[0]['NAME']} présent"
            if not pool:
                return True, "pas de pool dans la sauvegarde"
            if not self._apply(key, f"création du pool {pool['name']} (RAID {base_config.RAID_LEVELS.get(pool['raid'], pool['raid'])})"):
                return False, "pool à créer"
            data = api.create_storage_pool(pool["name"], use_all_disks=True, raid_level=int(pool["raid"]))
            task_id = (data or {}).get("taskId") if isinstance(data, dict) else None
            if task_id is not None:
                task = api.wait_v2_task(task_id, timeout=900)
                if task and task.get("taskStatus") != "success":
                    raise StepError(f"Création du pool en échec : {task.get('taskStatus')}")
        return True, f"pool {pool['name']} créé"

    def step_ntp_dns(self, key):
        done = []
        with self.api() as api:
            for label, wanted, read, write in (
                ("NTP", self.backup["ntp"], lambda: base_config.ntp_status(api)["servers"], api.set_ntp),
                ("DNS", self.backup["dns"], lambda: base_config.dns_status(api)["servers"], api.set_dns),
            ):
                if not wanted or sorted(read()) == sorted(wanted):
                    continue
                if self._apply(key, f"{label} : {', '.join(wanted)}"):
                    write(wanted)
                done.append(label)
        return (not done or not self.dry_run), (f"{' et '.join(done)} {'à appliquer' if self.dry_run else 'appliqués'}"
                                                if done else "conformes")

    # -- interfaces ----------------------------------------------------
    def step_lifs(self, key):
        pools = IPPoolRegistry(POOL_FILE)
        created = 0
        with self.api() as api:
            existing = {l["NAME"] for l in api.get_lifs() or []}
            for lif in self.backup["lifs"]:
                if lif["name"] in existing:
                    continue
                ctrl, iom, port = _parse_port(lif["port"])
                mtu = lif["mtu"] if lif.get("mtu") and lif["mtu"] >= 1280 else None
                if not self._apply(key, f"{lif['name']} sur {lif['port']} : {lif['ip']}/{lif['mask']}, MTU {mtu}"):
                    created += 1
                    continue
                if lif["role"] == "replication":
                    api.create_replication_port(lif["name"], ctrl, port, lif["ip"], lif["mask"], iom=iom,
                                                gateway=lif["gateway"], mtu=mtu)
                else:
                    api.create_service_port(lif["name"], ctrl, port, lif["ip"], lif["mask"], lif["protocol"], iom=iom,
                                            gateway=lif["gateway"], mtu=mtu)
                owner = f"{self.bay_id}:ctrl{ctrl}" + (f"/{iom}/{port}" if iom else f"/{port}")
                pools.reserve(lif["ip"], lif["label"], owner, note=f"{lif['name']} (restauration)")
                created += 1
        total = len(self.backup["lifs"])
        if not created:
            return True, f"{total} interface(s) présentes"
        return not self.dry_run, f"{created}/{total} interface(s) {'à créer' if self.dry_run else 'créées'}"

    # -- hosts / LUN ---------------------------------------------------
    def _merge_into_project(self, current, items, replicated_attr=None):
        """Ajoute au projet les éléments de la sauvegarde absents (par nom) et
        ajoute cette baie aux éléments existants."""
        by_name = {i["name"]: i for i in current}
        for item in items:
            if item["name"] in by_name:
                if self.bay_id not in by_name[item["name"]]["bays"]:
                    by_name[item["name"]]["bays"].append(self.bay_id)
            else:
                current.append(item)
        return current

    def step_hosts(self, key):
        wanted = bay_backup.merged_hosts(self.backup)
        if not wanted:
            return True, "aucun host dans la sauvegarde"
        data = self.project.load()
        if self.dry_run:
            missing = [h["name"] for h in wanted if h["name"] not in {x["name"] for x in data["hosts"]}]
            for n in missing:
                self.log(key, f"[à faire] {n} ajouté au projet")
        else:
            self.project.save_hosts(self._merge_into_project(data["hosts"], wanted))
        targets = [h for h in self.project.load()["hosts"] if h["name"] in {w["name"] for w in wanted}] if not self.dry_run else wanted
        errors = []
        with self.api() as api:
            for h in targets:
                if self.dry_run:
                    self.log(key, f"[à faire] host {h['name']} ({len(h['initiators'])} initiateur(s))")
                    continue
                actions, errs = hosts_mod.apply_host(api, h, self.bay_id)
                self.log(key, f"{h['name']} : {', '.join(actions) or 'rien à faire'}")
                errors += errs
        if errors:
            raise StepError("; ".join(errors))
        return not self.dry_run or not targets, f"{len(targets)} host(s)"

    def _groups(self, replicated):
        wanted = bay_backup.merged_lun_groups(self.backup)
        return [g for g in wanted if bool(g.get("hypermetro") or g.get("rep_mode")) == replicated]

    def _save_groups(self, wanted):
        data = self.project.load()
        merged = self._merge_into_project(data["lun_groups"], [{k: v for k, v in g.items() if k != "primary"} for g in wanted])
        self.project.save_lun_groups(merged)
        names = {g["name"] for g in wanted}
        return [g for g in self.project.load()["lun_groups"] if g["name"] in names]

    def step_luns(self, key):
        wanted = self._groups(replicated=False)
        if not wanted:
            return True, "aucune LUN non répliquée dans la sauvegarde"
        if self.dry_run:
            for g in wanted:
                self.log(key, f"[à faire] {g['name']} : {len(g['luns'])} LUN, mapping {g['host_group'] or '-'}")
            return False, f"{len(wanted)} groupe(s) de LUN à restaurer (LUN vides : données non sauvegardées)"
        errors = []
        with self.api() as api:
            for g in self._save_groups(wanted):
                logs = luns_mod.apply_group({self.bay_id: api}, {**g, "bays": [self.bay_id]})
                log = logs[self.bay_id]
                self.log(key, f"{g['name']} : {', '.join(log['actions']) or 'rien à faire'}")
                errors += log["errors"]
        if errors:
            raise StepError("; ".join(errors))
        return True, f"{len(wanted)} groupe(s) de LUN restaurés (LUN vides : données non sauvegardées)"

    # -- réplication ---------------------------------------------------
    def step_partner_cleanup(self, key):
        partner = self._partner()
        if not partner or not self.backup["replication"]["remote_devices"]:
            return True, "pas de réplication dans la sauvegarde"
        esns = {self.ctx["esn"], self.backup["system"]["esn"]}
        removed = []
        with DoradoAPI(partner["ip"], partner["user"], partner["password"]) as api:
            stale = [r for r in api.get_remote_devices() or [] if r.get("SN") in esns
                     and (r.get("SN") != self.ctx["esn"] or r.get("RUNNINGSTATUS") != LINK_UP)]
            if not stale:
                return True, f"{partner['code']} : rien d'orphelin"
            for rd in stale:
                sn = rd.get("SN")
                if not self._apply(key, f"{partner['code']} : remote device {rd['ID']} vers {sn} ({'lien down' if rd.get('RUNNINGSTATUS') != LINK_UP else 'ancienne baie'})"):
                    removed.append(f"remote device {rd['ID']}")
                    continue
                removed += self._clean_partner(api, rd, key)
        return not self.dry_run, f"{partner['code']} : " + (", ".join(removed) if removed else "rien à supprimer")

    def _clean_partner(self, api, rd, key):
        """Supprime, côté baie voisine et en local seulement, ce qui dépend du
        remote device orphelin. Les LUN de la baie voisine et leurs données
        restent ; ses mappings aussi (les hosts continuent sur cette baie)."""
        done = []
        sn = rd.get("SN")

        def attempt(label, fn):
            try:
                fn()
                done.append(label)
                self.log(key, label)
            except DoradoAPIError as e:
                self.log(key, f"{label} : {e}")

        domains = [d for d in api.get_hypermetro_domains() or [] if sn in (d.get("REMOTEDEVICES") or "")]
        dom_ids = {d["ID"] for d in domains}
        for cg in api.get_hypermetro_cgs():
            if cg.get("DOMAINID") in dom_ids:
                for p in api.get_hypermetro_pairs():
                    if p.get("CGID") == cg["ID"]:
                        attempt(f"paire HM {p.get('LOCALOBJNAME')} retirée de {cg['NAME']}",
                                lambda: api.remove_pair_from_hypermetro_cg(cg["ID"], p["ID"]))
                attempt(f"groupe de cohérence HM {cg['NAME']}", lambda: api.delete_hypermetro_cg_local(cg["ID"]))
        for p in api.get_hypermetro_pairs():
            if p.get("DOMAINID") in dom_ids:
                attempt(f"paire HM {p.get('LOCALOBJNAME')}", lambda: api.delete_hypermetro_pair_local(p["ID"]))
        for d in domains:
            if d.get("CPSID") not in (None, "", "--"):
                attempt(f"quorum retiré du domaine {d['NAME']}", lambda: api.remove_quorum_from_domain(d["ID"], d["CPSID"]))
            attempt(f"domaine {d['NAME']}", lambda: api.delete_hypermetro_domain(d["ID"], local=True))
        for cg in api.get_replication_cgs():
            ids = [p["ID"] for p in api.get_replication_pairs() if p.get("CGID") == cg["ID"]]
            if cg.get("RMTDEVICEID") == rd["ID"] or (ids and all(
                    p.get("REMOTEDEVICESN") == sn for p in api.get_replication_pairs() if p["ID"] in ids)):
                for pid in ids:
                    attempt(f"paire de réplication {pid} retirée de {cg['NAME']}",
                            lambda: api.remove_pairs_from_replication_cg(cg["ID"], [pid]))
                attempt(f"groupe de cohérence {cg['NAME']}", lambda: api.delete_replication_cg_local(cg["ID"]))
        for p in api.get_replication_pairs():
            if p.get("REMOTEDEVICESN") == sn:
                attempt(f"paire de réplication {p.get('LOCALRESNAME')}", lambda: api.delete_replication_pair_local(p["ID"]))
        attempt(f"remote device {rd['ID']}", lambda: api.delete_remote_device(rd["ID"]))
        return done

    def step_replication_link(self, key):
        partner = self._partner()
        if not partner or not self.backup["replication"]["remote_devices"]:
            return True, "pas de réplication dans la sauvegarde"
        data = self.project.load()
        kind = data["replication"]
        bays = self.project.active_bays(data)
        params = {**data["replication_params"], **self.project.quorum_host(),
                  "local_bay": bays[0]["id"], "remote_bay": bays[1]["id"],
                  "remote_password": self.opts.get("remote_password") or ""}
        registry = BayRegistry(self.project.bays_file)
        local_bay, remote_bay = registry.get(bays[0]["id"]), registry.get(bays[1]["id"])
        # Vérification d'abord : si la liaison est intacte, rien à faire (et
        # pas besoin du mot de passe du compte remote device).
        check = hypermetro.HyperMetroJob(params, local_bay, remote_bay, dry_run=True, kind=kind)
        self._attach(key, check.steps)
        check.run()
        if all(s["status"] == "ok" for s in check.steps):
            return True, f"liaison {kind} déjà en place ({len(check.steps)}/{len(check.steps)} étapes OK)"
        if self.dry_run:
            for s in check.steps:
                self.log(key, f"{s['status']:>5} {s['label']} : {s['detail']}")
            return False, "liaison à recréer : " + ", ".join(s["label"] for s in check.steps if s["status"] != "ok")
        if not params["remote_password"]:
            raise StepError("Mot de passe du compte remote device requis pour recréer la liaison")
        job = hypermetro.HyperMetroJob(params, local_bay, remote_bay, dry_run=False, kind=kind)
        self.log(key, f"workflow {kind} {bays[0]['code']} -> {bays[1]['code']}")
        self._attach(key, job.steps)
        job.run()  # synchrone, dans ce thread
        failed = [s for s in job.steps if s["status"] == "error"]
        if failed:
            raise StepError(f"{failed[0]['label']} : {failed[0]['detail']}")
        return all(s["status"] == "ok" for s in job.steps), f"{sum(s['status'] == 'ok' for s in job.steps)}/{len(job.steps)} étapes OK"

    def step_replicated_luns(self, key):
        wanted = self._groups(replicated=True)
        partner = self._partner()
        if not wanted or not partner:
            return True, "aucune LUN répliquée dans la sauvegarde"
        if self.dry_run:
            for g in wanted:
                self.log(key, f"[à faire] {g['name']} : {len(g['luns'])} LUN, données recopiées depuis {partner['code']}")
            return False, f"{len(wanted)} groupe(s) répliqué(s) à recréer, source des données : {partner['code']}"
        data = self.project.load()
        registry = BayRegistry(self.project.bays_file)
        errors, summary = [], []
        groups = self._save_groups(wanted)
        apis = {}
        try:
            for b in self.project.active_bays(data):
                bay = registry.get(b["id"])
                apis[b["id"]] = DoradoAPI(bay["ip"], bay["user"], bay["password"])
                apis[b["id"]].login()
            bays = [b["id"] for b in self.project.active_bays(data)]
            domain_id = luns_mod.find_domain_id(apis[bays[0]], apis[bays[1]].get_system_info()["ID"])
            for g in groups:
                logs = luns_mod.apply_group(apis, g, domain_id, allow_pause=True, source_bay=partner["id"])
                for b, log in logs.items():
                    self.log(key, f"{g['name']} / {b} : {', '.join(log['actions']) or 'rien à faire'}")
                    errors += [f"{g['name']} / {b} : {e}" for e in log["errors"]]
                summary.append(g["name"])
        finally:
            for a in apis.values():
                try:
                    a.logout()
                except Exception:
                    pass
        if errors:
            raise StepError("; ".join(errors))
        return True, f"{', '.join(summary)} : resynchronisation depuis {partner['code']}"


# ======================================================================
# Nettoyage de configuration (REST)
# ======================================================================
class CleanupJob(BayJob):
    kind = "cleanup"
    STEPS = [
        ("backup", "Sauvegarde automatique avant nettoyage"),
        ("mappings", "Mappings"),
        ("replication", "Réplication (paires, groupes de cohérence, domaine, quorum, remote device)"),
        ("luns", "Groupes de LUN et LUN"),
        ("hosts", "Hosts, groupes de hosts, initiateurs"),
        ("lifs", "Interfaces logiques (hors management)"),
        ("pool", "Storage pool"),
    ]

    def _each(self, key, items, label, fn):
        n = 0
        for item in items:
            text = label(item)
            if not self._apply(key, text):
                n += 1
                continue
            try:
                fn(item)
                n += 1
            except DoradoAPIError as e:
                raise StepError(f"{text} : {e}")
        return n

    def _result(self, n, what):
        if not n:
            return True, f"aucun(e) {what}"
        return not self.dry_run, f"{n} {what} {'à supprimer' if self.dry_run else 'supprimé(e)s'}"

    def step_mappings(self, key):
        with self.api() as api:
            todo = []
            for g in api.get_lun_groups():
                for m in api.get_lun_group_mappings(g["ID"]):
                    if m.get("hostGroupId") not in (None, "", 4294967295, "4294967295"):
                        todo.append((g, m))
            n = self._each(key, todo, lambda gm: f"mapping {gm[0]['NAME']} -> {gm[1].get('hostGroupName')}",
                           lambda gm: api.delete_mapping(gm[1]["hostGroupId"], gm[0]["ID"]))
        return self._result(n, "mapping(s)")

    def step_replication(self, key):
        n = 0
        with self.api() as api:
            rds = api.get_remote_devices() or []
            link_up = any(r.get("RUNNINGSTATUS") == LINK_UP for r in rds)
            for cg in api.get_hypermetro_cgs():
                n += self._each(key, [cg], lambda c: f"groupe de cohérence HM {c['NAME']} (pause, retrait des paires, suppression)",
                                lambda c: self._drop_hm_cg(api, c, link_up))
            for p in api.get_hypermetro_pairs():
                n += self._each(key, [p], lambda x: f"paire HM {x.get('LOCALOBJNAME')}",
                                lambda x: self._drop_hm_pair(api, x, link_up))
            for cg in api.get_replication_cgs():
                n += self._each(key, [cg], lambda c: f"groupe de cohérence {c['NAME']} (scission, retrait, suppression)",
                                lambda c: self._drop_rep_cg(api, c, link_up))
            for p in api.get_replication_pairs():
                n += self._each(key, [p], lambda x: f"paire de réplication {x.get('LOCALRESNAME')}",
                                lambda x: self._drop_rep_pair(api, x, link_up))
            for d in api.get_hypermetro_domains() or []:
                n += self._each(key, [d], lambda x: f"domaine HyperMetro {x['NAME']}",
                                lambda x: self._drop_domain(api, x, link_up))
            for l in api.get_quorum_server_links() or []:
                n += self._each(key, [l], lambda x: f"lien quorum {x.get('ID')}", lambda x: api.delete_quorum_server_link(x["ID"]))
            for q in api.get_quorum_servers() or []:
                n += self._each(key, [q], lambda x: f"quorum server {x['NAME']}", lambda x: api.delete_quorum_server(x["ID"]))
            for r in api.get_remote_devices() or []:
                n += self._each(key, [r], lambda x: f"remote device {x.get('NAME')} ({x.get('SN')})",
                                lambda x: api.delete_remote_device(x["ID"]))
            for g in api.get_rep_port_groups():
                n += self._each(key, [g], lambda x: f"groupe de ports de réplication {x['NAME']}",
                                lambda x: api.delete_rep_port_group(x["ID"]))
            remote_user = self.project.replication_params().get("remote_user")
            users = [u for u in api.get_users() or [] if u.get("NAME") == remote_user]
            n += self._each(key, users, lambda u: f"compte {u['NAME']}", lambda u: api.delete_user(u["NAME"]))
        return self._result(n, "objet(s) de réplication")

    @staticmethod
    def _drop_hm_cg(api, cg, link_up):
        try:
            api.suspend_hypermetro_cg(cg["ID"])
        except DoradoAPIError:
            pass
        time.sleep(2)
        for p in api.get_hypermetro_pairs():
            if p.get("CGID") == cg["ID"]:
                api.remove_pair_from_hypermetro_cg(cg["ID"], p["ID"])
        (api.delete_hypermetro_cg if link_up else api.delete_hypermetro_cg_local)(cg["ID"])

    @staticmethod
    def _drop_hm_pair(api, p, link_up):
        if p.get("RUNNINGSTATUS") != "41":
            try:
                api.suspend_hypermetro_pair(p["ID"])
                time.sleep(1)
            except DoradoAPIError:
                pass
        (api.delete_hypermetro_pair if link_up else api.delete_hypermetro_pair_local)(p["ID"])

    @staticmethod
    def _drop_rep_cg(api, cg, link_up):
        try:
            api.split_replication_cg(cg["ID"])
        except DoradoAPIError:
            pass
        time.sleep(2)
        for p in api.get_replication_pairs():
            if p.get("CGID") == cg["ID"]:
                api.remove_pairs_from_replication_cg(cg["ID"], [p["ID"]])
        (api.delete_replication_cg if link_up else api.delete_replication_cg_local)(cg["ID"])

    @staticmethod
    def _drop_rep_pair(api, p, link_up):
        if p.get("RUNNINGSTATUS") != "26":
            try:
                api.split_replication_pair(p["ID"])
                time.sleep(1)
            except DoradoAPIError:
                pass
        (api.delete_replication_pair if link_up else api.delete_replication_pair_local)(p["ID"])

    @staticmethod
    def _drop_domain(api, d, link_up):
        if d.get("CPSID") not in (None, "", "--"):
            try:
                api.remove_quorum_from_domain(d["ID"], d["CPSID"])
            except DoradoAPIError:
                pass
        api.delete_hypermetro_domain(d["ID"], local=not link_up)

    def step_luns(self, key):
        with self.api() as api:
            groups = api.get_lun_groups()

            def drop_group(g):
                for l in api.get_group_luns(g["ID"]):
                    api.remove_lun_from_group(g["ID"], l["ID"])
                api.delete_lun_group(g["ID"])
            n = self._each(key, groups, lambda g: f"groupe de LUN {g['NAME']}", drop_group)
            n += self._each(key, api.get_luns(), lambda l: f"LUN {l['NAME']}", lambda l: api.delete_lun(l["ID"]))
        return self._result(n, "groupe(s) de LUN / LUN")

    def step_hosts(self, key):
        with self.api() as api:
            hosts = api.get_hosts()

            def drop_hg(g):
                for h in api.get_group_hosts(g["ID"]):
                    api.remove_host_from_group(g["ID"], h["ID"])
                api.delete_host_group(g["ID"])
            n = self._each(key, api.get_host_groups(), lambda g: f"groupe de hosts {g['NAME']}", drop_hg)
            inis = [(k, i) for k in ("iscsi", "fc") for i in api.get_initiators(k)]

            def drop_ini(ki):
                kind, ini = ki
                if ini.get("PARENTID"):
                    api.detach_initiator(kind, ini["ID"])
                api.delete_initiator(kind, ini["ID"])
            n += self._each(key, inis, lambda ki: f"initiateur {ki[1]['ID']}", drop_ini)
            n += self._each(key, hosts, lambda h: f"host {h['NAME']}", lambda h: api.delete_host(h["ID"]))
        return self._result(n, "host(s) / groupe(s) / initiateur(s)")

    def step_lifs(self, key):
        with self.api() as api:
            lifs = [l for l in api.get_lifs() or [] if _service_role_label(l) not in ("management", "maintenance")]
            n = self._each(key, lifs, lambda l: f"interface {l['NAME']} ({l.get('IPV4ADDR')})", lambda l: api.delete_lif(l["NAME"]))
        if n and not self.dry_run:
            freed = IPPoolRegistry(POOL_FILE).release_owner_prefix(f"{self.bay_id}:")
            self.log(key, f"{freed} IP libérée(s) dans le journal des plages")
        return self._result(n, "interface(s)")

    def step_pool(self, key):
        if not self.opts.get("delete_pool"):
            return True, "pool conservé (option non cochée)"
        with self.api() as api:
            pools = api.get_storage_pools() or []
            if not pools:
                return True, "aucun pool"
            if not self._apply(key, f"suppression du pool {pools[0]['NAME']}"):
                return False, "pool à supprimer"
            data = api.delete_storage_pool(pools[0]["ID"])
            task_id = (data or {}).get("taskId") if isinstance(data, dict) else None
            task = api.wait_v2_task(task_id, timeout=600) if task_id is not None else None
            if task and task.get("taskStatus") != "success":
                # Constaté sur le lab (PROGRESS.md) : la tâche échoue à l'étape 3/5 sans détail.
                return False, f"suppression refusée par la baie (tâche {task.get('taskStatus')}) : pool conservé"
        return True, "pool supprimé"


# ======================================================================
# Retour usine
# ======================================================================
class FactoryResetJob(BayJob):
    kind = "factory_reset"
    STEPS = [
        ("backup", "Sauvegarde automatique avant retour usine"),
        ("cli_reset", "Retour usine (CLI : restore system factory_mode)"),
        ("wait_down", "Arrêt de la baie"),
        ("power_on", "Rallumage du cluster par l'iBMC (IP usine)"),
        ("wait_up", "Démarrage (REST sur l'IP usine)"),
        ("password", "Initialisation du mot de passe admin"),
        ("restore", "Restauration automatique depuis la sauvegarde"),
    ]

    def _resumed(self, key):
        """Reprise après un rallumage raté : la baie est déjà effacée."""
        if self.opts.get("resume_backup_id"):
            self.ctx["backup_id"] = self.opts["resume_backup_id"]
            return True
        return False

    def _already_up(self, key):
        """Reprise après le changement d'IP de la restauration : la baie
        répond déjà sur son IP de management d'origine, plus sur l'IP usine."""
        if not self._resumed(key) or _port_open(FACTORY_IP_A):
            return None
        ip = (bay_backup.load(self.ctx["backup_id"])["mgmt"].get("A") or {}).get("ip")
        if not ip or not _port_open(ip):
            return None
        b = self.bay()
        with DoradoAPI(ip, b["user"], b["password"]) as api:
            self.ctx["result"] = {"backup_id": self.ctx["backup_id"], "esn": api.get_system_info()["ID"]}
        return f"reprise : baie déjà démarrée sur {ip} (IP restaurée)"

    def step_backup(self, key):
        if self._resumed(key):
            return True, f"reprise : sauvegarde {self.ctx['backup_id']} prise avant le retour usine"
        return super().step_backup(key)

    def step_cli_reset(self, key):
        b = self.bay()
        if self._resumed(key):
            return True, "reprise : retour usine déjà fait"
        net_ok, net_detail = factory_network_ok()
        if not net_ok:
            raise StepError("Retour usine non lancé : " + net_detail)
        self.log(key, f"réseau usine joignable ({net_detail})")
        if self.dry_run:
            from app.dorado_cli import DoradoCLI
            with DoradoCLI(b["ip"], b["user"], b["password"], timeout=15) as cli:
                out = cli.run("show system general", wait=2)
            ok = "SN" in out or "Health" in out
            self.log(key, f"[à faire] restore system factory_mode sur {b['ip']} (CLI joignable : {'oui' if ok else 'non'})")
            return False, f"CLI SSH {b['ip']} {'joignable' if ok else 'injoignable'}"
        self.ctx["old_ip"] = b["ip"]
        factory_reset(b["ip"], b["user"], b["password"], log=lambda m: self.log(key, m))
        return True, "retour usine lancé"

    def step_wait_down(self, key):
        if self._resumed(key):
            return True, "reprise"
        if self.dry_run:
            return False, "attente de l'arrêt"
        for _ in range(30):
            if not _port_open(self.ctx["old_ip"]):
                return True, f"{self.ctx['old_ip']} ne répond plus"
            self._sleep(10)
        raise StepError("La baie répond toujours après 5 min : vérifier dans DeviceManager")

    def step_power_on(self, key):
        up = self._already_up(key)
        if up:
            return True, up
        if self.dry_run:
            return False, f"iBMC {FACTORY_IP_A} ({self.opts.get('ibmc_user') or IBMC_DEFAULT_USER})"
        net_ok, net_detail = factory_network_ok()
        if not net_ok:
            raise StepError(net_detail + " ; puis « Reprendre »")
        user = self.opts.get("ibmc_user") or IBMC_DEFAULT_USER
        password = self.opts.get("ibmc_password") or IBMC_DEFAULT_PASSWORD
        deadline = time.monotonic() + 20 * 60
        while time.monotonic() < deadline:
            if _port_open(FACTORY_IP_A):
                return True, "REST déjà disponible : cluster démarré seul"
            res = ibmc_power_on(FACTORY_IP_A, user, password)
            if res:
                return True, "iBMC : Cluster power on OK"
            self.log(key, "iBMC pas encore joignable, nouvel essai dans 60 s")
            self._sleep(60)
        raise StepError(f"iBMC injoignable sur {FACTORY_IP_A} après 20 min (compte {user})")

    def step_wait_up(self, key):
        up = self._already_up(key)
        if up:
            return True, up
        if self.dry_run:
            return False, "attente du REST (20 à 40 min)"
        deadline = time.monotonic() + 60 * 60
        while time.monotonic() < deadline:
            if _port_open(FACTORY_IP_A):
                break
            self._sleep(60)
        else:
            raise StepError(f"REST toujours fermé sur {FACTORY_IP_A} après 60 min")
        self.log(key, "port 8088 ouvert, attente de la fin du démarrage")
        # Pas de login pendant le démarrage : la baie verrouille l'IP cliente
        # après quelques essais rapprochés (PROGRESS.md §14.3).
        while time.monotonic() < deadline:
            try:
                init = DoradoAPI(FACTORY_IP_A, "admin", "").check_default_user_init()
                if "isPasswordInitialized" in init:
                    return True, f"baie démarrée sur {FACTORY_IP_A}"
            except Exception as e:
                self.log(key, f"pas encore prête ({str(e)[:80]})")
            self._sleep(60)
        raise StepError("Démarrage non terminé après 60 min")

    def step_password(self, key):
        up = self._already_up(key)
        if up:
            return True, up
        b = self.bay()
        if self.dry_run:
            return False, f"mot de passe {b['user']} du projet à réappliquer"
        init = DoradoAPI(FACTORY_IP_A, b["user"], "").check_default_user_init()
        if str(init.get("isPasswordInitialized")).lower() == "false":
            first = DoradoAPI(FACTORY_IP_A, b["user"], "")
            first.login_initial_password_state(b["user"])
            first.initialize_user_pwd(b["user"], b["password"], old_password="")
            self.log(key, "mot de passe initialisé")
        data = self.project.load()
        for bay in data["bays"]:
            if bay["id"] == self.bay_id:
                bay["ip"] = FACTORY_IP_A
        self.project._write(data)
        self.project._sync_bays(data)
        # Le REST accepte l'initialisation du mot de passe avant la fin du
        # démarrage, mais le login renvoie alors -1000 « The system is
        # starting » : essais espacés de 2 min (verrouillage IP, §14.3).
        deadline = time.monotonic() + 30 * 60
        while True:
            try:
                with DoradoAPI(FACTORY_IP_A, b["user"], b["password"]) as api:
                    esn = api.get_system_info()["ID"]
                break
            except DoradoAPIError as e:
                if "-1000" not in str(e) or time.monotonic() > deadline:
                    raise
                self.log(key, "la baie finit de démarrer, nouvel essai dans 2 min")
                self._sleep(120)
        self.ctx["result"] = {"backup_id": self.ctx.get("backup_id"), "esn": esn}
        return True, f"baie en usine sur {FACTORY_IP_A}, ESN {esn} ; le projet pointe sur cette IP jusqu'à la restauration"

    def step_restore(self, key):
        if not self.opts.get("auto_restore"):
            return True, "non demandée : lancer « Restaurer » quand la baie est de retour"
        if self.dry_run:
            return False, "restauration complète depuis la sauvegarde prise à la 1re étape"
        restore = RestoreJob(self.project, self.bay_id, self.ctx["backup_id"],
                             opts={"remote_password": self.opts.get("remote_password")})
        restore._cancel = self._cancel
        restore._root = self._root
        self._attach(key, restore.steps)
        restore.run()  # synchrone, dans ce thread
        failed = [s for s in restore.steps if s["status"] == "error"]
        if failed:
            raise StepError(f"restauration arrêtée à « {failed[0]['label']} » : {failed[0]['detail']}")
        return True, "restauration terminée"


# ======================================================================
# Un seul job à la fois
# ======================================================================
_current = None
_lock = threading.Lock()


def start(job):
    global _current
    with _lock:
        if _current is not None and _current.running:
            raise RuntimeError(f"Une opération est déjà en cours ({_current.kind} sur {_current.bay_id})")
        _current = job
        threading.Thread(target=job.run, daemon=True).start()
        return job.state()


def current_state(bay_id):
    if _current is not None and _current.bay_id == bay_id:
        return _current.state()
    path = os.path.join(STATE_DIR, f"{bay_id}.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return {**json.load(f), "from_file": True}
    return None


def cancel():
    if _current is not None and _current.running:
        _current.cancel()
        return True
    return False
