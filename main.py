"""Point d'entrée du portail d'automatisation Dorado.

Les baies pilotées sont déclarées dans `backups/bays.json` (cf app/bays.py,
initialisé avec les deux baies du lab) ; chaque appel API du portail précise
la baie visée (`bay`), "baie1" par défaut.
"""

import json
import os
from contextlib import ExitStack

from flask import Flask, Response, jsonify, redirect, request, send_file, send_from_directory
from werkzeug.utils import secure_filename

from app import base_config, hm_topology, hosts, hr_status, hypermetro, luns
from app.bays import BayRegistry
from app.dorado_api import DoradoAPI, DoradoAPIError, extract_license_esns
from app.hardware_images import detect_model
from app.device_profile import capabilities_for
from app.hardware_layout import PROTECTED_LIF_ROLES, build_chassis, build_front_view, build_rear_view
from app.ip_pool import IPPoolError, IPPoolRegistry
from app import bay_backup, bay_ops, deploy, inspection, install_report, preflight, project_files, quorum_deploy
from app.project import Project, ProjectError, bay_subnets, declared_ips, subnet_for_ip
from app.quorum_host import QuorumHost, QuorumHostError
from app.switches import SwitchRegistry
from app.switch_api import SwitchAPI, SwitchAPIError
from app.vlans import VlanCatalog

app = Flask(__name__, template_folder="app/templates", static_folder="app/static")

DEFAULT_BAY = "baie1"

POOL_FILE = "backups/ip_allocations.json"
NAMING_FILE = "backups/naming_config.json"
BAYS_FILE = "backups/bays.json"
SWITCHES_FILE = "backups/switches.json"
VLANS_FILE = "backups/vlans.json"
PROJECT_FILE = "backups/project.json"


def bay_api(bay_id=None):
    bay = BayRegistry(BAYS_FILE).get(bay_id or DEFAULT_BAY)
    return DoradoAPI(bay["ip"], bay["user"], bay["password"])


def switch_api(switch_id=None):
    sw = SwitchRegistry(SWITCHES_FILE).get(switch_id)
    return SwitchAPI(sw["host"], sw["user"], sw["password"], port=sw.get("port", 22))

ROLE_PROTOCOL = {
    "iscsi": DoradoAPI.PROTOCOL_ISCSI,
    "nfs": DoradoAPI.PROTOCOL_NFS,
    "cifs": DoradoAPI.PROTOCOL_CIFS,
}


def project():
    return Project(PROJECT_FILE, BAYS_FILE, POOL_FILE, NAMING_FILE, replication_defaults=HYPERMETRO_DEFAULTS)


# ----------------------------------------------------------------------
# Pages : l'interface est servie sous /ui/ (frontend/). Les anciennes URL
# (gabarits Jinja retirés le 2026-10-29, copie dans
# backups/templates.bak_20261029_legacy/) redirigent vers leur équivalent ;
# le navigateur conserve l'ancre (#config, #hosts…) lors de la redirection.
# ----------------------------------------------------------------------
@app.route("/")
def index():
    return redirect("/ui/")


@app.route("/bay/<bay_id>")
def bay_page(bay_id):
    return redirect(f"/ui/bay/{bay_id}")


@app.route("/hardware")
def hardware():
    return redirect(f"/ui/bay/{request.args.get('bay') or DEFAULT_BAY}#materiel")


@app.route("/config")
def config_page():
    return redirect(f"/ui/bay/{request.args.get('bay') or DEFAULT_BAY}#config")


@app.route("/hypermetro")
def hypermetro_page():
    return redirect("/ui/hypermetro")


@app.route("/hyperreplication")
def hyperreplication_page():
    return redirect("/ui/hyperreplication")


# ----------------------------------------------------------------------
# Nouvelle interface (frontend/, React + TypeScript, build Vite) sous /ui/.
# Les routes inconnues renvoient index.html : le routage est côté client.
# ----------------------------------------------------------------------
UI_DIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend", "dist")


@app.route("/ui/")
@app.route("/ui/<path:path>")
def ui(path=""):
    if path and os.path.isfile(os.path.join(UI_DIST, path)):
        response = send_from_directory(UI_DIST, path)
        if path.startswith("assets/"):  # noms de fichiers hachés : cache long
            response.cache_control.max_age = 31536000
            response.cache_control.immutable = True
        return response
    if not os.path.isfile(os.path.join(UI_DIST, "index.html")):
        return "Interface non construite : lancer « npm run build » dans frontend/", 503
    response = send_from_directory(UI_DIST, "index.html")
    response.cache_control.no_cache = True
    return response


@app.route("/api/bays")
def api_bays():
    return jsonify(BayRegistry(BAYS_FILE).public_list())


