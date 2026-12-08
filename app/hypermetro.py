"""Workflow HyperMetro de bout en bout, piloté par le portail.

Séquence validée à la main le 2026-10-16 (PROGRESS.md §16.1 à §16.12) :
compte remote admin -> remote device -> maillage de réplication -> quorum
(déploiement du conteneur sur la machine quorum, locale ou SSH, cf
quorum_host.py / quorum_deploy.py, puis initialisation) -> certificats HyperMetro des deux baies -> quorum server + liens
sur chaque baie -> domaine HyperMetro -> association du quorum.

Chaque étape lit d'abord l'état réel et ne fait que ce qui manque : on peut
relancer le workflow après un échec ou une interruption. En `dry_run`, seules
les vérifications sont exécutées (rien n'est écrit).

Exécuté dans un thread (un seul job à la fois) ; l'UI interroge `state()`.
"""

import ipaddress
import json
import os
import subprocess
import threading
import time
from datetime import datetime

from app import quorum_deploy
from app.fc import FC_LINK_UP
from app.dorado_api import DoradoAPI, DoradoAPIError
from app.quorum_host import QuorumHost, QuorumHostError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUORUM_CTL = os.path.join(PROJECT_ROOT, "quorum_docker", "quorum_ctl.sh")
QUORUM_CONTAINER = os.environ.get("QUORUM_CONTAINER", "dorado-quorum")
LAST_RUN_FILES = {
    "hypermetro": os.path.join(PROJECT_ROOT, "backups", "hypermetro_last_run.json"),
    "hyperreplication": os.path.join(PROJECT_ROOT, "backups", "hyperreplication_last_run.json"),
    "quorum": os.path.join(PROJECT_ROOT, "backups", "quorum_last_run.json"),
}

# Verrous côté baie sur les certificats (PROGRESS.md §16.6 / §16.8 / §16.10) :
# ils se libèrent seuls, parfois au bout de plus d'une heure.
ERR_CSR_EXPORT_BUSY = "1073952512"
ERR_CERT_IMPORT_BUSY = "1073952559"
EXPORT_LOCK_TIMEOUT = 30 * 60
IMPORT_LOCK_TIMEOUT = 3 * 3600
LOCK_POLL_INTERVAL = 60

QS_ONLINE = "27"
LINK_UP = "10"



def _expected_links(local, remote):
    """Liens attendus du maillage : chaque LIF locale vers chaque LIF distante
    de son sous-réseau. Réplication sur deux sous-réseaux (FT1/FT2) : les
    paires croisées ne montent pas sans routage, elles ne sont pas attendues.
    Aucune paire dans un même sous-réseau (tout routé) : maillage complet."""
    same = 0
    for l in local:
        try:
            net = ipaddress.ip_network(f"{l['IPV4ADDR']}/{l['IPV4MASK']}", strict=False)
        except (KeyError, ValueError):
            continue
        same += sum(1 for r in remote if r.get("IPV4ADDR") and ipaddress.ip_address(r["IPV4ADDR"]) in net)
    return same or len(local) * len(remote)


class StepError(Exception):
    pass


STEPS = [
    ("preflight", "Pré-vérifications (connexion, ESN, interfaces de réplication)"),
    ("remote_account", "Compte remote device administrator sur la baie distante"),
    ("remote_device", "Remote device depuis la baie locale"),
    ("rep_mesh", "Maillage complet des ports de réplication"),
    ("quorum_deploy", "Conteneur quorum : installation sur la machine quorum"),
    ("quorum_init", "Conteneur quorum : IP, CA, certificat serveur, whitelist"),
    ("cert_local", "Certificat HyperMetro - baie locale"),
    ("cert_remote", "Certificat HyperMetro - baie distante"),
    ("quorum_local", "Quorum server + liens - baie locale"),
    ("quorum_remote", "Quorum server + liens - baie distante"),
    ("domain", "Domaine HyperMetro"),
    ("domain_quorum", "Association du quorum au domaine"),
]
# HyperReplication : mêmes prérequis de liaison, sans quorum ni domaine.
STEPS_BY_KIND = {
    "hypermetro": STEPS,
    "hyperreplication": STEPS[:4],
    # Préparation du quorum seul (site tiers), sans toucher aux baies.
    "quorum": [s for s in STEPS if s[0] in ("preflight", "quorum_deploy", "quorum_init")],
}
SECRET_PARAMS = ("password", "quorum_ssh_key")


