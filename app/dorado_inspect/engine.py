"""Moteur d'inspection : détection de la baie, filtrage des items, exécution, PassRate, appel de fin.

Règles reprises de SmartKit (bytecode Inspect.jar) :
- un item est actif si son verRegx correspond en entier (String.matches) à la version produit ;
- les items BUREAU_CHECK ne concernent pas Dorado (absents de bureauConfig.xml) : non applicables ;
- PassRate = floor(100 x (actifs - échecs) / max(1, actifs)), échec = NOTPASS ou NOCHECK ;
- l'appel quality_inspect/finish n'est envoyé que si PassRate == 100.
"""
import dataclasses
import datetime
import json
import os
import re
import time
import traceback
from typing import Callable, List, Optional

from . import parse
from .checks import REGISTRY
from .model import CheckResult, ItemMeta, ItemOutcome, Status

CATALOG_PATH = os.path.join(os.path.dirname(__file__), "catalog.json")


def load_catalog():
    with open(CATALOG_PATH, encoding="utf-8") as f:
        data = json.load(f)
    items = []
    for it in data["items"]:
        # Dans la checklist XML, tag est une chaîne « A,B,C » ou absent.
        it = dict(it, tags=[t.strip() for t in (it.get("tags") or "").split(",") if t.strip()])
        items.append(ItemMeta(**it))
    return items


@dataclasses.dataclass
class Device:
    host: str
    model: str = ""
    serial: str = ""
    version: str = ""      # ex. « 6.1.8 », comparé aux verRegx
    hotpatch: str = ""     # ex. « SPH50 »
    full_version: str = ""  # ex. « 6.1.8.SPH50 »
    system_name: str = ""


@dataclasses.dataclass
class FinishState:
    requested: bool
    sent: bool = False
    success: bool = False
    detail: str = ""


@dataclasses.dataclass
class Inspection:
    device: Device
    outcomes: List[ItemOutcome]
    pass_rate: int
    finish: FinishState
    started: datetime.datetime
    ended: datetime.datetime
    mode: str  # « live » ou « replay »
    peers: List[str] = dataclasses.field(default_factory=list)  # SN des baies distantes ajoutées

    @property
    def active(self):
        return [o for o in self.outcomes if o.result.status != Status.DISABLED]

    @property
    def blocking(self):
        return [o for o in self.active if o.result.status.blocks_finish]

    def counts(self):
        c = {s: 0 for s in Status}
        for o in self.outcomes:
            c[o.result.status] += 1
        return c

    def to_dict(self, with_evidence=False):
        """Résumé sérialisable en JSON, à stocker par le portail (le rapport HTML reste la vue détaillée)."""
        return {
            "device": dataclasses.asdict(self.device),
            "mode": self.mode,
            "peers": list(self.peers),
            "started": self.started.isoformat(),
            "ended": self.ended.isoformat(),
            "pass_rate": self.pass_rate,
            "passed": self.pass_rate == 100,
            "finish": dataclasses.asdict(self.finish),
            "counts": {s.value: n for s, n in self.counts().items()},
            "items": [{
                "id": o.meta.id,
                "category": o.meta.category,
                "risk": o.meta.risk,
                "status": o.result.status.value,
                "blocking": o.result.status.blocks_finish,
                "implemented": o.implemented,
                "message": o.result.message,
                "duration_s": round(o.duration_s, 2),
                **({"evidence": [dataclasses.asdict(e) for e in o.result.evidence]} if with_evidence else {}),
            } for o in self.outcomes],
        }


class InspectionCancelled(Exception):
    pass


class Context:
    def __init__(self, cli, rest, device, sleep=time.sleep, peers=None, connect=None):
        self.cli = cli
        self.rest = rest
        self.device = device
        self.sleep = sleep  # attentes des checks (relectures) : neutralisées en rejeu
        self.cache = {}     # données partagées entre checks (ex. paires HyperMetro)
        # Baies distantes « ajoutées » à l'inspection (SmartKit : selectDevs), indexées par SN.
        self.peers = peers or {}
        self._connect = connect
        self._ctrl_clis = {}

    def controller_cli(self, ip):
        """CLI ouverte sur l'IP de management d'un autre contrôleur (mêmes identifiants).

        SmartKit rebondit d'un contrôleur à l'autre (`sshtoremoteExt`) ; ici on se connecte
        directement à chaque IP de `show upgrade package`. En rejeu, la CLI locale sert pour tous.
        """
        if self._connect is None or ip == self.device.host:
            return self.cli
        if ip not in self._ctrl_clis:
            self._ctrl_clis[ip] = self._connect(ip)
        return self._ctrl_clis[ip]

    def close(self):
        for c in self._ctrl_clis.values():
            try:
                c.close()
            except Exception:  # noqa: BLE001 - fermeture best effort
                pass

    def extra_evidence(self, ev):
        """Preuve hors CLI (appel REST) ajoutée au rapport de l'item courant."""
        self.cli.evidence.append(ev)

    def remote(self, sn):
        """CLI de la baie distante de SN donné, ou None si elle n'a pas été ajoutée."""
        return self.peers.get(sn)