@app.route("/api/hardware/layout")
def api_hardware_layout():
    try:
        with bay_api(request.args.get("bay")) as api:
            system = api.get_system_info()
            model = detect_model(system.get("productModeString"))
            eth, fc, lifs = api.get_eth_ports(), api.get_fc_ports(), api.get_lifs()
            front = build_front_view(api.get_disks())
            rear = build_rear_view(eth, fc, lifs)
            chassis = build_chassis(
                system, api.get_controllers(), api.get_intf_modules(), api.get_backup_powers(),
                api.get_power_supplies(), eth, fc, lifs, model_key=model,
            )
        return jsonify({"front": front, "rear": rear, "chassis": chassis, "model": model})
    except (DoradoAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switches")
def api_switches():
    return jsonify(SwitchRegistry(SWITCHES_FILE).public_list())


@app.route("/api/switch/inventory")
def api_switch_inventory():
    """Inventaire NETCONF d'un switch (système, ports, VLANs) pour la vue physique."""
    try:
        with switch_api(request.args.get("switch")) as sw:
            return jsonify(sw.inventory())
    except (SwitchAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/vlan", methods=["POST"])
def api_switch_vlan_create():
    """Crée (ou met à jour) un VLAN ; renvoie l'inventaire rafraîchi."""
    body = request.get_json(silent=True) or {}
    try:
        with switch_api(body.get("switch")) as sw:
            sw.create_vlan(body["id"], body.get("description"))
            return jsonify(sw.inventory())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/vlan/<int:vlan_id>", methods=["DELETE"])
def api_switch_vlan_delete(vlan_id):
    try:
        with switch_api(request.args.get("switch")) as sw:
            sw.delete_vlan(vlan_id)
            return jsonify(sw.inventory())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/mlag")
def api_switch_mlag():
    try:
        with switch_api(request.args.get("switch")) as sw:
            return jsonify(sw.get_mlag())
    except (SwitchAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/lldp")
def api_switch_lldp():
    """Voisins LLDP par port local (pour identifier l'équipement/port distant)."""
    try:
        with switch_api(request.args.get("switch")) as sw:
            return jsonify(sw.get_lldp())
    except (SwitchAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/mac-table")
def api_switch_mac_table():
    """Table d'adresses MAC (FDB) par port, pour corréler les ports Dorado sans LLDP."""
    try:
        with switch_api(request.args.get("switch")) as sw:
            return jsonify(sw.get_mac_table())
    except (SwitchAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/mlag/dfs-group", methods=["POST"])
def api_switch_dfs_group():
    body = request.get_json(silent=True) or {}
    try:
        with switch_api(body.get("switch")) as sw:
            sw.create_dfs_group(body.get("group_id", 1), priority=body.get("priority"))
            return jsonify(sw.get_mlag())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/mlag/peer-link", methods=["POST"])
def api_switch_peer_link():
    body = request.get_json(silent=True) or {}
    try:
        with switch_api(body.get("switch")) as sw:
            sw.create_peer_link(body["trunk_id"], body.get("members") or [], mode=body.get("mode", "lacp-static"))
            return jsonify(sw.get_mlag())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/mlag/member", methods=["POST"])
def api_switch_mlag_member():
    body = request.get_json(silent=True) or {}
    try:
        with switch_api(body.get("switch")) as sw:
            sw.create_mlag_member(body["trunk_id"], body["mlag_id"], body.get("members") or [],
                                  group_id=body.get("group_id", 1), mode=body.get("mode", "lacp-static"))
            return jsonify(sw.get_mlag())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/eth-trunk/<int:trunk_id>", methods=["DELETE"])
def api_switch_eth_trunk_delete(trunk_id):
    try:
        with switch_api(request.args.get("switch")) as sw:
            sw.delete_eth_trunk(trunk_id)
            return jsonify(sw.get_mlag())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/mlag/dfs-group/<int:group_id>", methods=["DELETE"])
def api_switch_dfs_group_delete(group_id):
    try:
        with switch_api(request.args.get("switch")) as sw:
            sw.delete_dfs_group(group_id)
            return jsonify(sw.get_mlag())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/switch/assign", methods=["POST"])
def api_switch_assign():
    """Assigne un ou plusieurs ports en access sur un VLAN. Crée le VLAN au besoin.
    Corps : {switch?, ports:[...], vlan, description?}. Renvoie l'inventaire."""
    body = request.get_json(silent=True) or {}
    ports = body.get("ports") or []
    vlan = body.get("vlan")
    if not ports or vlan is None:
        return jsonify({"error": "ports et vlan requis"}), 400
    try:
        with switch_api(body.get("switch")) as sw:
            if body.get("create_if_missing", True):
                existing = {v["id"] for v in sw.get_vlans()}
                if str(int(vlan)) not in existing:
                    sw.create_vlan(vlan, body.get("description"))
            for port in ports:
                sw.set_port_access_vlan(port, vlan)
            return jsonify(sw.inventory())
    except (SwitchAPIError, KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/vlans")
def api_vlans():
    """Catalogue de VLANs déclarés (VID + nom), partagé par toutes les pages."""
    return jsonify(VlanCatalog(VLANS_FILE).list())


@app.route("/api/vlans", methods=["POST"])
def api_vlans_upsert():
    body = request.get_json(silent=True) or {}
    try:
        return jsonify(VlanCatalog(VLANS_FILE).upsert(body.get("vid"), body.get("name")))
    except (ValueError, KeyError) as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/vlans/<int:vid>", methods=["DELETE"])
def api_vlans_delete(vid):
    return jsonify(VlanCatalog(VLANS_FILE).remove(vid))


@app.route("/api/pools")
def api_pools_list():
    pool = IPPoolRegistry(POOL_FILE)
    return jsonify(pool.summary())


@app.route("/api/pools", methods=["POST"])
def api_pools_define():
    body = request.get_json(force=True)
    role, ip_range = body.get("role"), body.get("range")
    if not role or not ip_range:
        return jsonify({"error": "role et range requis"}), 400
    pool = IPPoolRegistry(POOL_FILE)
    try:
        pool.define_pool(role, ip_range)
    except IPPoolError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(pool.summary())


@app.route("/api/pools/<role>", methods=["DELETE"])
def api_pools_delete(role):
    force = request.args.get("force") == "1"
    pool = IPPoolRegistry(POOL_FILE)
    try:
        pool.delete_pool(role, force=force)
    except IPPoolError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(pool.summary())


@app.route("/api/naming")
def api_naming_get():
    """Nomenclature de la baie : gabarit commun + site/code déclarés dans le projet."""
    return jsonify(project().naming_for(request.args.get("bay") or DEFAULT_BAY))


# ----------------------------------------------------------------------
# Projet d'intégration (page d'accueil, cf app/project.py)
# ----------------------------------------------------------------------
@app.route("/api/project")
def api_project_get():
    return jsonify(project().public())


@app.route("/api/project", methods=["POST"])
def api_project_save():
    try:
        project().save(request.get_json(force=True))
    except ProjectError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(project().public())


# ----------------------------------------------------------------------
# Fichiers de projet : enregistrer / charger / nouveau (app/project_files.py)
# ----------------------------------------------------------------------
def _job_running():
    for mod in (bay_ops, hypermetro):
        job = getattr(mod, "_current", None)
        if job is not None and job.running:
            return True
    return inspection.running_any() or deploy.running()


def _project_download(doc):
    return Response(json.dumps(doc, indent=2, ensure_ascii=False), mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{project_files.filename(doc)}"'})


@app.route("/api/project/files")
def api_project_files():
    return jsonify(project_files.list_archives(project()))


@app.route("/api/project/files", methods=["POST"])
def api_project_files_save():
    """Archive le projet enregistré sur le portail ; le navigateur télécharge ensuite le fichier."""
    return jsonify({"id": project_files.archive(project())})


@app.route("/api/project/files/<archive_id>")
def api_project_file_download(archive_id):
    try:
        doc = project_files.load_archive(project(), archive_id)
    except ProjectError as e:
        return jsonify({"error": str(e)}), 404
    if request.args.get("secrets") != "1":
        doc = {**doc, "includes_secrets": False, "project": project_files._strip_secrets(doc["project"])}
    return _project_download(doc)


@app.route("/api/project/load", methods=["POST"])
def api_project_load():
    if _job_running():
        return jsonify({"error": "Une opération est en cours : attendre sa fin avant de changer de projet"}), 409
    try:
        if "file" in request.files:
            doc = project_files.parse(request.files["file"].read().decode("utf-8", errors="replace"))
        else:
            doc = project_files.load_archive(project(), (request.get_json(force=True) or {}).get("id"))
        archived, missing = project_files.apply(project(), doc)
    except ProjectError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"archived": archived, "missing_passwords": missing, "project": project().public()})


@app.route("/api/project/new", methods=["POST"])
def api_project_new():
    if _job_running():
        return jsonify({"error": "Une opération est en cours : attendre sa fin avant de changer de projet"}), 409
    body = request.get_json(silent=True) or {}
    return jsonify({"archived": project_files.reset(project(), body.get("topology"), body.get("network")),
                    "project": project().public()})


@app.route("/api/project/license", methods=["POST", "DELETE"])
def api_project_license():
    """Licence d'une baie du projet (multipart `file`), déposée AVANT le
    déploiement : son ESN identifie la baie physique (cf app/preflight.py).
    DELETE retire l'association (le fichier reste dans backups/licenses)."""
    bay_id = request.args.get("bay") or DEFAULT_BAY
    try:
        if request.method == "DELETE":
            project().set_license(bay_id, None, None)
            return jsonify(project().public())
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return jsonify({"error": "Fichier de licence manquant"}), 400
        os.makedirs(base_config.LICENSE_DIR, exist_ok=True)
        name = secure_filename(upload.filename) or "license.dat"
        path = os.path.join(base_config.LICENSE_DIR, name)
        tmp = path + ".upload"
        upload.save(tmp)
        esns = extract_license_esns(tmp)
        if len(esns) != 1:
            os.remove(tmp)
            return jsonify({"error": "Fichier non reconnu comme licence Huawei (aucun ESN)" if not esns
                            else f"Licence couvrant plusieurs ESN : {', '.join(sorted(esns))}"}), 400
        esn = esns.pop()
        try:
            project().set_license(bay_id, name, esn)
        except ProjectError:
            os.remove(tmp)
            raise
        os.replace(tmp, path)
        return jsonify(project().public())
    except ProjectError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/project/preflight")
def api_project_preflight():
    return jsonify(preflight.run(project(), base_config.LICENSE_DIR, len(SwitchRegistry(SWITCHES_FILE).public_list())))


# ----------------------------------------------------------------------
# Déroulé guidé de déploiement (cf app/deploy.py)
# ----------------------------------------------------------------------
def _deploy_state():
    run = deploy.load(project())
    return jsonify({"deployment": run.public() if run else None})


@app.route("/api/deploy/state")
def api_deploy_state():
    return _deploy_state()


@app.route("/api/deploy/start", methods=["POST"])
def api_deploy_start():
    check = preflight.run(project(), base_config.LICENSE_DIR, len(SwitchRegistry(SWITCHES_FILE).public_list()))
    if not check["ready"]:
        return jsonify({"error": "Contrôle avant déploiement non validé : corriger les points bloquants"}), 400
    if any(getattr(m, "_current", None) is not None and m._current.running for m in (bay_ops, hypermetro)):
        return jsonify({"error": "Une opération est en cours : attendre sa fin"}), 409
    try:
        deploy.start(project())
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409
    return _deploy_state()


@app.route("/api/deploy/<action>", methods=["POST"])
def api_deploy_action(action):
    run = deploy.load(project())
    if action == "reset":
        try:
            deploy.reset()
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 409
        return _deploy_state()
    if run is None:
        return jsonify({"error": "Aucun déploiement"}), 404
    try:
        if action == "continue":
            run.resume((request.get_json(silent=True) or {}).get("inputs"))
        elif action == "skip":
            run.skip()
        elif action == "stop":
            run.stop()
        else:
            return jsonify({"error": f"Action inconnue : {action}"}), 404
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409
    return _deploy_state()


# ----------------------------------------------------------------------
# Rapports d'installation (cf app/install_report.py)
# ----------------------------------------------------------------------
@app.route("/api/reports")
def api_reports_list():
    return jsonify(install_report.list_reports())


@app.route("/api/reports", methods=["POST"])
def api_reports_generate():
    """Génère un rapport hors déroulé (ou après une modification)."""
    run = deploy.load(project())
    report_id, report = install_report.generate(project(), run.state if run else None)
    return jsonify({"id": report_id, "links": len(report["links"])})


@app.route("/api/reports/<report_id>")
def api_report_get(report_id):
    try:
        path = install_report.report_path(report_id)
    except KeyError:
        return jsonify({"error": "Rapport introuvable"}), 404
    as_file = request.args.get("download") == "1"
    return send_file(path, mimetype="text/html", as_attachment=as_file, download_name=f"{report_id}.html")


@app.route("/api/project/progress")
def api_project_progress():
    try:
        return jsonify(project().bay_progress(request.args.get("bay")))
    except KeyError as e:
        return jsonify({"error": str(e)}), 404


@app.route("/api/hardware/assign", methods=["POST"])
def api_hardware_assign():
    body = request.get_json(force=True)
    role = body.get("role")
    controller = body.get("controller")
    name = body.get("name")
    mask = body.get("mask")
    gateway = body.get("gateway") or None
    try:
        mtu = int(body.get("mtu") or DoradoAPI.DEFAULT_LIF_MTU)
    except (TypeError, ValueError):
        return jsonify({"error": "MTU invalide"}), 400
    if not 1280 <= mtu <= 9000:
        return jsonify({"error": f"MTU {mtu} hors plage [1280,9000]"}), 400

    if role not in ("management", "replication", *ROLE_PROTOCOL):
        return jsonify({"error": f"rôle non assignable : {role}"}), 400

    bay_id = body.get("bay") or DEFAULT_BAY
    # Plage propre à la baie (autre salle, autre sous-réseau) si déclarée, et
    # 2e sous-réseau (FT2) éventuel : l'IP détermine le sous-réseau.
    subnets = [{"pool": role, "range": "", "gateway": "", "ft": 1}]
    declared = []  # réseau en adresses imposées : IP déclarées pour ce contrôleur
    if role != "management":
        proj_data = project().load()
        proj_bay = next((b for b in proj_data["bays"] if b["id"] == bay_id), None)
        if proj_bay:
            subnets = bay_subnets(proj_data, proj_bay, role)
            declared = declared_ips(proj_bay, role, controller)
    try:
        wanted_ft = int(body.get("subnet") or 0)  # 0 : selon l'IP (sinon le premier)
    except (TypeError, ValueError):
        return jsonify({"error": "sous-réseau invalide"}), 400
    if wanted_ft and not any(s["ft"] == wanted_ft for s in subnets):
        return jsonify({"error": f"Réseau {role} : pas de sous-réseau FT{wanted_ft} déclaré dans le projet"}), 400
    pool = IPPoolRegistry(POOL_FILE)

    wanted_ip = str(body.get("ip") or "").strip()
    subnet = next(s for s in subnets if s["ft"] == (wanted_ft or 1))
    if not wanted_ip and pool.is_fixed(subnet["pool"]):
        # Première IP déclarée libre du contrôleur (dans le sous-réseau demandé).
        free = [ip for ip in declared if pool.owner_of(ip) is None
                and (not wanted_ft or subnet_for_ip(subnets, ip) is subnet)]
        wanted_ip = free[0] if free else ""
        if not wanted_ip:
            return jsonify({"error": f"Réseau {role}{f' FT{wanted_ft}' if wanted_ft else ''} en adresses imposées : "
                                     f"plus d'IP déclarée libre pour le contrôleur {controller} de cette baie "
                                     f"({len(declared)} déclarée(s)). En ajouter dans le projet (section Plages IP) "
                                     "ou saisir l'IP ici."}), 400
    if wanted_ip and len(subnets) > 1:
        found = subnet_for_ip(subnets, wanted_ip)
        if found is None:
            return jsonify({"error": f"{wanted_ip} hors des sous-réseaux {role} "
                                     f"({' / '.join(s['range'] for s in subnets)})"}), 400
        if wanted_ft and found is not subnet:
            return jsonify({"error": f"{wanted_ip} n'est pas dans le sous-réseau FT{wanted_ft} ({subnet['range']})"}), 400
        subnet = found
    pool_key = subnet["pool"]
    if subnet["ft"] != 1:
        # Le formulaire envoie le masque et la passerelle du premier sous-réseau.
        mask = pool.summary().get(pool_key, {}).get("netmask") or mask
        gateway = subnet.get("gateway") or None
    if not mask:
        mask = pool.summary().get(pool_key, {}).get("netmask")
    if not all([role, controller, name, mask]):
        return jsonify({"error": "role, controller, name et mask sont requis (masque non déductible du pool - plage déclarée en a-b plutôt qu'en CIDR)"}), 400

    iom_number = body.get("iom")
    iom_name = f"IOM{iom_number}" if iom_number is not None else None
    owner = f"{bay_id}:ctrl{controller}" + (
        "/MGMT" if role == "management"
        else f"/{iom_name}/P{body['port']}" if iom_name else f"/P{body['port']}"
    )

    try:
        if wanted_ip:
            new_ip = pool.claim(pool_key, wanted_ip, owner=owner, note=name)
        else:
            new_ip = pool.allocate(pool_key, owner=owner, note=name)
    except IPPoolError as e:
        return jsonify({"error": str(e)}), 400

    try:
        with bay_api(bay_id) as api:
            if role == "management":
                try:
                    api.set_management_ip(controller, new_ip, mask, gateway=gateway)
                except Exception:
                    # Changer l'IP du contrôleur par lequel on est connecté
                    # coupe la session en cours - comportement attendu, cf
                    # dorado_api.py set_management_ip() et PROGRESS.md 8.5.
                    pass
            elif role == "replication":
                api.create_replication_port(
                    name, controller, f"P{body['port']}", new_ip, mask, iom=iom_name, gateway=gateway, mtu=mtu
                )
            else:
                api.create_service_port(
                    name,
                    controller,
                    f"P{body['port']}",
                    new_ip,
                    mask,
                    ROLE_PROTOCOL[role],
                    iom=iom_name,
                    gateway=gateway,
                    mtu=mtu,
                )
    except Exception as e:  # baie injoignable comprise : l'IP ne doit pas rester réservée
        pool.release(new_ip)
        return jsonify({"error": str(e)}), 502

    return jsonify({"ok": True, "ip": new_ip})


@app.route("/api/hardware/lif/delete", methods=["POST"])
def api_hardware_lif_delete():
    """Supprime une LIF (service ou réplication) par son NAME et libère son
    IP dans le pool. Les LIF système (management ROLE=6, maintenance
    ROLE=7) sont refusées. Une LIF encore utilisée (ex. lien de remote
    device, groupe de ports de réplication) est refusée par la baie : son
    message d'erreur est renvoyé tel quel."""
    body = request.get_json(force=True) or {}
    name = body.get("name")
    bay_id = body.get("bay") or DEFAULT_BAY
    if not name:
        return jsonify({"error": "name est requis"}), 400
    try:
        with bay_api(bay_id) as api:
            lif = next((l for l in api.get_lifs() if l.get("NAME") == name), None)
            if lif is None:
                return jsonify({"error": f"LIF {name} introuvable sur la baie"}), 404
            if lif.get("ROLE") in PROTECTED_LIF_ROLES:
                return jsonify({"error": f"LIF système {name} (management/maintenance) : suppression refusée"}), 400
            api.delete_lif(name)
    except (DoradoAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502
    ip = lif.get("IPV4ADDR")
    if ip:
        IPPoolRegistry(POOL_FILE).release(ip)
    return jsonify({"ok": True, "name": name, "ip": ip})


# ----------------------------------------------------------------------
# Hosts et initiateurs (onglet de la page baie, cf app/hosts.py)
# ----------------------------------------------------------------------
@app.route("/api/hosts")
def api_hosts_get():
    """Hosts déclarés + état sur la baie demandée (lecture seule)."""
    proj = project()
    data = proj.load()
    out = {
        "hosts": data["hosts"],
        "replication": data["replication"],
        "bays": [{"id": b["id"], "code": b["code"]} for b in proj.active_bays(data)],
        "os_types": hosts.OS_TYPES,
        "access_modes": hosts.ACCESS_MODES,
    }
    try:
        with bay_api(request.args.get("bay")) as api:
            out["status"] = hosts.bay_status(api, data["hosts"], request.args.get("bay") or DEFAULT_BAY)
    except (DoradoAPIError, KeyError, OSError) as e:
        out["status_error"] = str(e)
    return jsonify(out)


@app.route("/api/hosts", methods=["POST"])
def api_hosts_save():
    try:
        saved = project().save_hosts(request.get_json(force=True).get("hosts"))
    except (hosts.HostError, KeyError, TypeError) as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"hosts": saved})


@app.route("/api/hosts/apply", methods=["POST"])
def api_hosts_apply():
    """Crée / complète sur la baie `bay` les hosts `names` (tous ceux de la baie si absent)."""
    body = request.get_json(force=True)
    bay_id = body.get("bay") or DEFAULT_BAY
    declared = [h for h in project().hosts() if bay_id in h["bays"]]
    names = body.get("names")
    targets = [h for h in declared if names is None or h["name"] in names]
    if not targets:
        return jsonify({"error": "Aucun host déclaré pour cette baie"}), 400
    results = []
    try:
        with bay_api(bay_id) as api:
            for h in targets:
                try:
                    actions, errors = hosts.apply_host(api, h, bay_id)
                except DoradoAPIError as e:
                    actions, errors = [], [str(e)]
                results.append({"name": h["name"], "actions": actions, "errors": errors})
    except (DoradoAPIError, KeyError, OSError) as e:
        return jsonify({"error": str(e)}), 502
    return jsonify({"bay": bay_id, "results": results})


# ----------------------------------------------------------------------
# LUN, groupes de LUN, mapping, paires HyperMetro (cf app/luns.py)
# ----------------------------------------------------------------------
@app.route("/api/luns")
def api_luns_get():
    proj = project()
    data = proj.load()
    bay_id = request.args.get("bay") or DEFAULT_BAY
    out = {
        "lun_groups": data["lun_groups"],
        "replication": data["replication"],
        "bays": [{"id": b["id"], "code": b["code"]} for b in proj.active_bays(data)],
        "host_groups": sorted({h["group"] for h in data["hosts"] if h["group"]}),
    }
    try:
        with bay_api(bay_id) as api:
            out["status"] = luns.bay_status(api, data["lun_groups"], bay_id)
    except (DoradoAPIError, KeyError, OSError) as e:
        out["status_error"] = str(e)
    return jsonify(out)


@app.route("/api/luns", methods=["POST"])
def api_luns_save():
    try:
        saved = project().save_lun_groups(request.get_json(force=True).get("lun_groups"))
    except (luns.LunError, KeyError, TypeError) as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"lun_groups": saved})


@app.route("/api/luns/apply", methods=["POST"])
def api_luns_apply():
    """Applique les groupes `names` (tous si absent). `bays` limite les baies
    visées pour les groupes non HyperMetro ; un groupe HyperMetro est
    toujours appliqué sur les deux baies (paires + mapping)."""
    body = request.get_json(force=True)
    proj = project()
    data = proj.load()
    wanted_bays = body.get("bays")
    names = body.get("names")
    registry = BayRegistry(BAYS_FILE)
    results = []
    for group in data["lun_groups"]:
        if names is not None and group["name"] not in names:
            continue
        replicated = group["hypermetro"] or group.get("rep_mode")
        bays = group["bays"] if replicated or not wanted_bays else [b for b in group["bays"] if b in wanted_bays]
        if not bays:
            continue
        try:
            with ExitStack() as stack:
                apis = {}
                for b in bays:
                    bay = registry.get(b)
                    apis[b] = stack.enter_context(DoradoAPI(bay["ip"], bay["user"], bay["password"]))
                domain_id = None
                if group["hypermetro"]:
                    remote_esn = apis[bays[1]].get_system_info()["ID"]
                    domain_id = luns.find_domain_id(apis[bays[0]], remote_esn)
                logs = luns.apply_group(apis, {**group, "bays": bays}, domain_id,
                                        allow_pause=bool(body.get("allow_pause")))
        except (DoradoAPIError, KeyError, OSError) as e:
            logs = {b: {"actions": [], "errors": [str(e)]} for b in bays}
        results.append({"name": group["name"], "bays": logs})
    if not results:
        return jsonify({"error": "Aucun groupe de LUN à appliquer"}), 400
    return jsonify({"results": results})


# ----------------------------------------------------------------------
# Sauvegarde, restauration, nettoyage, retour usine (cf app/bay_backup.py,
# app/bay_ops.py). Les opérations destructrices exigent l'ESN en confirmation.
# ----------------------------------------------------------------------
def _bay_esn(bay_id):
    with bay_api(bay_id) as api:
        return api.get_system_info()["ID"]


@app.route("/api/bay-ops/backups")
def api_bay_backups():
    esn = request.args.get("esn")
    if not esn and request.args.get("bay"):
        try:
            esn = _bay_esn(request.args["bay"])
        except (DoradoAPIError, KeyError, OSError):
            esn = None
    return jsonify({"esn": esn, "backups": bay_backup.list_backups(esn), "all": bay_backup.list_backups()})


@app.route("/api/bay-ops/backup", methods=["POST"])
def api_bay_backup_now():
    bay_id = request.get_json(force=True).get("bay") or DEFAULT_BAY
    try:
        with bay_api(bay_id) as api:
            backup = bay_backup.capture(api, bay_id, project().load())
    except (DoradoAPIError, KeyError, OSError) as e:
        return jsonify({"error": str(e)}), 502
    backup_id = bay_backup.save(backup)
    return jsonify({"id": backup_id, **bay_backup.summary(backup)})


@app.route("/api/bay-ops/backup/<path:backup_id>")
def api_bay_backup_download(backup_id):
    try:
        backup = bay_backup.load(backup_id)
    except (ValueError, OSError) as e:
        return jsonify({"error": str(e)}), 404
    name = f"dorado_{backup['system']['esn']}_{backup_id.split('/')[-1]}"
    return Response(json.dumps(backup, indent=2, ensure_ascii=False), mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.route("/api/bay-ops/backup/upload", methods=["POST"])
def api_bay_backup_upload():
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "Fichier requis"}), 400
    try:
        backup_id = bay_backup.import_file(upload.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"id": backup_id})