def _now():
    return datetime.now().strftime("%H:%M:%S")


def _empty(v):
    return v in (None, "", "--", "-1", "0xffffffff", "4294967295")  # -1 : remote device neuf, sans groupe


def _field(out):
    return out.split("=", 1)[1].strip() if "=" in out else out.strip()


class HyperMetroJob:
    def __init__(self, params, local_bay, remote_bay, dry_run=False, kind="hypermetro"):
        self.kind = kind
        self.p = params
        self.local_bay = local_bay
        self.remote_bay = remote_bay
        self.dry_run = dry_run
        self.fc_link = (params.get("link") or "ip") == "fc"
        self.steps = [{"key": k, "label": l, "status": "pending", "detail": "", "log": []} for k, l in STEPS_BY_KIND[kind]]
        self.running = False
        self.started_at = None
        self.finished_at = None
        self.ctx = {}
        self._cancel = threading.Event()

    # -- état / log ----------------------------------------------------
    def state(self):
        return {
            "kind": self.kind,
            "running": self.running,
            "dry_run": self.dry_run,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "params": {k: v for k, v in self.p.items() if not any(x in k for x in SECRET_PARAMS)},
            "steps": self.steps,
        }

    def _step(self, key):
        return next(s for s in self.steps if s["key"] == key)

    def log(self, key, msg):
        self._step(key)["log"].append(f"{_now()} {msg}")

    def cancel(self):
        self._cancel.set()

    def _sleep(self, seconds):
        if self._cancel.wait(seconds):
            raise StepError("Annulé par l'opérateur")

    def _api(self, bay):
        return DoradoAPI(bay["ip"], bay["user"], bay["password"])

    def _quorum_host(self):
        return QuorumHost(self.p)

    def _ctl(self, *args, timeout=300):
        with self._quorum_host() as host:
            return host.ctl(*args, timeout=timeout, container=QUORUM_CONTAINER)

    # -- exécution -----------------------------------------------------
    def run(self):
        self.running = True
        self.started_at = datetime.now().isoformat(timespec="seconds")
        try:
            for step in self.steps:
                step["status"] = "running"
                try:
                    done, detail = getattr(self, f"step_{step['key']}")(step["key"])
                    step["status"] = "ok" if done else ("todo" if self.dry_run else "error")
                    step["detail"] = detail
                except (StepError, DoradoAPIError, QuorumHostError, OSError, subprocess.SubprocessError) as e:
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
            try:
                path = LAST_RUN_FILES[self.kind]
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(self.state(), f, indent=2, ensure_ascii=False)
            except OSError:
                pass

    def _apply(self, key, what):
        """En dry_run : signale ce qui serait fait et retourne False."""
        if self.dry_run:
            self.log(key, f"[à faire] {what}")
            return False
        self.log(key, what)
        return True

    # -- étapes --------------------------------------------------------
    def step_preflight(self, key):
        info = {}
        for side, bay in (("local", self.local_bay), ("remote", self.remote_bay)):
            with self._api(bay) as api:
                system = api.get_system_info()
                rep_lifs = [l for l in api.get_lifs() if l.get("ROLE") == "4"]
                ctrls = sorted((c.get("LOCATION") or "").split(".")[-1] for c in api.get_controllers())
                fc_up = [p.get("LOCATION") for p in (api.get_fc_ports() or []) if p.get("RUNNINGSTATUS") == FC_LINK_UP]
            if self.fc_link:
                if not fc_up and self.kind != "quorum":
                    raise StepError(f"Aucun port FC up sur {bay['ip']} : câbler et zoner les ports FC de réplication")
                self.log(key, f"{side} {bay['ip']} : ESN {system['ID']}, {len(fc_up)} port(s) FC up ({', '.join(fc_up)})")
            else:
                if not rep_lifs and self.kind != "quorum":
                    raise StepError(f"Aucune interface de réplication sur {bay['ip']} : à créer dans la vue matérielle")
                self.log(key, f"{side} {bay['ip']} : ESN {system['ID']}, {len(rep_lifs)} LIF de réplication "
                              f"({', '.join(l['NAME'] for l in rep_lifs)})")
            info[side] = {"esn": system["ID"], "name": system.get("NAME"), "rep_lifs": rep_lifs, "controllers": ctrls,
                          "fc_up": fc_up}
        if info["local"]["esn"] == info["remote"]["esn"]:
            raise StepError("Baie locale et baie distante identiques")
        self.ctx.update(info)
        return True, f"{info['local']['esn']} ↔ {info['remote']['esn']}"

    def step_remote_account(self, key):
        user = self.p["remote_user"]
        with self._api(self.remote_bay) as api:
            if any(u.get("NAME") == user for u in api.get_users()):
                return True, f"compte {user} déjà présent"
            if not self._apply(key, f"création du compte {user} (rôle 12)"):
                return False, f"compte {user} à créer"
            api.create_remote_device_account(user, self.p["remote_password"])
        return True, f"compte {user} créé"

    def _find_remote_device(self, api):
        esn = self.ctx["remote"]["esn"]
        return next((r for r in (api.get_remote_devices() or []) if r.get("SN") == esn), None)

    def _pick_link_pair(self):
        """LIF locale + IP de LIF distante dans le même sous-réseau."""
        for l in self.ctx["local"]["rep_lifs"]:
            net = ipaddress.ip_network(f"{l['IPV4ADDR']}/{l['IPV4MASK']}", strict=False)
            for r in self.ctx["remote"]["rep_lifs"]:
                if ipaddress.ip_address(r["IPV4ADDR"]) in net:
                    return l["NAME"], r["IPV4ADDR"]
        raise StepError("Aucune paire de LIF de réplication locale/distante dans un même sous-réseau")

    def step_remote_device(self, key):
        with self._api(self.local_bay) as api:
            rd = self._find_remote_device(api)
            if rd:
                self.ctx["remote_device"] = rd
                return True, f"remote device {rd['ID']} présent (état {rd.get('RUNNINGSTATUS')}, {rd.get('LINKNUM')} liens)"
            if self.fc_link:
                # Lien FC : la baie distante est découverte via la fabric zonée.
                if not self._apply(key, "création du remote device sur lien FC"):
                    return False, "remote device à créer (FC)"
                api.create_remote_device(None, self.p["remote_user"], self.p["remote_password"], link_type="FC")
            else:
                lif, remote_ip = self._pick_link_pair()
                if not self._apply(key, f"création du remote device via {lif} -> {remote_ip}"):
                    return False, "remote device à créer"
                api.create_remote_device(remote_ip, self.p["remote_user"], self.p["remote_password"], local_lif_name=lif)
            for _ in range(24):
                rd = self._find_remote_device(api)
                if rd and rd.get("RUNNINGSTATUS") == LINK_UP:
                    break
                self._sleep(5)
            if not rd:
                raise StepError("Remote device introuvable après création")
            self.ctx["remote_device"] = rd
        return True, f"remote device {rd['ID']} créé (état {rd.get('RUNNINGSTATUS')})"

    def _ensure_rpg(self, api, name, lif_names, key, side):
        existing = next((g for g in (api._request("get", "repportgroup") or []) if g.get("NAME") == name), None)
        if existing:
            return existing["ID"]
        self.log(key, f"{side} : création du groupe {name} ({', '.join(lif_names)})")
        api.create_rep_port_group(name, lif_names)
        created = next((g for g in (api._request("get", "repportgroup") or []) if g.get("NAME") == name), None)
        if not created:
            raise StepError(f"Groupe {name} introuvable après création ({side})")
        return created["ID"]

    def step_rep_mesh(self, key):
        rd = self.ctx.get("remote_device")
        if rd is None:
            return False, "dépend du remote device"
        if self.fc_link:
            # En FC, chaque chemin zoné entre les deux baies devient un lien :
            # pas de groupe de ports de réplication à associer.
            return True, f"{rd.get('LINKNUM')} lien(s) FC (selon le zoning)"
        expected = _expected_links(self.ctx["local"]["rep_lifs"], self.ctx["remote"]["rep_lifs"])
        if not _empty(rd.get("LOCAL_REP_PORT_GROUP_ID")) and not _empty(rd.get("REMOTE_REP_PORT_GROUP_ID")):
            return True, f"groupes associés, {rd.get('LINKNUM')}/{expected} liens"
        if not self._apply(key, f"création et association des groupes de ports ({expected} liens attendus)"):
            return False, "maillage à créer"
        name = f"rpg_hm_{self.ctx['local']['esn'][-4:]}_{self.ctx['remote']['esn'][-4:]}"
        with self._api(self.remote_bay) as rapi:
            remote_gid = self._ensure_rpg(rapi, name, [l["NAME"] for l in self.ctx["remote"]["rep_lifs"]], key, "distant")
        with self._api(self.local_bay) as api:
            local_gid = self._ensure_rpg(api, name, [l["NAME"] for l in self.ctx["local"]["rep_lifs"]], key, "local")
            api.link_remote_device_port_groups(rd["ID"], local_gid, remote_gid)
            for _ in range(12):
                self._sleep(5)
                rd = self._find_remote_device(api)
                if rd and int(rd.get("LINKNUM") or 0) >= expected:
                    break
        self.ctx["remote_device"] = rd
        return True, f"{rd.get('LINKNUM')}/{expected} liens"

    def _quorum_ca(self):
        conf = "/opt/quorum_server/conf/hm_third_cert"
        with self._quorum_host() as host:
            def field(path, name):
                return _field(host.docker_exec(QUORUM_CONTAINER, f"openssl x509 -in {path} -noout -{name}"))
            return {
                "serial": field(f"{conf}/qs_cacert.crt", "serial").upper(),
                "subject": field(f"{conf}/qs_cacert.crt", "subject"),
                "server_issuer": field(f"{conf}/qs_cert.crt", "issuer"),
            }

    def step_quorum_deploy(self, key):
        with self._quorum_host() as host:
            return quorum_deploy.deploy(host, self.p["quorum_ip"], container=QUORUM_CONTAINER,
                                        network=self.p.get("quorum_network") or "host",
                                        log=lambda m: self.log(key, m), dry_run=self.dry_run, sleep=self._sleep)

    def step_quorum_init(self, key):
        esns = [self.ctx["local"]["esn"], self.ctx["remote"]["esn"]]
        ca_cn = self.p["ca_cn"]
        try:
            status = self._ctl("status")
        except QuorumHostError:
            if self.dry_run:
                return False, "conteneur quorum absent : à installer à l'étape précédente"
            raise
        ok = (
            self.p["quorum_ip"] in status
            and all(e in status for e in esns)
            and f"CN = {ca_cn}" in self._quorum_ca()["server_issuer"]
        )
        if ok:
            self.ctx["quorum_ca"] = self._quorum_ca()
            return True, f"quorum prêt (CA {ca_cn}, whitelist {', '.join(esns)})"
        if not self._apply(key, "quorum_ctl.sh init"):
            return False, "quorum à initialiser"
        args = ["init", "--ip", self.p["quorum_ip"], "--ca-cn", ca_cn]
        for e in esns:
            args += ["--esn", e]
        out = self._ctl(*args)
        for line in out.splitlines()[:8]:
            self.log(key, line.strip())
        self.ctx["quorum_ca"] = self._quorum_ca()
        return True, "quorum initialisé"

    def _with_lock_retry(self, key, what, fn, busy_code, timeout):
        deadline = time.monotonic() + timeout
        while True:
            try:
                return fn()
            except DoradoAPIError as e:
                if busy_code not in str(e) or time.monotonic() > deadline:
                    raise
                self.log(key, f"{what} : verrou baie ({busy_code}), nouvel essai dans {LOCK_POLL_INTERVAL}s")
                self._sleep(LOCK_POLL_INTERVAL)

    def _cert(self, key, bay, side):
        qca = self.ctx.get("quorum_ca") or self._quorum_ca()
        with self._api(bay) as api:
            cert = next((c for c in api._request("get", "certificate") if c.get("CERTIFICATE_TYPE") == "3"), {})
            if (cert.get("caCertificateSerialNumber") or "").upper() == qca["serial"]:
                return True, f"certificat signé par la CA du quorum (serial {cert.get('certificateSerialNumber')})"
            self.log(key, f"certificat actuel émis par {cert.get('CERTIFICATE_ISSUER')}")
            if not self._apply(key, "export du CSR, signature par le quorum, import, activation"):
                return False, "certificat à remplacer"

            path = self._with_lock_retry(key, "export CSR", api.export_hypermetro_csr,
                                         ERR_CSR_EXPORT_BUSY, EXPORT_LOCK_TIMEOUT)
            csr = api.download_certificate_file(path)
            esn = self.ctx[side]["esn"]
            self.log(key, f"CSR téléchargé ({len(csr)} octets), signature par le quorum")
            with self._quorum_host() as host:
                # Fichiers d'échange dans <dir>/certs sur la machine quorum.
                work = f"{host.dir}/certs"
                host.run(f"mkdir -p {work}")
                csr_path, crt_path, ca_path = (f"{work}/{esn}_hm.{ext}" for ext in ("csr", "crt", "ca.crt"))
                host.put_bytes(csr, csr_path)
                host.ctl("sign", csr_path, crt_path, ca_path, container=QUORUM_CONTAINER)
                if host.sudo:  # fichiers sortis du conteneur par root
                    host.run(f"chmod 644 {crt_path} {ca_path}", privileged=True)
                crt, ca = host.get_bytes(crt_path), host.get_bytes(ca_path)
            # Copie locale, pour traçabilité (comme avant).
            local_work = os.path.join(PROJECT_ROOT, "quorum_docker", "certs")
            os.makedirs(local_work, exist_ok=True)
            for ext, data in (("csr", csr), ("crt", crt), ("ca.crt", ca)):
                with open(os.path.join(local_work, f"{esn}_hm.{ext}"), "wb") as f:
                    f.write(data)
            self.log(key, "import du certificat (peut attendre longtemps un verrou côté baie)")
            self._with_lock_retry(key, "import", lambda: api.import_certificate_files(crt, ca, certificate_type=3),
                                  ERR_CERT_IMPORT_BUSY, IMPORT_LOCK_TIMEOUT)
            api.activate_hypermetro_cert(certificate_type=3)
            cert = next((c for c in api._request("get", "certificate") if c.get("CERTIFICATE_TYPE") == "3"), {})
            if (cert.get("caCertificateSerialNumber") or "").upper() != qca["serial"]:
                raise StepError(f"Après import, la CA de la baie ne correspond pas : {cert.get('CA_CERTIFICATE_SUBJECT')}")
        return True, f"certificat importé et activé (serial {cert.get('certificateSerialNumber')})"

    def step_cert_local(self, key):
        return self._cert(key, self.local_bay, "local")

    def step_cert_remote(self, key):
        return self._cert(key, self.remote_bay, "remote")

    def _quorum(self, key, bay, side):
        qip = self.p["quorum_ip"]
        with self._api(bay) as api:
            qs = next((q for q in (api.get_quorum_servers() or []) if q.get("SERVERIPA") == qip), None)
            if qs is None:
                if not self._apply(key, f"création du quorum server {self.p['quorum_name']} ({qip})"):
                    return False, "quorum server et liens à créer"
                qs = api.create_quorum_server(self.p["quorum_name"], qip)
            links = [l for l in (api.get_quorum_server_links() or []) if l.get("PARENTID") == qs["ID"]]
            have = {l.get("LOCALCONTROLLERNAME") for l in links}
            missing = [c for c in self.ctx[side]["controllers"] if f"0{c}" not in have]
            if missing:
                if not self._apply(key, f"liens quorum à créer pour les contrôleurs {', '.join(missing)}"):
                    return False, f"liens manquants : {', '.join(missing)}"
                for c in missing:
                    api.create_quorum_server_link(qs["ID"], c, qip)
                    self.log(key, f"lien contrôleur {c} créé")
            for _ in range(24):
                qs = next(q for q in api.get_quorum_servers() if q["ID"] == qs["ID"])
                if qs.get("RUNNINGSTATUS") == QS_ONLINE or self.dry_run:
                    break
                self._sleep(5)
            if qs.get("RUNNINGSTATUS") != QS_ONLINE and not self.dry_run:
                raise StepError(f"Quorum server hors ligne (état {qs.get('RUNNINGSTATUS')})")
            self.ctx[f"qs_{side}"] = qs
            links = [l for l in api.get_quorum_server_links() if l.get("PARENTID") == qs["ID"]]
        up = sum(1 for l in links if l.get("RUNNINGSTATUS") == LINK_UP)
        return qs.get("RUNNINGSTATUS") == QS_ONLINE, f"quorum server {qs['ID']} état {qs.get('RUNNINGSTATUS')}, {up}/{len(links)} liens actifs"

    def step_quorum_local(self, key):
        return self._quorum(key, self.local_bay, "local")

    def step_quorum_remote(self, key):
        return self._quorum(key, self.remote_bay, "remote")

    def _find_domain(self, api):
        esn = self.ctx["remote"]["esn"]
        return next((d for d in (api.get_hypermetro_domains() or []) if esn in (d.get("REMOTEDEVICES") or "")), None)

    def step_domain(self, key):
        with self._api(self.local_bay) as api:
            d = self._find_domain(api)
            if d:
                self.ctx["domain"] = d
                return True, f"domaine {d['NAME']} ({d['ID']}) présent"
            rd = self.ctx.get("remote_device")
            if rd is None:
                return False, "dépend du remote device"
            if not self._apply(key, f"création du domaine {self.p['domain_name']}"):
                return False, "domaine à créer"
            api.create_hypermetro_domain(self.p["domain_name"], rd["ID"], rd["SN"], rd["NAME"])
            d = self._find_domain(api)
            if d is None:
                raise StepError("Domaine introuvable après création")
            self.ctx["domain"] = d
        return True, f"domaine {d['NAME']} ({d['ID']}) créé"

    def step_domain_quorum(self, key):
        d, qs = self.ctx.get("domain"), self.ctx.get("qs_local")
        if d is None or qs is None:
            return False, "dépend du domaine et du quorum server"
        if not _empty(d.get("CPSID")):
            return True, f"quorum {d.get('CPSNAME')} déjà associé"
        if not self._apply(key, f"association du quorum server {qs['ID']} au domaine {d['ID']}"):
            return False, "association à faire"
        with self._api(self.local_bay) as api:
            api.associate_quorum_server_to_domain(d["ID"], qs["ID"])
            d = self._find_domain(api)
        return True, f"domaine {d['NAME']} arbitré par {d.get('CPSNAME')}"


_current = None
_lock = threading.Lock()


def start(params, local_bay, remote_bay, dry_run=False, kind="hypermetro"):
    """Un seul workflow à la fois, HyperMetro ou HyperReplication."""
    global _current
    with _lock:
        if _current is not None and _current.running:
            raise RuntimeError("Un workflow de réplication ou de quorum est déjà en cours")
        _current = HyperMetroJob(params, local_bay, remote_bay, dry_run=dry_run, kind=kind)
        threading.Thread(target=_current.run, daemon=True).start()
        return _current.state()


def current_state(kind="hypermetro"):
    if _current is not None and _current.kind == kind:
        return _current.state()
    path = LAST_RUN_FILES[kind]
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return {**json.load(f), "from_file": True}
    return None


def cancel():
    if _current is not None and _current.running:
        _current.cancel()
        return True
    return False