def detect_device(cli, host):
    dev = Device(host=host)
    res = cli.run("show system general")
    if res.ok:
        rows = parse.vertical(res.text)
        if rows:
            r = rows[0]
            dev.model = r.get("Product Model", "")
            dev.serial = r.get("SN", "")
            dev.full_version = r.get("Product Version", "")
            dev.system_name = r.get("System Name", "")
    res = cli.run("show upgrade package")
    if res.ok:
        soft = parse.horizontal(parse.section(res.text, "Software Version") or res.text)
        if soft:
            dev.version = soft[0].get("Current Version", "")
        hp = parse.horizontal(parse.section(res.text, "HotPatch Version"))
        if hp:
            dev.hotpatch = hp[0].get("Current Version", "").replace("--", "")
    if not dev.version and dev.full_version:
        dev.version = re.sub(r"\.SPH\d+$", "", dev.full_version)
    cli.take_evidence()
    return dev


def is_applicable(meta, device):
    if "BUREAU_CHECK" in meta.tags:
        return False, "Contrôle manuel réservé à OceanStor 9000 / SNS."
    if meta.version_regex and not re.fullmatch(meta.version_regex, device.version):
        return False, "Ne s'applique pas à la version %s (filtre %s)." % (device.version, meta.version_regex)
    return True, ""


def pass_rate(outcomes):
    active = [o for o in outcomes if o.result.status != Status.DISABLED]
    failed = sum(1 for o in active if o.result.status.blocks_finish)
    return (100 * (len(active) - failed)) // max(1, len(active))


def run_inspection(cli, host, rest=None, finish=False, mode="live",
                   progress: Optional[Callable[[int, int, ItemMeta], None]] = None,
                   only: Optional[List[str]] = None, peers=None,
                   cancelled: Optional[Callable[[], bool]] = None, connect=None):
    """peers : CLI des baies distantes HyperMetro (même SN qu'un remote device local)."""
    started = datetime.datetime.now().astimezone()
    device = detect_device(cli, host)
    by_sn = {}
    for peer in peers or []:
        peer_dev = detect_device(peer, "peer")
        if peer_dev.serial:
            by_sn[peer_dev.serial] = peer
    ctx = Context(cli, rest, device, sleep=(lambda s: None) if mode == "replay" else time.sleep, peers=by_sn,
                  connect=connect)
    try:
        return _run_items(ctx, cli, by_sn, rest, finish, mode, progress, only, cancelled, started)
    finally:
        ctx.close()


def _run_items(ctx, cli, by_sn, rest, finish, mode, progress, only, cancelled, started):
    device = ctx.device
    catalog = load_catalog()
    if only:
        catalog = [m for m in catalog if m.id in only]

    outcomes = []
    for i, meta in enumerate(catalog, 1):
        if cancelled and cancelled():
            raise InspectionCancelled()
        if progress:
            progress(i, len(catalog), meta)
        applicable, why = is_applicable(meta, device)
        fn = REGISTRY.get(meta.id)
        t0 = time.time()
        if not applicable:
            result = CheckResult(Status.DISABLED, why)
        elif fn is None:
            result = CheckResult(Status.NOCHECK, "Check pas encore implémenté dans dorado_inspect.")
        else:
            try:
                result = fn(ctx)
            except Exception as e:  # les scripts SmartKit renvoient NOCHECK sur toute exception
                result = CheckResult(Status.NOCHECK, "Erreur interne du check : %s\n%s"
                                     % (e, traceback.format_exc(limit=3)))
            result.evidence = cli.take_evidence() + result.evidence
            for ip, other in ctx._ctrl_clis.items():
                ctrl_ev = other.take_evidence()
                for ev in ctrl_ev:
                    ev.command = "[contrôleur %s] %s" % (ip, ev.command)
                result.evidence += ctrl_ev
            for sn, peer in by_sn.items():
                remote_ev = peer.take_evidence()
                for ev in remote_ev:
                    ev.command = "[baie %s] %s" % (sn, ev.command)
                result.evidence += remote_ev
        outcomes.append(ItemOutcome(meta, result, implemented=fn is not None, duration_s=time.time() - t0))

    rate = pass_rate(outcomes)
    fin = FinishState(requested=finish)
    # Le bandeau de mise en service et son appel de fin n'existent que sur Dorado :
    # l'endpoint quality_inspect/finish renvoie 404 sur OceanProtect (constaté le 2026-10-29).
    has_banner = "oceanprotect" not in (device.model or "").lower()
    if not finish:
        fin.detail = "Appel de fin non demandé."
    elif not has_banner:
        fin.detail = "Non applicable : pas de bandeau de mise en service sur %s." % (device.model or "cet appareil")
    elif rate != 100:
        fin.detail = "Non envoyé : PassRate %d %% (100 %% requis)." % rate
    elif rest is None:
        fin.detail = "Non envoyé : pas de session REST."
    else:
        fin.sent = True
        ok, status, body = rest.finish_quality_inspect()
        fin.success = ok
        fin.detail = "HTTP %s, result.code=%s" % (status, (body.get("result") or {}).get("code"))

    return Inspection(device, outcomes, rate, fin, started, datetime.datetime.now().astimezone(), mode,
                      peers=sorted(by_sn))