@app.route("/api/bay-ops/state")
def api_bay_ops_state():
    return jsonify({"job": bay_ops.current_state(request.args.get("bay") or DEFAULT_BAY)})


def _start_bay_job(make_job, body, destructive):
    bay_id = body.get("bay") or DEFAULT_BAY
    dry_run = bool(body.get("dry_run"))
    if destructive and not dry_run:
        try:
            esn = _bay_esn(bay_id)
        except (DoradoAPIError, KeyError, OSError) as e:
            return jsonify({"error": f"Baie injoignable : {e}"}), 502
        if (body.get("confirm_esn") or "").strip() != esn:
            return jsonify({"error": "Confirmation incorrecte : saisir l'ESN exact de la baie (affiché en haut de la page)"}), 400
    try:
        job = make_job(bay_id, dry_run)
        return jsonify(bay_ops.start(job))
    except (ValueError, OSError, StopIteration) as e:
        return jsonify({"error": str(e) or "Baie inconnue"}), 400
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409


@app.route("/api/bay-ops/restore", methods=["POST"])
def api_bay_restore():
    body = request.get_json(force=True)
    opts = {"remote_password": body.get("remote_password") or "", "replacement": bool(body.get("replacement"))}
    return _start_bay_job(lambda bay_id, dry: bay_ops.RestoreJob(project(), bay_id, body.get("backup_id"), dry, opts),
                          body, destructive=False)


