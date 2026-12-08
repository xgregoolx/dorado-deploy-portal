"""Inspection de mise en service (remplace SmartKit pour le retrait du bandeau rouge).

Lance `dorado_inspect` en tâche de fond sur une baie du projet, avec la baie
paire HyperMetro en lecture seule pour les contrôles de cohérence. Chaque
inspection est conservée dans backups/inspections/<bay>/<horodatage>.json
(résultat + preuves) et .html (rapport autonome).

L'appel qui retire le bandeau (POST /api/v2/task/quality_inspect/finish) n'est
envoyé que si l'opérateur l'a demandé ET que le PassRate vaut 100 : c'est le
moteur qui le garantit (dorado_inspect.engine.run_inspection).
"""

import json
import os
import re
import threading
from datetime import datetime

from app.dorado_inspect import InspectionCancelled, RestError, inspect_array, render_report

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSPECT_DIR = os.path.join(PROJECT_ROOT, "backups", "inspections")
_ID_RE = re.compile(r"^\d{8}_\d{6}$")


def _now():
    return datetime.now().isoformat(timespec="seconds")


class InspectionJob:
    def __init__(self, bay, peers, finish):
        self.bay = bay            # {"id", "ip", "user", "password", ...}
        self.peers = peers        # mêmes champs, baies distantes HyperMetro
        self.finish = finish
        self.running = False
        self.started_at = self.finished_at = None
        self.progress = {"done": 0, "total": 0, "item": ""}
        self.result = None        # résumé de la dernière inspection
        self.error = None
        self._cancel = threading.Event()

    def state(self):
        return {"bay": self.bay["id"], "running": self.running, "finish_requested": self.finish,
                "peers": [p["id"] for p in self.peers], "started_at": self.started_at,
                "finished_at": self.finished_at, "progress": self.progress, "result": self.result,
                "error": self.error}

    def cancel(self):
        self._cancel.set()

    def run(self):
        self.running, self.started_at = True, _now()
        try:
            insp = inspect_array(
                self.bay["ip"], self.bay["user"], self.bay["password"], finish=self.finish,
                peers=[(p["ip"], p["user"], p["password"]) for p in self.peers],
                progress=self._progress, cancelled=self._cancel.is_set)
            self.result = save(self.bay["id"], insp)
        except InspectionCancelled:
            self.error = "Inspection annulée par l'opérateur."
        except RestError as e:
            self.error = f"REST : {e}"
        except Exception as e:  # SSH (paramiko), réseau : le thread ne doit pas mourir sans trace
            self.error = f"{type(e).__name__} : {e}"
        finally:
            self.running, self.finished_at = False, _now()

    def _progress(self, i, n, meta):
        self.progress = {"done": i - 1, "total": n, "item": meta.id}


def summary(data, inspection_id):
    """Résumé affiché par le portail (sans les preuves)."""
    return {
        "id": inspection_id,
        "started": data["started"], "ended": data["ended"],
        "device": data["device"], "peers": data.get("peers", []),
        "pass_rate": data["pass_rate"], "passed": data["passed"],
        "finish": data["finish"], "counts": data["counts"],
        "blocking": [{"id": i["id"], "status": i["status"], "message": i["message"]}
                     for i in data["items"] if i["blocking"]],
        "warnings": [{"id": i["id"], "message": i["message"]} for i in data["items"] if i["status"] == "WARNING"],
    }


def save(bay_id, insp):
    d = os.path.join(INSPECT_DIR, bay_id)
    os.makedirs(d, exist_ok=True)
    inspection_id = insp.started.strftime("%Y%m%d_%H%M%S")
    data = insp.to_dict(with_evidence=True)
    with open(os.path.join(d, inspection_id + ".json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    with open(os.path.join(d, inspection_id + ".html"), "w", encoding="utf-8") as f:
        f.write(render_report(insp))
    return summary(data, inspection_id)


def _path(bay_id, inspection_id, ext):
    if not re.fullmatch(r"[\w-]+", bay_id or "") or not _ID_RE.match(inspection_id or ""):
        raise ValueError("Inspection inconnue")
    path = os.path.join(INSPECT_DIR, bay_id, inspection_id + ext)
    if not os.path.exists(path):
        raise ValueError("Inspection inconnue")
    return path


def history(bay_id):
    d = os.path.join(INSPECT_DIR, bay_id)
    if not re.fullmatch(r"[\w-]+", bay_id or "") or not os.path.isdir(d):
        return []
    out = []
    for name in sorted(os.listdir(d), reverse=True):
        if not name.endswith(".json") or not _ID_RE.match(name[:-5]):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                out.append(summary(json.load(f), name[:-5]))
        except (OSError, ValueError, KeyError):
            continue
    return out


def report_html(bay_id, inspection_id):
    with open(_path(bay_id, inspection_id, ".html"), encoding="utf-8") as f:
        return f.read()


def result_json(bay_id, inspection_id):
    with open(_path(bay_id, inspection_id, ".json"), encoding="utf-8") as f:
        return json.load(f)


# Une inspection à la fois par baie (verrou par baie, comme le préconise INTEGRATION.md).
_jobs = {}
_lock = threading.Lock()


def start(bay, peers, finish):
    with _lock:
        cur = _jobs.get(bay["id"])
        if cur is not None and cur.running:
            raise RuntimeError("Une inspection est déjà en cours sur cette baie")
        job = _jobs[bay["id"]] = InspectionJob(bay, peers, finish)
        threading.Thread(target=job.run, daemon=True).start()
        return job.state()


def current_state(bay_id):
    job = _jobs.get(bay_id)
    if job is not None:
        return job.state()
    last = history(bay_id)
    return {"bay": bay_id, "running": False, "result": last[0] if last else None, "error": None,
            "progress": None, "from_history": True}


def running_any():
    return any(j.running for j in _jobs.values())


def cancel(bay_id):
    job = _jobs.get(bay_id)
    if job is not None and job.running:
        job.cancel()
        return True
    return False