@app.route("/api/bay-ops/cleanup", methods=["POST"])
def api_bay_cleanup():
    body = request.get_json(force=True)
    opts = {"delete_pool": bool(body.get("delete_pool"))}
    return _start_bay_job(lambda bay_id, dry: bay_ops.CleanupJob(project(), bay_id, dry, opts), body, destructive=True)


@app.route("/api/bay-ops/factory-reset", methods=["POST"])
def api_bay_factory_reset():
    body = request.get_json(force=True)
    opts = {"ibmc_user": body.get("ibmc_user") or "", "ibmc_password": body.get("ibmc_password") or "",
            "auto_restore": bool(body.get("auto_restore")), "remote_password": body.get("remote_password") or ""}
    if body.get("resume"):
        # Reprise d'un retour usine interrompu après l'effacement (baie
        # éteinte, ESN illisible) : à partir du rallumage par l'iBMC.
        last = bay_ops.current_state(body.get("bay") or DEFAULT_BAY) or {}
        steps = {s["key"]: s["status"] for s in last.get("steps", [])}
        if last.get("kind") != "factory_reset" or last.get("dry_run") or steps.get("cli_reset") != "ok":
            return jsonify({"error": "Aucun retour usine interrompu à reprendre pour cette baie"}), 400
        backup_line = next(s["detail"] for s in last["steps"] if s["key"] == "backup")
        opts["resume_backup_id"] = backup_line.split()[1] if backup_line.startswith("sauvegarde ") else \
            backup_line.split("sauvegarde ")[1].split()[0]
        return _start_bay_job(lambda bay_id, dry: bay_ops.FactoryResetJob(project(), bay_id, False, opts),
                              {**body, "dry_run": False}, destructive=False)
    return _start_bay_job(lambda bay_id, dry: bay_ops.FactoryResetJob(project(), bay_id, dry, opts), body, destructive=True)


@app.route("/api/bay-ops/cancel", methods=["POST"])
def api_bay_ops_cancel():
    return jsonify({"cancelled": bay_ops.cancel()})


# ----------------------------------------------------------------------
# Inspection de mise en service, sans SmartKit (cf app/inspection.py,
# app/dorado_inspect). Lecture seule, sauf l'appel de fin qui retire le
# bandeau : envoyé seulement si demandé et si le PassRate vaut 100.
# ----------------------------------------------------------------------
def _inspection_peers(data, bay_id):
    """Baie(s) paire(s) HyperMetro du projet, lues pour les contrôles de cohérence."""
    if data.get("replication") != "hypermetro":
        return []
    return [b for b in project().active_bays(data) if b["id"] != bay_id and b.get("ip") and b.get("password")]


@app.route("/api/inspection/state")
def api_inspection_state():
    bay_id = request.args.get("bay") or DEFAULT_BAY
    data = project().load()
    state = inspection.current_state(bay_id)
    state["available_peers"] = [b["id"] for b in _inspection_peers(data, bay_id)]
    return jsonify(state)


@app.route("/api/inspection/start", methods=["POST"])
def api_inspection_start():
    body = request.get_json(force=True)
    bay_id = body.get("bay") or DEFAULT_BAY
    data = project().load()
    bay = next((b for b in project().active_bays(data) if b["id"] == bay_id), None)
    if bay is None:
        return jsonify({"error": "Baie inconnue"}), 400
    if not bay.get("password"):
        return jsonify({"error": "Mot de passe de la baie non renseigné dans le projet"}), 400
    job = getattr(bay_ops, "_current", None)
    if job is not None and job.running and job.bay_id == bay_id:
        return jsonify({"error": "Une opération est en cours sur cette baie"}), 409
    peers = _inspection_peers(data, bay_id) if body.get("with_peer", True) else []
    try:
        return jsonify(inspection.start(bay, peers, finish=bool(body.get("finish"))))
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409


@app.route("/api/inspection/cancel", methods=["POST"])
def api_inspection_cancel():
    bay_id = request.get_json(force=True).get("bay") or DEFAULT_BAY
    return jsonify({"cancelled": inspection.cancel(bay_id)})


@app.route("/api/inspection/history")
def api_inspection_history():
    return jsonify({"inspections": inspection.history(request.args.get("bay") or DEFAULT_BAY)})


@app.route("/api/inspection/<bay_id>/<inspection_id>/report")
def api_inspection_report(bay_id, inspection_id):
    try:
        html = inspection.report_html(bay_id, inspection_id)
    except (ValueError, OSError) as e:
        return jsonify({"error": str(e)}), 404
    headers = {}
    if request.args.get("download"):
        headers["Content-Disposition"] = f'attachment; filename="inspection_{bay_id}_{inspection_id}.html"'
    return Response(html, mimetype="text/html", headers=headers)


@app.route("/api/inspection/<bay_id>/<inspection_id>")
def api_inspection_result(bay_id, inspection_id):
    try:
        data = inspection.result_json(bay_id, inspection_id)
    except (ValueError, OSError) as e:
        return jsonify({"error": str(e)}), 404
    if not request.args.get("evidence"):
        for item in data["items"]:
            item.pop("evidence", None)
    return jsonify(data)


# ----------------------------------------------------------------------
# Configuration de base : licence, storage pool, NTP, DNS (cf app/base_config.py)
# ----------------------------------------------------------------------
@app.route("/api/config/status")
def api_config_status():
    try:
        with bay_api(request.args.get("bay")) as api:
            system = api.get_system_info()
            return jsonify({
                "system": {"esn": system.get("ID"), "model": system.get("productModeString"),
                           "name": system.get("NAME"), "version": system.get("pointRelease") or system.get("PRODUCTVERSION"),
                           "capabilities": capabilities_for(system.get("productModeString"))},
                "license": base_config.license_status(api, system["ID"]),
                "pool": base_config.pool_status(api),
                "ntp": base_config.ntp_status(api),
                "dns": base_config.dns_status(api),
            })
    except (DoradoAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/config/license", methods=["POST"])
def api_config_license():
    """Import + activation d'une licence : fichier envoyé (multipart `file`)
    ou fichier local déjà présent (`candidate`, chemin relatif proposé par
    /api/config/status). L'ESN du fichier est vérifié avant tout envoi."""
    bay_id = request.args.get("bay")
    try:
        with bay_api(bay_id) as api:
            esn = api.get_system_info()["ID"]
            upload = request.files.get("file")
            if upload and upload.filename:
                os.makedirs(base_config.LICENSE_DIR, exist_ok=True)
                path = os.path.join(base_config.LICENSE_DIR, secure_filename(upload.filename) or "license.dat")
                upload.save(path)
                try:
                    base_config.check_license_file(path, esn)
                except ValueError:
                    os.remove(path)
                    raise
            else:
                path = base_config.resolve_candidate(request.form.get("candidate", ""), esn)
                base_config.check_license_file(path, esn)
            result = api.import_license(path)
            return jsonify({"ok": True, "file": os.path.basename(path), "result": result,
                            "license": base_config.license_status(api, esn)})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except (DoradoAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/config/pool", methods=["POST"])
def api_config_pool():
    body = request.get_json(force=True)
    name = (body.get("name") or "").strip()
    raid = str(body.get("raid_level") or "")
    if not name:
        return jsonify({"error": "Nom du pool requis"}), 400
    if raid not in {v for v, _ in base_config.RAID_CHOICES}:
        return jsonify({"error": f"Niveau RAID non proposé : {raid}"}), 400
    try:
        with bay_api(body.get("bay")) as api:
            status = base_config.pool_status(api)
            if status["disks"]["free"] == 0:
                return jsonify({"error": "Aucun disque libre : tous les disques appartiennent déjà à un pool"}), 400
            data = api.create_storage_pool(name, use_all_disks=True, raid_level=int(raid))
            task_id = (data or {}).get("taskId") if isinstance(data, dict) else None
            task = api.wait_v2_task(task_id, timeout=600) if task_id is not None else None
            if task and task.get("taskStatus") != "success":
                return jsonify({"error": f"Création du pool en échec (tâche {task_id} : {task.get('taskStatus')})", "task": task}), 502
            return jsonify({"ok": True, "task": task, "pool": base_config.pool_status(api)})
    except (DoradoAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/config/ntp", methods=["POST"])
def api_config_ntp():
    body = request.get_json(force=True)
    try:
        servers = base_config.clean_servers(body.get("servers"), 2)
        with bay_api(body.get("bay")) as api:
            api.set_ntp(servers)
            return jsonify({"ok": True, "ntp": base_config.ntp_status(api)})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except (DoradoAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


@app.route("/api/config/dns", methods=["POST"])
def api_config_dns():
    body = request.get_json(force=True)
    try:
        servers = base_config.clean_servers(body.get("servers"), 3)
        with bay_api(body.get("bay")) as api:
            api.set_dns(servers)
            return jsonify({"ok": True, "dns": base_config.dns_status(api)})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except (DoradoAPIError, KeyError) as e:
        return jsonify({"error": str(e)}), 502


# ----------------------------------------------------------------------
# HyperMetro (cf app/hypermetro.py)
# ----------------------------------------------------------------------
HYPERMETRO_DEFAULTS = {
    "quorum_ip": "",
    "quorum_name": "quorum",
    "domain_name": "HM_Domain_1",
    "remote_user": "remote_admin",
    "ca_cn": "DoradoQuorumCA",
}


@app.route("/api/hypermetro/state")
def api_hypermetro_state():
    return jsonify({"defaults": project().replication_params(), "job": hypermetro.current_state()})


@app.route("/api/hypermetro/run", methods=["POST"])
def api_hypermetro_run():
    body = request.get_json(force=True)
    registry = BayRegistry(BAYS_FILE)
    try:
        local_bay = registry.get(body.get("local_bay"))
        remote_bay = registry.get(body.get("remote_bay"))
    except KeyError as e:
        return jsonify({"error": str(e)}), 400
    if body.get("local_bay") == body.get("remote_bay"):
        return jsonify({"error": "Choisir deux baies différentes"}), 400
    params = {k: (body.get(k) or v) for k, v in project().replication_params().items()}
    params.update(project().quorum_host())
    params["local_bay"], params["remote_bay"] = body["local_bay"], body["remote_bay"]
    params["remote_password"] = body.get("remote_password") or ""
    if not params["remote_password"] and not body.get("dry_run"):
        return jsonify({"error": "Mot de passe du compte remote device requis"}), 400
    try:
        state = hypermetro.start(params, local_bay, remote_bay, dry_run=bool(body.get("dry_run")))
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(state)


@app.route("/api/hypermetro/topology")
def api_hypermetro_topology():
    """État HyperMetro + quorum en lecture seule (vue topologique)."""
    registry = BayRegistry(BAYS_FILE)
    try:
        local_bay = registry.get(request.args.get("local_bay"))
        remote_bay = registry.get(request.args.get("remote_bay"))
    except KeyError as e:
        return jsonify({"error": str(e)}), 400
    if local_bay["ip"] == remote_bay["ip"]:
        return jsonify({"error": "Choisir deux baies différentes"}), 400
    quorum_ip = request.args.get("quorum_ip") or project().replication_params()["quorum_ip"]
    return jsonify(hm_topology.topology(local_bay, remote_bay, quorum_ip, project().quorum_host()))


# ----------------------------------------------------------------------
# HyperReplication : liaison (même workflow qu'HyperMetro, 4 premières
# étapes) + état des paires (cf app/hr_status.py). Les paires elles-mêmes
# sont créées depuis l'onglet LUN de la page baie.
# ----------------------------------------------------------------------
@app.route("/api/hyperreplication/state")
def api_hr_state():
    params = project().replication_params()
    return jsonify({"defaults": {"remote_user": params["remote_user"]},
                    "job": hypermetro.current_state("hyperreplication")})


@app.route("/api/hyperreplication/run", methods=["POST"])
def api_hr_run():
    body = request.get_json(force=True)
    registry = BayRegistry(BAYS_FILE)
    try:
        local_bay = registry.get(body.get("local_bay"))
        remote_bay = registry.get(body.get("remote_bay"))
    except KeyError as e:
        return jsonify({"error": str(e)}), 400
    if body.get("local_bay") == body.get("remote_bay"):
        return jsonify({"error": "Choisir deux baies différentes"}), 400
    params = {"remote_user": body.get("remote_user") or project().replication_params()["remote_user"],
              "remote_password": body.get("remote_password") or "",
              "local_bay": body["local_bay"], "remote_bay": body["remote_bay"]}
    if not params["remote_password"] and not body.get("dry_run"):
        return jsonify({"error": "Mot de passe du compte remote device requis"}), 400
    try:
        state = hypermetro.start(params, local_bay, remote_bay, dry_run=bool(body.get("dry_run")), kind="hyperreplication")
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(state)


@app.route("/api/hyperreplication/status")
def api_hr_status():
    registry = BayRegistry(BAYS_FILE)
    try:
        primary = registry.get(request.args.get("primary") or DEFAULT_BAY)
        secondary = registry.get(request.args.get("secondary"))
    except KeyError as e:
        return jsonify({"error": str(e)}), 400
    if primary["ip"] == secondary["ip"]:
        return jsonify({"error": "Choisir deux baies différentes"}), 400
    return jsonify(hr_status.status(primary, secondary))


# ----------------------------------------------------------------------
# Machine quorum (locale ou SSH) : réglage, test, installation seule
# (cf app/quorum_host.py, app/quorum_deploy.py)
# ----------------------------------------------------------------------
@app.route("/api/quorum/host")
def api_quorum_host_get():
    return jsonify(project().quorum_host(include_secrets=False))


@app.route("/api/quorum/host", methods=["POST"])
def api_quorum_host_save():
    try:
        return jsonify(project().save_quorum_host(request.get_json(force=True)))
    except ProjectError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/quorum/test", methods=["POST"])
def api_quorum_test():
    """Connexion + pré-requis + état du conteneur, sans rien écrire."""
    cfg = project().quorum_host()
    quorum_ip = project().replication_params()["quorum_ip"]
    out = {"host": QuorumHost(cfg).label}
    try:
        with QuorumHost(cfg) as host:
            out.update(quorum_deploy.check_host(host, quorum_ip))
            state, health = quorum_deploy.container_state(host, hypermetro.QUORUM_CONTAINER)
            out.update(container=hypermetro.QUORUM_CONTAINER, state=state, health=health)
    except QuorumHostError as e:
        return jsonify({**out, "error": str(e)}), 502
    return jsonify(out)


@app.route("/api/quorum/state")
def api_quorum_state():
    return jsonify({"job": hypermetro.current_state("quorum")})


@app.route("/api/quorum/run", methods=["POST"])
def api_quorum_run():
    """Installation + initialisation du quorum seules (sans toucher aux baies)."""
    body = request.get_json(force=True)
    registry = BayRegistry(BAYS_FILE)
    try:
        local_bay = registry.get(body.get("local_bay"))
        remote_bay = registry.get(body.get("remote_bay"))
    except KeyError as e:
        return jsonify({"error": str(e)}), 400
    params = {**project().replication_params(), **project().quorum_host(),
              "local_bay": body.get("local_bay"), "remote_bay": body.get("remote_bay")}
    for k in ("quorum_ip", "ca_cn"):
        if body.get(k):
            params[k] = body[k]
    try:
        state = hypermetro.start(params, local_bay, remote_bay, dry_run=bool(body.get("dry_run")), kind="quorum")
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(state)


@app.route("/api/hypermetro/cancel", methods=["POST"])
def api_hypermetro_cancel():
    return jsonify({"cancelled": hypermetro.cancel()})


if __name__ == "__main__":
    # Par défaut : écoute locale, sans debug. PORTAL_HOST=0.0.0.0 pour un accès
    # depuis un autre poste (le portail n'a pas d'authentification).
    app.run(debug=os.environ.get("PORTAL_DEBUG") == "1",
            host=os.environ.get("PORTAL_HOST", "127.0.0.1"),
            port=int(os.environ.get("PORTAL_PORT", "5000")))
