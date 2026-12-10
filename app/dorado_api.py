"""
Client REST pour l'automatisation des baies Huawei OceanStor Dorado.

Couche de base (session, authentification, requêtes génériques) + méthodes
spécifiques à chaque étape du déploiement décrite dans CLAUDE.md.

Statut des méthodes (mis à jour 2026-10-07, cf PROGRESS.md pour le détail
complet des sessions de test) :

  - CONFIRMÉ, testé en écriture sur la baie réelle 10.0.10.101 (roundtrip
    créé/vérifié/nettoyé) : login/logout, set_dns, set_ntp, import_license,
    create_remote_device_account (+ delete_user), create_service_port
    (+ delete_lif), set_management_ip (mécanisme testé sur un port de
    service, pas sur MGMT lui-même pour ne pas couper la session).
  - CONFIRMÉ par la documentation officielle (PDF "OceanStor Dorado
    V700R001C30 REST Interface Reference (For Engineers)"), PAS testé en
    écriture (nécessiterait une 2e baie ou détruirait le pool existant) :
    create_storage_pool (base URL différente : /api/v2/storagepool/, tâche
    asynchrone), create_replication_port, create_remote_device,
    create_hypermetro_domain.
  - Implémenté d'après hypermetro.md (endpoints reverse-engineered et
    validés) : export_hypermetro_csr, import_hypermetro_cert/
    activate_hypermetro_cert, download_certificate_file.

Deux leçons de cette session, utiles pour la suite :
  1. Le nommage des ressources Huawei n'est PAS devinable par force brute -
     les 3 endpoints qui résistaient (NTP, licence, interfaces de service)
     utilisaient des noms non évidents (`ntp_client_config`,
     `file/license/Upload`, `lif`) documentés uniquement dans le PDF
     constructeur. Un code d'erreur HTTP 200 générique
     ("50331651 incorrect parameter") peut être renvoyé par une route
     totalement bidon ET par une route correcte avec un mauvais payload -
     ne pas l'interpréter comme un indice de routage.
  2. Toute la suite REST n'est pas sous `/deviceManager/rest/{deviceId}/` :
     `create_storage_pool` vit sous `/api/v2/` (pas de deviceId dans l'URL,
     clé `result` au lieu de `error` dans la réponse - cf `_v2_request`).
"""

import json
import re

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class DoradoAPIError(Exception):
    pass


# ======================================================================
# Licence - identification du bon fichier par ESN (confirmé le 2026-10-07)
# ======================================================================
def extract_license_esns(license_file_path):
    """Lit un fichier de licence Huawei (.dat, format texte clé=valeur type INI,
    un bloc par fonctionnalité) et retourne l'ensemble des ESN couverts.

    Confirmé sur 2 fichiers réels (`LICOceanStorDorado3000V6_6_20261005IOR{U,X}80.dat`) :
    chaque bloc "Product=...\\nFeature=...\\nEsn=\"{ESN}\"\\n..." répète le même
    ESN - un fichier de licence Huawei ne couvre qu'une seule baie.
    """
    with open(license_file_path, "r", encoding="ascii", errors="ignore") as f:
        text = f.read()
    return set(re.findall(r'Esn="?([0-9A-Za-z]+)"?', text))


def find_license_file_for_esn(esn, candidate_paths):
    """Parmi plusieurs fichiers de licence candidats, retourne le chemin de
    celui qui couvre l'ESN donné (ESN = baie.get_system_info()["ID"]), ou
    None si aucun ne correspond.
    """
    for path in candidate_paths:
        if esn in extract_license_esns(path):
            return path
    return None


class DoradoAPI:
    TIMEOUT = (10, 180)  # (connexion, lecture) en secondes

    def __init__(self, ip, user, password, port=8088, verify_ssl=False, scope=0):
        self.root_url = f"https://{ip}:{port}/deviceManager/rest"
        self.v2_root_url = f"https://{ip}:{port}/api/v2"
        self.user = user
        self.password = password
        self.scope = scope
        self.verify_ssl = verify_ssl
        self.session = requests.Session()
        self.session.verify = verify_ssl
        # Délai par défaut : sans lui, une session coupée par un changement
        # d'IP de management (paquets perdus, pas de RST) bloque indéfiniment.
        _request = self.session.request
        self.session.request = lambda method, url, **kw: _request(method, url, **{"timeout": self.TIMEOUT, **kw})
        self.ibase_token = None
        self.device_id = None
        self.base_url = None  # = f"{root_url}/{device_id}", fixé après login()

    # ------------------------------------------------------------------
    # Session / authentification
    # ------------------------------------------------------------------
    def login(self):
        url = f"{self.root_url}/xx/sessions"
        payload = {"username": self.user, "password": self.password, "scope": self.scope}
        resp = self.session.post(url, json=payload, verify=self.verify_ssl)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error", {}).get("code", 0) != 0:
            raise DoradoAPIError(f"Echec login: {data['error']}")

        self.ibase_token = data["data"]["iBaseToken"]
        self.device_id = data["data"]["deviceid"]
        self.base_url = f"{self.root_url}/{self.device_id}"

        self.session.headers.update({"iBaseToken": self.ibase_token})
        return data["data"]

    def check_default_user_init(self):
        """GET check_default_user_init - vérifie si le mot de passe du
        compte par défaut a déjà été initialisé (utile juste après un
        factory reset). CONFIRMÉ par la doc officielle REST (section
        3.1.16) : "Before the first login, you need to run this interface
        to check whether the default user password has been initialized.
        If the password has not been initialized, you need to use an
        empty password for the first login." Pas besoin d'être loggé.

        Retourne {"isPasswordInitialized": "true"/"false", "defaultUserName": ... (si false)}.
        """
        url = f"{self.root_url}/xxxxx/check_default_user_init"
        resp = self.session.get(url, verify=self.verify_ssl)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error", {}).get("code", 0) != 0:
            raise DoradoAPIError(f"check_default_user_init -> {data['error']}")
        return data.get("data")

    def login_initial_password_state(self, username="admin"):
        """POST /login (PAS /xx/sessions comme login() normal) avec mot de
        passe vide - CONFIRMÉ par la doc officielle REST (section 3.1.44),
        à utiliser uniquement juste après un factory reset quand le compte
        par défaut n'a pas encore de mot de passe (accountstate=9 dans la
        réponse = "the device is in the first login state and the
        password needs to be initialized").

        Contrairement à login() : ne fixe PAS self.device_id/self.base_url
        (le deviceid renvoyé est une chaîne vide dans cet état, cf doc :
        "If the password status is not normal and the returned deviceId is
        an empty string, use any characters ('xxx' is recommended) to
        replace deviceId in the APIs for querying security policies and
        changing passwords"). Seul self.ibase_token est positionné, pour
        pouvoir enchaîner avec initialize_user_pwd().

        Retourne la réponse complète (dict), notamment "accountstate".
        """
        url = f"{self.root_url}/xxxxx/login"
        payload = {"username": username, "password": "", "scope": "0", "isEncrypt": False}
        resp = self.session.post(url, json=payload, verify=self.verify_ssl)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error", {}).get("code", 0) != 0:
            raise DoradoAPIError(f"login_initial_password_state -> {data['error']}")
        info = data["data"]
        self.ibase_token = info["iBaseToken"]
        self.session.headers.update({"iBaseToken": self.ibase_token})
        self.session.cookies.set("__IBASE_TOKEN__", self.ibase_token)
        return info

    def initialize_user_pwd(self, user_id, new_password, old_password=""):
        """PUT user/{id} avec PASSWORD/OLDPASSWORD - fixe le mot de passe
        initial d'un compte juste après un factory reset. CONFIRMÉ EN
        CONDITIONS RÉELLES le 2026-10-09 sur la baie de lab 10.0.10.101
        (après factory reset + power-on), roundtrip complet jusqu'au login
        normal réussi.

        Nécessite un iBaseToken valide obtenu via
        login_initial_password_state() (PAS un login() normal).

        Piste initialement suivie et abandonnée : section 3.1.42
        "initialize_user_pwd/{id}" de la doc officielle REST, avec un champ
        IMPORTANTPSW ("Super administrator password"). Toujours rejeté en
        test réel (code 50331651 "incorrect parameter" avec IMPORTANTPSW="",
        code 1077987866 "password is incorrect" avec IMPORTANTPSW=
        new_password ou ="Admin@storage" comme dans l'exemple officiel) :
        cet endpoint attend le mot de passe RÉEL du super admin déjà
        authentifié qui réinitialise le mot de passe d'un AUTRE compte - pas
        notre cas d'usage (auto-bootstrap, aucun mot de passe n'existe
        encore).

        Le bon mécanisme est en fait section 3.1.58 "Interface for
        Modifying User Information" (PUT user/{id}), qui documente
        explicitement : "The super administrator can change its own
        password [...] using OLDPASSWORD". OLDPASSWORD="" correspond bien à
        l'état "aucun mot de passe" (cohérent avec le mot de passe vide
        utilisé pour login_initial_password_state()).
        """
        url = f"{self.root_url}/xxx/user/{user_id}"
        payload = {"PASSWORD": new_password, "OLDPASSWORD": old_password}
        resp = self.session.put(url, json=payload, verify=self.verify_ssl)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error", {}).get("code", 0) != 0:
            raise DoradoAPIError(f"initialize_user_pwd -> {data['error']}")
        return data.get("data")

    def logout(self):
        if not self.device_id:
            return
        self._request("delete", "sessions")
        self.ibase_token = None
        self.device_id = None
        self.base_url = None

    def __enter__(self):
        self.login()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.logout()

    # ------------------------------------------------------------------
    # Requête générique
    # ------------------------------------------------------------------
    def _request(self, method, path, **kwargs):
        url = f"{self.base_url}/{path.lstrip('/')}"
        resp = self.session.request(method, url, verify=self.verify_ssl, **kwargs)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error", {}).get("code", 0) != 0:
            raise DoradoAPIError(f"{method} {path} -> {data['error']}")
        return data.get("data")

    def _v2_request(self, method, path, **kwargs):
        """Comme _request mais pour les endpoints `/api/v2/...` (pas de
        {device_id} dans l'URL, clé `result` au lieu de `error` dans la
        réponse - cf create_storage_pool). Confirmé par la doc officielle
        PDF, non testé en écriture (async/task-based, destructeur sur une
        baie n'ayant qu'un seul pool).
        """
        url = f"{self.v2_root_url}/{path.lstrip('/')}"
        resp = self.session.request(method, url, verify=self.verify_ssl, **kwargs)
        resp.raise_for_status()
        data = resp.json()
        if data.get("result", {}).get("code", 0) != 0:
            raise DoradoAPIError(f"{method} {path} -> {data['result']}")
        return data.get("data")

    # ==================================================================
    # Lecture / inventaire (confirmé par exploration GET sur 10.0.10.101)
    # ==================================================================
    def get_system_info(self):
        return self._request("get", "system/")

    def get_storage_pools(self):
        return self._request("get", "storagepool")

    def get_disk_pools(self):
        """Vue disques/RAID du(des) pool(s) - même ID que get_storage_pools()."""
        return self._request("get", "DISKPOOL")

    def get_disks(self):
        return self._request("get", "disk")

    def get_controllers(self):
        return self._request("get", "controller")

    def get_intf_modules(self):
        """Cartes d'interface (IOM) réellement présentes - LOCATION
        `CTE0.A.IOM0`, ELABEL avec Model/Description (ex. "4 ports SmartIO
        I/O module(SFP+,10Gb ETH)"). Confirmé le 2026-10-16."""
        return self._request("get", "intf_module") or []

    def get_backup_powers(self):
        return self._request("get", "backup_power") or []

    def get_power_supplies(self):
        return self._request("get", "power") or []

    def get_dns(self):
        return self._request("get", "DNS_Server")

    def get_eth_ports(self):
        return self._request("get", "eth_port")

    def get_fc_ports(self):
        return self._request("get", "fc_port")

    def get_iscsi_tgt_ports(self):
        return self._request("get", "iscsi_tgt_port")

    def get_iscsi_initiators(self):
        return self._request("get", "iscsi_initiator")

    def get_remote_devices(self):
        return self._request("get", "remote_device")

    def get_hypermetro_domains(self):
        return self._request("get", "HyperMetroDomain")

    def get_quorum_servers(self):
        return self._request("get", "QuorumServer")

    def create_quorum_server(self, name, server_ip_a, server_port_a=30002,
                              description="", server_ip_b=None, server_port_b=None):
        """POST QuorumServer - CONFIRMÉ en écriture le 2026-10-16 (succès du
        premier coup, exemple officiel du PDF section 4.6.99 reproduit tel
        quel). `server_ip_a` doit être l'IP d'écoute du conteneur Quorum
        (configurée côté conteneur via `qsadmin` : `add server_ip
        ip=...`), port par défaut 30002.

        RUNNINGSTATUS retourné reste à "28" (offline) jusqu'à ce que la
        chaîne de certificats (export/signature/import/activate) soit en
        place entre la baie et le quorum - normal à ce stade.
        """
        payload = {
            "NAME": name,
            "SERVERIPA": server_ip_a,
            "SERVERPORTA": server_port_a,
        }
        if description:
            payload["DESCRIPTION"] = description
        if server_ip_b:
            payload["SERVERIPB"] = server_ip_b
        if server_port_b:
            payload["SERVERPORTB"] = server_port_b
        return self._request("post", "QuorumServer", json=payload)

    def get_quorum_server_links(self):
        return self._request("get", "QuorumServerLink")

    def create_quorum_server_link(self, quorum_server_id, controller, quorum_server_ip):
        """POST QuorumServerLink (doc section 4.6.100) - CONFIRMÉ en écriture
        le 2026-10-16 : lien TLS mutuel entre le port MGMT d'un contrôleur
        ('A' ou 'B') et le quorum. Échoue en `1077675271 "Authentication
        fails."` tant que la baie ET le quorum (son propre cert serveur
        compris) ne sont pas signés par la même CA, ou si l'ESN de la baie
        n'est pas dans la whitelist du quorum - cf PROGRESS.md §16.11.
        """
        port = self.get_management_eth_port(controller)
        if port is None:
            raise DoradoAPIError(f"Port MGMT du contrôleur {controller} introuvable")
        return self._request(
            "post",
            "QuorumServerLink",
            json={
                "PARENTTYPE": 15363,
                "PARENTID": quorum_server_id,
                "LOCALCONTROLLERID": f"0{controller}",
                "LOCALPORTID": port["ID"],
                "QUORUMSERVERIP": quorum_server_ip,
            },
        )

    def associate_quorum_server_to_domain(self, domain_id, quorum_server_id):
        """POST HyperMetroDomain/CREATE_ASSOCIATE (doc section 4.6.25) -
        rattache le quorum server au domaine HyperMetro (passe le domaine en
        mode arbitrage par quorum). Nécessite un QuorumServerLink actif."""
        return self._request(
            "post",
            "HyperMetroDomain/CREATE_ASSOCIATE",
            json={"ID": domain_id, "ASSOCIATEOBJID": quorum_server_id},
        )

    def get_users(self):
        return self._request("get", "user")

    def get_roles(self):
        return self._request("get", "role")

    def get_management_eth_port(self, controller):
        """controller: 'A' à 'D'. Retourne l'eth_port NAME=MGMT du contrôleur (None s'il n'existe pas)."""
        for p in self.get_eth_ports():
            if p.get("NAME") == "MGMT" and p.get("LOCATION") == f"CTE0.{controller}.MGMT":
                return p
        return None

    # ==================================================================
    # Storage pool
    # ==================================================================
    def create_storage_pool(self, name, use_all_disks=True, raid_level=None):
        """POST /api/v2/storagepool/ (noter : base URL différente, PAS
        deviceManager/rest !) - CONFIRMÉ par la doc officielle PDF "OceanStor
        Dorado REST Interface Reference" section 3.4.107. Opération
        **asynchrone** : la réponse contient un `taskId`, pas le pool créé
        directement (endpoint de suivi de tâche non identifié dans la doc
        consultée).

        Testé le 2026-10-07 (autorisé à casser le pool existant du lab) :
        la création elle-même fonctionne mécaniquement (accepte la requête,
        renvoie un vrai taskId suivable via `GET /api/v2/task/{id}`) mais
        n'a pu être vérifiée de bout en bout sur CETTE baie, car la
        suppression préalable du pool existant échoue systématiquement -
        cf `delete_storage_pool` pour le détail. Sans rapport avec le cas
        d'usage réel du projet (baie neuve d'usine = aucun pool au départ,
        donc pas de suppression nécessaire avant le premier create).
        """
        payload = {"name": name, "disks": {"all": use_all_disks}}
        if raid_level is not None:
            payload["raidLevel"] = raid_level
        # SANS slash final : testé le 2026-10-09, "storagepool/" (avec
        # slash, comme écrit littéralement dans le PDF) renvoie un 404 HTTP
        # sur POST (alors que GET répond 200 avec juste "no permission") -
        # mauvais routage côté baie avec le slash, pas un problème de droits.
        return self._v2_request("post", "storagepool", json=payload)

    def get_v2_task(self, task_id):
        """GET /api/v2/task/{id} - suivi d'une tâche asynchrone /api/v2/
        (ex. create_storage_pool). Confirmé le 2026-10-07 (doc officielle
        section 3.20.15)."""
        return self._v2_request("get", f"task/{task_id}")

    def wait_v2_task(self, task_id, timeout=120, poll_interval=2):
        """Poll get_v2_task() jusqu'à ce que taskStatus quitte l'état
        "wait"/"executing" (succès/échec) ou que `timeout` secondes soient écoulées.
        Retourne la dernière réponse de get_v2_task()."""
        import time

        deadline = time.time() + timeout
        while time.time() < deadline:
            info = self.get_v2_task(task_id)
            status = info.get("taskStatus") if isinstance(info, dict) else None
            if status and status not in ("wait", "executing", "running"):
                return info
            time.sleep(poll_interval)
        raise DoradoAPIError(f"wait_v2_task: timeout en attendant la tâche {task_id}")

    def delete_storage_pool(self, pool_id):
        """DELETE /api/v2/storagepool/{id} - doc officielle section 3.4.132.
        Asynchrone (taskId). deeplyDelete="no" par défaut (pas d'effacement
        sécurisé des données, inutile en lab).

        ATTENTION - testé le 2026-10-07 sur 10.0.10.101 (seul pool de la
        baie, StoragePool001) : la requête est bien acceptée (vrai taskId
        généré, suivable via GET /api/v2/task/{id}) mais la tâche échoue
        systématiquement à l'étape 3/5, y compris après avoir retiré le
        mapping hôte et supprimé le LUN qui l'occupait (plus aucun LUN,
        aucune mapping view, pool sain à 100% de capacité libre - vérifié).
        Aucun détail d'erreur exposé (GET alarm/currentalarm vide, pas
        d'endpoint de log d'opérations trouvé dans la doc PDF consultée).

        Hypothèse la plus probable : la baie refuse de supprimer son UNIQUE
        pool restant (règle métier interne de l'architecture Dorado V6, qui
        a besoin d'au moins un pool une fois le système initialisé) - sans
        rapport avec le cas d'usage réel du projet, où la baie cible est
        neuve d'usine et n'a jamais eu de pool à supprimer. Donc non
        bloquant pour l'automatisation visée ; à revérifier seulement si un
        jour il faut vraiment supprimer un pool existant (ex: reconfiguration).
        """
        return self._v2_request("delete", f"storagepool/{pool_id}")

    # ==================================================================
    # Licence
    # ==================================================================
    def import_license(self, license_file_path):
        """Importe ET active un fichier de licence. Deux étapes CONFIRMÉES
        en écriture sur la baie réelle le 2026-10-10 :

        1. `POST file/license/Upload` (multipart) - stage le fichier comme
           "licence inactive" (`GET license/inactivelicense`). Endpoint
           trouvé dans la doc PDF "OceanStor Dorado V700R001C30 REST
           Interface Reference (For Engineers)" section 3.3.103 - champ
           multipart `UPLOAD_FILE` (pas `file[]`) + `iBaseToken` qui doit
           être envoyé **dans le corps du formulaire multipart**, en plus
           du header/cookie habituel.
        2. `activate_license()` - sans cette étape, l'upload répond
           `HTTP 200` (succès trompeur) mais la licence reste inactive
           indéfiniment : `show license`/`show license_active` en CLI et
           `GET license/activelicense` en REST répondent tous "le fichier
           de licence n'existe pas", malgré un fichier valide et bien
           présent côté `license/inactivelicense`. C'est cette 2e étape,
           absente jusqu'ici, qui expliquait le blocage des sessions
           précédentes (cf PROGRESS.md section 8.3/9).
        """
        with open(license_file_path, "rb") as f:
            content = f.read()
        import os

        headers = dict(self.session.headers)
        headers.pop("Content-Type", None)
        files = {"UPLOAD_FILE": (os.path.basename(license_file_path), content, "application/octet-stream")}
        data = {"iBaseToken": self.ibase_token}
        url = f"{self.base_url}/file/license/Upload"
        resp = self.session.post(url, files=files, data=data, headers=headers, verify=self.verify_ssl)
        resp.raise_for_status()
        if resp.text:
            body = resp.json()
            if body.get("error", {}).get("code", 0) != 0:
                raise DoradoAPIError(f"import_license -> {body['error']}")
        return self.activate_license()

    def activate_license(self):
        """PUT license - active le fichier de licence précédemment uploadé
        (staging via `import_license()`/`file/license/Upload`). Documenté
        dans le PDF "OceanStor Dorado 6.1.8 REST Interface Reference"
        section 4.3.3 "Interface for Activating a License File", marqué
        HighRisk ("écrase la licence précédente"). CONFIRMÉ en écriture le
        2026-10-10 : réponse `{"LicenseActiveResult": 0}`, vérifié via
        `get_active_license()` (toutes les fonctionnalités passent à
        l'état "1" = valide) et indépendamment via le CLI `show license`.
        """
        return self._request("put", "license")

    def get_active_license(self):
        """GET license/activelicense - licence actuellement active (celle
        qui compte réellement). Renvoie une erreur `DoradoAPIError` tant
        qu'aucune licence n'a été activée (`activate_license()`), même si
        un fichier est déjà uploadé/staged (cf `get_inactive_license()`).
        Confirmé le 2026-10-10 - remplace `get_license_features()` /
        `GET license/feature`, endpoint non documenté dans la doc 6.1.8 et
        qui renvoyait systématiquement `[]` sur cette baie.
        """
        return self._request("get", "license/activelicense")

    def get_inactive_license(self):
        """GET license/inactivelicense - fichier de licence uploadé mais
        pas encore activé (état intermédiaire entre `import_license()` et
        `activate_license()`). Confirmé le 2026-10-10.
        """
        return self._request("get", "license/inactivelicense")

    def get_license_feature_names(self):
        """GET license/feature -> {FeatureId: nom}. Répond sur 6.1.8 une
        fois une licence active (constaté le 2026-10-16) :
        [{"HyperSnap": 1, "id": 2}, ...] - sert à nommer les FeatureId de
        `get_active_license()`."""
        names = {}
        for item in self._request("get", "license/feature") or []:
            fid = item.get("id")
            name = next((k for k in item if k != "id"), None)
            if fid is not None and name:
                names[str(fid)] = name
        return names

    def get_license_features(self):
        """Alias conservé pour compatibilité (utilisé par
        `backup_config.py`) - délègue à `get_active_license()`.
        L'ancien endpoint `GET license/feature` n'est pas documenté dans
        la doc 6.1.8 et renvoyait systématiquement `[]` sur cette baie.
        """
        return self.get_active_license()

    # ==================================================================
    # NTP / DNS
    # ==================================================================
    def set_ntp(self, ntp_servers):
        """PUT ntp_client_config - CONFIRMÉ en écriture le 2026-10-07 (roundtrip
        testé et revert OK). Trouvé dans la doc officielle PDF "OceanStor
        Dorado REST Interface Reference" section 3.3.269 - le nom de
        ressource réel est `ntp_client_config` (famille `CMO_SYS_*`, jamais
        deviné par force brute). Max 2 adresses, séparées par virgule.

        ntp_servers: liste de 1-2 str (IP ou nom de domaine).
        """
        return self._request(
            "put",
            "ntp_client_config",
            json={
                "CMO_SYS_NTP_CLNT_CONF_SWITCH": "1",
                "CMO_SYS_NTP_CLNT_CONF_SERVER_IP": ",".join(ntp_servers),
            },
        )

    def get_ntp(self):
        return self._request("get", "ntp_client_config")

    def get_timezone(self):
        """GET system_timezone -> nom long (ex. "Europe/Paris"), doc 6.1.8 4.3.175."""
        data = self._request("get", "system_timezone")
        if isinstance(data, list):
            data = data[0] if data else {}
        return (data or {}).get("CMO_SYS_TIME_ZONE_NAME") or ""

    def set_timezone(self, name):
        """PUT system_timezone {"CMO_SYS_TIME_ZONE_NAME"}, doc 6.1.8 4.3.106."""
        return self._request("put", "system_timezone", json={"CMO_SYS_TIME_ZONE_NAME": name})

    def set_dns(self, dns_servers):
        """PUT DNS_Server {"ADDRESS": '["a.b.c.d", ...]'} - confirmé en écriture
        sur 10.0.10.101 le 2026-10-07 (roundtrip testé et revert OK).
        dns_servers: liste de str, ex. ["8.8.8.8", "1.1.1.1"].
        """
        return self._request("put", "DNS_Server", json={"ADDRESS": json.dumps(dns_servers)})

    # ==================================================================
    # Interfaces de management
    # ==================================================================
    def get_management_lif(self, controller):
        """LIF de management (ROLE=6) portée par le port MGMT du contrôleur
        (ex. CTE0.A.MGMT.V4), None si absente."""
        home = f"CTE0.{controller}.MGMT"
        return next((l for l in self.get_lifs() or []
                     if l.get("HOMEPORTNAME") == home and str(l.get("ROLE")) == "6" and l.get("IPV4ADDR")), None)

    def set_management_ip(self, controller, ip, mask, gateway=None, read_timeout=None):
        """Change l'IP de management d'un contrôleur : PUT lif sur sa LIF de
        management (doc REST 6.1.8, 4.3.85 « Modifying a Logical Port »).

        La LIF est désignée par NAME (avec ID, NAME serait un renommage) et
        ADDRESSFAMILY=0 est obligatoire dès qu'une adresse change (sinon
        « The entered parameter is incorrect »). Validé en écriture le
        2026-12-08 sur 10.0.10.101 (6.1.8) : A et B déplacés puis remis par le
        déroulé. La baie refuse tout changement tant qu'un lien quorum
        HyperMetro part de cette LIF (« The port has been used by other
        services », cf management_lif_users()). Repli sur eth_port (sans passerelle, absente
        de cette interface) si la baie n'expose pas de LIF de management.

        ATTENTION : exécuter ceci sur le contrôleur par lequel on est
        actuellement connecté coupe la session en cours (changement d'IP =
        la connexion TCP tombe). Prévoir une reconnexion sur la nouvelle IP
        ensuite, ou faire cette opération en dernier dans le workflow.
        Passer alors `read_timeout` court (ex. 20 s) : la réponse n'arrive
        jamais et le délai de lecture par défaut (180 s) serait attendu en vain.
        """
        extra = {"timeout": (self.TIMEOUT[0], read_timeout)} if read_timeout else {}
        lif = self.get_management_lif(controller)
        payload = {"IPV4ADDR": ip, "IPV4MASK": mask}
        if gateway is not None:
            payload["IPV4GATEWAY"] = gateway
        if lif is not None:
            return self._request("put", "lif", json={"NAME": lif["NAME"], "ADDRESSFAMILY": 0, **payload}, **extra)
        port = self.get_management_eth_port(controller)
        if port is None:
            raise DoradoAPIError(f"Port MGMT introuvable pour le contrôleur {controller}")
        return self._request("put", f"eth_port/{port['ID']}",
                             json={"ID": port["ID"], "IPV4ADDR": ip, "IPV4MASK": mask}, **extra)

    def management_lif_users(self, controller):
        """Services qui empêchent de changer l'IP de management du contrôleur :
        liens quorum HyperMetro partant de sa LIF de management."""
        lif = self.get_management_lif(controller)
        if lif is None:
            return []
        try:
            links = self.get_quorum_server_links() or []
        except DoradoAPIError:
            return []
        return [f"lien quorum vers {l.get('QUORUMSERVERIP')}" for l in links
                if lif["NAME"] in (l.get("lifPortName"), l.get("LOCALPORTNAME"))]

    # ==================================================================
    # Interfaces de service (iSCSI / NFS / CIFS / FC)
    # ==================================================================
    # Protocoles pour SUPPORTPROTOCOL (lif), bitmask - doc officielle 3.3.56
    PROTOCOL_NFS = 1
    PROTOCOL_CIFS = 2
    PROTOCOL_ISCSI = 4
    PROTOCOL_FC = 8

    DEFAULT_LIF_MTU = 9000

    def set_eth_port_mtu(self, location, mtu):
        """PUT eth_port/{ID} {"MTU": mtu} sur le port physique LOCATION
        (ex. `CTE0.A.IOM0.P1`). Doc 6.1.8 §4.3.95, plage [1280,9000].

        Le MTU n'est pas un attribut du `lif` (absent de §4.3.43/§4.3.85) :
        il se règle sur le port d'accueil, donc toutes les LIF d'un même
        port partagent ce MTU. Ne fait rien si le port y est déjà.
        Retourne le MTU précédent.
        """
        mtu = int(mtu)
        if not 1280 <= mtu <= 9000:
            raise DoradoAPIError(f"MTU {mtu} hors plage [1280,9000]")
        port = next((p for p in self.get_eth_ports() if p.get("LOCATION") == location), None)
        if port is None:
            raise DoradoAPIError(f"Port Ethernet {location} introuvable")
        previous = int(port.get("MTU") or 0)
        if previous != mtu:
            self._request("put", f"eth_port/{port['ID']}", json={"MTU": mtu})
        return previous

    def create_service_port(self, name, controller, port_name, ip, mask, protocol,
                             iom="IOM0", gateway="", mtu=DEFAULT_LIF_MTU):
        """POST lif - CONFIRMÉ en écriture le 2026-10-07 (créé puis supprimé
        proprement sur CTE0.A.IOM0.P0 avec protocol=PROTOCOL_ISCSI).

        Trouvé dans la doc officielle PDF section 3.3.56 "Interface for
        Creating a Logical Port" : c'est le vrai mécanisme pour les
        interfaces de service iSCSI/NFS/CIFS (le port physique `eth_port`
        n'est que le support physique ; le "logical port"/LIF est l'objet
        IP qui porte le protocole et le failover). ROLE=2 (service) par
        défaut. SUPPORTPROTOCOL : iSCSI=4, NFS=1, CIFS=2, NFS+CIFS=3.

        FC : pas de LIF ni d'IP à configurer, les `fc_port` sont actifs dès
        le câblage (zoning/host mapping, hors scope de cette méthode).

        `iom=None` pour un port 10 Gb onboard de la carte mère (pas de
        carte IOM, LOCATION du type `CTE0.A.P4` au lieu de
        `CTE0.A.IOM0.P4` - cf hardware_layout.py `_ONBOARD_PORT_RE`).

        `mtu` (9000 par défaut) est appliqué au port physique d'accueil avant
        la création de la LIF (cf set_eth_port_mtu) ; `mtu=None` le laisse tel quel.
        """
        home_port = f"CTE0.{controller}.{iom}.{port_name}" if iom else f"CTE0.{controller}.{port_name}"
        if mtu:
            self.set_eth_port_mtu(home_port, mtu)
        payload = {
            "NAME": name,
            "ADDRESSFAMILY": 0,
            "HOMEPORTTYPE": 1,  # port Ethernet physique
            "HOMEPORTNAME": home_port,
            "IPV4ADDR": ip,
            "IPV4MASK": mask,
            "SUPPORTPROTOCOL": protocol,
        }
        if gateway:
            payload["IPV4GATEWAY"] = gateway
        return self._request("post", "lif", json=payload)

    def delete_lif(self, name):
        return self._request("delete", "lif", json={"NAME": name})

    def get_lifs(self):
        """GET lif - liste les interfaces logiques (LIF) déjà créées,
        utilisé pour déduire le rôle actuellement assigné à un port
        physique (cf `app/hardware_layout.py`)."""
        return self._request("get", "lif")

    # ==================================================================
    # Interfaces de réplication
    # ==================================================================
    def create_replication_port(self, name, controller, port_name, ip, mask,
                                 iom="IOM0", gateway="", mtu=DEFAULT_LIF_MTU):
        """POST lif avec ROLE=4 (réplication) - même mécanisme que
        create_service_port (doc officielle 3.3.56), ROLE explicite cette
        fois car différent du défaut (2: service). Non testé en écriture
        avec ROLE=4 spécifiquement (seul ROLE par défaut/service a été
        testé en direct), mais mécanisme `lif` lui-même confirmé.

        `iom=None` pour un port onboard, `mtu` : cf create_service_port.
        """
        home_port = f"CTE0.{controller}.{iom}.{port_name}" if iom else f"CTE0.{controller}.{port_name}"
        if mtu:
            self.set_eth_port_mtu(home_port, mtu)
        payload = {
            "NAME": name,
            "ADDRESSFAMILY": 0,
            "HOMEPORTTYPE": 1,
            "HOMEPORTNAME": home_port,
            "IPV4ADDR": ip,
            "IPV4MASK": mask,
            "ROLE": 4,
        }
        if gateway:
            payload["IPV4GATEWAY"] = gateway
        return self._request("post", "lif", json=payload)

    # ==================================================================
    # Remote device (HyperMetro)
    # ==================================================================
    def create_remote_device_account(self, username, password):
        """POST user {"NAME", "PASSWORD", "ROLEID": "12", "USERGROUP": "", "SCOPE": "0"}.

        Confirmé en écriture le 2026-10-07 (créé puis supprimé proprement
        sur 10.0.10.101). ROLEID doit être la *string* "12" (le rôle
        "Remote device administrator") ; USERGROUP et SCOPE sont requis
        même vides/à "0", sinon erreur -50331651 "paramètre incorrect".
        """
        return self._request(
            "post",
            "user",
            json={
                "NAME": username,
                "PASSWORD": password,
                "ROLEID": "12",
                "USERGROUP": "",
                "SCOPE": "0",
            },
        )

    def delete_user(self, username):
        return self._request("delete", f"user/{username}")

    def create_remote_device(self, remote_ip, username, password, link_type="IP",
                              local_lif_name=None):
        """POST remotedevice - CONFIRMÉ en écriture le 2026-10-16 (succès
        réel sur 10.0.10.101, capture HAR du GUI DeviceManager).

        Le PDF officiel (section 4.6.118) documente le champ IP distante
        comme `ISCSILINKREMOTEIP`, mais ce n'est PAS ce qu'envoie le GUI sur
        ce firmware (6.1.8.SPH50) : le champ réel est `REMOTEIP`. La doc est
        fausse sur ce point - se fier au payload capturé, pas au PDF.

        Payload exact confirmé par capture HAR :
        {"ARRAYTYPE":"1","LINKTYPE":2,"ISCSILINK_REMOTEUSERNAME":...,
         "ISCSILINK_REMOTEPASSWORD":...,"FASTWRITEENABLED":false,
         "LIF_PORT_NAME":"replication_A_P4","REMOTEIP":"192.168.1.2"}

        Remarques sur le typage (probablement non strict côté serveur mais
        on reproduit l'exact comportement du GUI) : ARRAYTYPE est une
        string ("1"), LINKTYPE est un int (2).

        remote_ip doit être une IP d'interface de réplication (pas de
        management). local_lif_name est le NAME de la LIF de réplication
        locale (ex. "replication_A_P4"), pas un ID de port/contrôleur.

        link_type: "IP" (iSCSI/IP, utilise remote_ip + identifiants) ou
        "FC" (découverte automatique via le lien FC déjà zoné, remote_ip
        ignoré). ARRAYTYPE=1 (remplication) dans les deux cas.
        """
        payload = {
            "ARRAYTYPE": "1",
            "ISCSILINK_REMOTEUSERNAME": username,
            "ISCSILINK_REMOTEPASSWORD": password,
        }
        if link_type.upper() == "FC":
            payload["LINKTYPE"] = 0
            payload["FCLINKID"] = "0"
        else:
            payload["LINKTYPE"] = 2
            payload["FASTWRITEENABLED"] = False
            payload["REMOTEIP"] = remote_ip
            if local_lif_name is not None:
                payload["LIF_PORT_NAME"] = local_lif_name
        return self._request("post", "remotedevice", json=payload)

    def remote_execute(self, remote_device_id, method, resource_path, body=None):
        """POST /api/v2/remote_execute - proxy une requête REST à travers un
        remote device déjà connecté, exécutée sur l'array DISTANT (c'est le
        mécanisme utilisé par le GUI DeviceManager pour piloter l'array
        distant sans s'y connecter séparément). CONFIRMÉ en écriture le
        2026-10-16 (capture HAR du GUI, utilisé pour créer un repportgroup
        côté distant).

        `resource_path` est le chemin relatif (ex. "repportgroup"), inséré
        dans un gabarit "/deviceManager/rest/xxx/{resource_path}" - le
        "xxx" est un placeholder littéral attendu par cet endpoint (pas une
        vraie valeur à substituer, confirmé par la capture).

        Particularité : la réponse de /api/v2/remote_execute porte la clé
        d'erreur "error" (comme les endpoints deviceManager/rest normaux),
        pas "result" comme les autres endpoints /api/v2/ - donc on
        n'utilise pas _v2_request ici.
        """
        payload = {
            "device_id": str(remote_device_id),
            "url": f"/deviceManager/rest/xxx/{resource_path.lstrip('/')}",
            "method": method.upper(),
            "body": body or {},
        }
        url = f"{self.v2_root_url}/remote_execute"
        resp = self.session.request("post", url, json=payload, verify=self.verify_ssl)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error", {}).get("code", 0) != 0:
            raise DoradoAPIError(f"remote_execute {method} {resource_path} -> {data['error']}")
        return data.get("data")

    def create_rep_port_group(self, name, lif_names):
        """POST repportgroup - groupe de ports de réplication local.
        CONFIRMÉ en écriture le 2026-10-16 (capture HAR). `lif_names` :
        liste des NAME des LIF de réplication (ROLE=4) à regrouper, ex.
        ["replication_A_P4", "replication_A_P5", "replication_B_P4",
        "replication_B_P5"].

        Prérequis pour établir un maillage complet (plusieurs liens) sur
        un remote device via `link_remote_device_port_groups` - un
        `create_remote_device` seul n'établit qu'un lien unique (celui de
        la LIF passée en `local_lif_name`).
        """
        return self._request("post", "repportgroup", json={
            "NAME": name,
            "ETH_LOGICAL_PORT_LIST": ",".join(lif_names),
        })

    def create_remote_rep_port_group(self, remote_device_id, name, lif_names):
        """Équivalent de create_rep_port_group mais exécuté sur l'array
        DISTANT via le proxy `remote_execute` (le remote device doit déjà
        exister). CONFIRMÉ en écriture le 2026-10-16 (capture HAR)."""
        return self.remote_execute(remote_device_id, "post", "repportgroup", body={
            "NAME": name,
            "ETH_LOGICAL_PORT_LIST": ",".join(lif_names),
        })

    def link_remote_device_port_groups(self, remote_device_id, local_group_id, remote_group_id):
        """PUT remote_device/{id} - doc officielle section 4.6.198
        "Interface for Modifying Remote Device Information". CONFIRMÉ en
        écriture le 2026-10-16 (capture HAR) : associer les deux groupes
        de ports de réplication (local + distant, créés via
        create_rep_port_group / create_remote_rep_port_group) établit un
        maillage COMPLET (chaque LIF locale du groupe vers chaque LIF
        distante du groupe - ex. 4x4 = 16 liens), au lieu du lien unique
        créé par create_remote_device().

        Note : ressource `remote_device` (underscore) pour ce PUT, à ne
        pas confondre avec `remotedevice` (sans underscore) utilisé par le
        POST de création.
        """
        return self._request("put", f"remote_device/{remote_device_id}", json={
            "LOCAL_REP_PORT_GROUP_ID": str(local_group_id),
            "REMOTE_REP_PORT_GROUP_ID": str(remote_group_id),
        })

    def create_hypermetro_domain(self, name, remote_device_id, remote_device_esn,
                                  remote_device_name, description=""):
        """POST HyperMetroDomain - CONFIRMÉ en écriture le 2026-10-16 (succès
        du premier coup, sur 10.0.10.101, avec un remote device + maillage
        de ports de réplication déjà établis - cf PROGRESS.md section 16).
        Le domaine créé apparaît automatiquement, identique (même ID), des
        deux côtés (`GET HyperMetroDomain` sur baie 1 ET baie 2).
        DOMAINTYPE=1 (AA) : seul mode supporté actuellement.
        """
        return self._request(
            "post",
            "HyperMetroDomain",
            json={
                "NAME": name,
                "DESCRIPTION": description,
                "DOMAINTYPE": 1,
                "REMOTEDEVICES": [
                    {
                        "devId": remote_device_id,
                        "devESN": remote_device_esn,
                        "devName": remote_device_name,
                    }
                ],
            },
        )

    # ==================================================================
    # Certificats Quorum HyperMetro - cf hypermetro.md (implémenté)
    # ==================================================================
    def export_hypermetro_csr(self, key_algorithm=1):
        """GET /certificate/exportpath -> déclenche la génération du CSR côté
        baie et retourne son chemin de téléchargement.

        CONFIRMÉ en écriture par l'utilisateur (session antérieure sur une
        autre machine, retrouvée le 2026-10-16) : ni `POST` ni `PUT` sur
        `certificate/export` (chemin documenté dans hypermetro.md, qui s'est
        avéré FAUX) - le vrai endpoint est un **GET** sur
        **`certificate/exportpath`** (nom de ressource différent, pas juste
        une variante de méthode), avec les paramètres en query string (pas
        en JSON) : `CERTIFICATE_TYPE` et `KEY_ALGORITHM` (1 = RSA probable,
        non confirmé officiellement).

        La réponse ne contient pas de champ "path" mais
        "CERTIFICATE_EXPORT_PATH" (et "CERTIFICATE_CSR_NAME").

        Piège connu : si une génération est déjà en cours (ex. lancée
        manuellement dans le GUI juste avant), la baie renvoie l'erreur
        "The certificate request file is being exported." - attendre
        quelques minutes (verrou interne, libéré automatiquement) et
        réessayer.
        """
        data = self._request(
            "get", "certificate/exportpath",
            params={"CERTIFICATE_TYPE": 3, "KEY_ALGORITHM": key_algorithm},
        )
        return data["CERTIFICATE_EXPORT_PATH"]

    def download_certificate_file(self, path, certificate_type=3):
        """GET /file/certificate - lecture en flux d'octets obligatoire."""
        url = f"{self.base_url}/file/certificate"
        resp = self.session.get(
            url,
            params={"path": path, "certificateType": certificate_type},
            verify=self.verify_ssl,
        )
        resp.raise_for_status()
        return resp.content  # bytes bruts du CSR

    def import_certificate_files(self, signed_cert_bytes, ca_cert_bytes, certificate_type=3):
        """
        POST /file/certificate - upload du certificat signé + de la CA, en
        DEUX requêtes séparées (pas une seule avec deux champs `file[]` -
        confirmé par un script antérieur de l'utilisateur qui fonctionnait :
        une requête avec fileName="CERTIFICATE_NAME" pour le certificat de
        la baie, une seconde avec fileName="CA_CERTIFICATE_NAME" pour la
        CA - ces deux valeurs sont des mots-clés fixes attendus par la
        baie, pas de vrais noms de fichier).

        Pièges connus (cf hypermetro.md + script antérieur) :
          - ne jamais fixer Content-Type: application/json sur cette requête
          - fournir Content-Length exact (payload déjà en mémoire, pas de chunked)
          - champ de formulaire 'file[]' avec mimetype application/x-x509-ca-cert
          - cookies __IBASE_TOKEN__/__DEVICE_ID__ requis EN PLUS du header
            iBaseToken, et leur VALEUR doit inclure des guillemets littéraux
            (`"<token>"`, pas juste le token brut) - confirmé par le script
            antérieur qui fonctionnait.
          - poser ces cookies sur self.session (globalement, comme avant)
            casse silencieusement d'autres endpoints (certificate/export,
            probablement certificate/active) qui renvoient alors une erreur
            générique (-1, HTTP 404) au lieu de la vraie erreur - CONFIRMÉ le
            2026-10-16. Donc on les passe ici en `cookies=` scopés à la
            requête, jamais sur self.session.cookies.
        """
        url = f"{self.base_url}/file/certificate"
        headers = dict(self.session.headers)
        headers.pop("Content-Type", None)
        cookies = {
            "__IBASE_TOKEN__": f'"{self.ibase_token}"',
            "__DEVICE_ID__": f'"{self.device_id}"',
        }

        def _post_file(filename, file_bytes, file_name_param):
            """Le corps de réponse est parfois vide (succès silencieux,
            HTTP 200, Content-Type text/html) malgré un vrai JSON d'erreur
            quand ça échoue - donc on ne considère une erreur que si le
            corps est un JSON parseable avec error.code != 0. Un corps vide
            ou non-JSON + HTTP 200 = succès (confirmé le 2026-10-16)."""
            resp = self.session.post(
                url,
                params={"certificateType": certificate_type, "fileName": file_name_param, "fileType": "crt"},
                files={"file[]": (filename, file_bytes, "application/x-x509-ca-cert")},
                headers=headers, cookies=cookies, verify=self.verify_ssl,
            )
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError:
                return {}
            if data.get("error", {}).get("code", 0) != 0:
                raise DoradoAPIError(f"import_certificate_files ({file_name_param}) -> {data['error']}")
            return data.get("data", {})

        _post_file("storage.crt", signed_cert_bytes, "CERTIFICATE_NAME")
        data2 = _post_file("qs_cacert.crt", ca_cert_bytes, "CA_CERTIFICATE_NAME")
        return data2.get("data")

    def activate_hypermetro_cert(self, certificate_type=3):
        """PUT /certificate/active - validation finale (correspondance clé privée/publique)."""
        return self._request(
            "put", "certificate/active", json={"CERTIFICATE_TYPE": certificate_type}
        )

    # ==================================================================
    # Hosts, groupes de hosts, initiateurs (doc 6.1.8 §4.4.79-82, 95, 136,
    # 142, 144). Le mode d'accès multipath est porté par le host en 6.1.x
    # (accessMode / hyperMetroPathOptimized), pas par l'initiateur.
    # ==================================================================
    OBJ_HOST = 21
    OBJ_HOSTGROUP = 14

    def get_hosts(self):
        return self._request("get", "host", params={"range": "[0-4095]"}) or []

    def create_host(self, name, os_type, access_mode=None, hypermetro_preferred=None, description=""):
        payload = {"NAME": name, "OPERATIONSYSTEM": str(os_type)}
        if description:
            payload["DESCRIPTION"] = description
        if access_mode is not None:
            payload["accessMode"] = str(access_mode)
        if hypermetro_preferred is not None:
            payload["hyperMetroPathOptimized"] = "1" if hypermetro_preferred else "0"
        return self._request("post", "host", json=payload)

    def update_host(self, host_id, **fields):
        return self._request("put", f"host/{host_id}", json=fields)

    def delete_host(self, host_id):
        return self._request("delete", f"host/{host_id}")

    def get_host_groups(self):
        return self._request("get", "hostgroup", params={"range": "[0-4095]"}) or []

    def create_host_group(self, name):
        return self._request("post", "hostgroup", json={"NAME": name})

    def delete_host_group(self, group_id):
        return self._request("delete", f"hostgroup/{group_id}")

    def get_group_hosts(self, group_id):
        """Hosts membres d'un groupe (GET host/associate)."""
        return self._request("get", "host/associate", params={
            "ASSOCIATEOBJTYPE": self.OBJ_HOSTGROUP, "ASSOCIATEOBJID": group_id}) or []

    def add_host_to_group(self, group_id, host_id):
        return self._request("post", "hostgroup/associate", json={
            "ID": group_id, "ASSOCIATEOBJTYPE": self.OBJ_HOST, "ASSOCIATEOBJID": host_id})

    def remove_host_from_group(self, group_id, host_id):
        # doc §4.4.105 : DELETE host/associate (et non hostgroup/associate).
        return self._request("delete", "host/associate", params={
            "ID": group_id, "ASSOCIATEOBJTYPE": self.OBJ_HOST, "ASSOCIATEOBJID": host_id})

    # Initiateurs : `kind` = "iscsi" (IQN) ou "fc" (WWPN, 16 hex).
    _INITIATOR_PATH = {"iscsi": "iscsi_initiator", "fc": "fc_initiator"}

    def get_initiators(self, kind):
        return self._request("get", self._INITIATOR_PATH[kind], params={"range": "[0-4095]"}) or []

    def create_initiator(self, kind, initiator_id, host_id=None):
        payload = {"ID": initiator_id}
        if host_id is not None:
            payload.update(PARENTTYPE=self.OBJ_HOST, PARENTID=host_id)
        return self._request("post", self._INITIATOR_PATH[kind], json=payload)

    def attach_initiator(self, kind, initiator_id, host_id):
        return self._request("put", f"{self._INITIATOR_PATH[kind]}/{initiator_id}", json={
            "ID": initiator_id, "PARENTTYPE": self.OBJ_HOST, "PARENTID": host_id})

    def detach_initiator(self, kind, initiator_id):
        return self._request("put", f"{self._INITIATOR_PATH[kind]}/remove_{kind}_from_host",
                             json={"ID": initiator_id})

    def delete_initiator(self, kind, initiator_id):
        return self._request("delete", f"{self._INITIATOR_PATH[kind]}/{initiator_id}")

    # ==================================================================
    # LUN, groupes de LUN, mappings, paires HyperMetro (doc 6.1.8 §4.4.83,
    # 85-87, 108-109, 157 ; §4.6.117, 131, 241)
    # ==================================================================
    OBJ_LUN = 11
    OBJ_LUNGROUP = 256
    SECTORS_PER_GIB = 1024 ** 3 // 512

    def get_luns(self):
        return self._request("get", "lun", params={"range": "[0-4095]"}) or []

    def create_lun(self, name, pool_id, capacity_sectors, thin=True):
        return self._request("post", "lun", json={
            "NAME": name, "PARENTID": pool_id, "CAPACITY": int(capacity_sectors), "ALLOCTYPE": 1 if thin else 0})

    def delete_lun(self, lun_id):
        return self._request("delete", f"lun/{lun_id}")

    def get_lun_groups(self):
        return self._request("get", "lungroup", params={"range": "[0-4095]"}) or []

    def create_lun_group(self, name):
        return self._request("post", "lungroup", json={"NAME": name})

    def delete_lun_group(self, group_id):
        return self._request("delete", f"lungroup/{group_id}")

    def get_group_luns(self, group_id):
        return self._request("get", "lun/associate", params={
            "ASSOCIATEOBJTYPE": self.OBJ_LUNGROUP, "ASSOCIATEOBJID": group_id, "range": "[0-4095]"}) or []

    def add_lun_to_group(self, group_id, lun_id):
        return self._request("post", "lungroup/associate", json={
            "ID": group_id, "ASSOCIATEOBJTYPE": self.OBJ_LUN, "ASSOCIATEOBJID": lun_id})

    def remove_lun_from_group(self, group_id, lun_id):
        return self._request("delete", "lungroup/associate", params={
            "ID": group_id, "ASSOCIATEOBJTYPE": self.OBJ_LUN, "ASSOCIATEOBJID": lun_id})

    def get_lun_group_mappings(self, group_id):
        """Mappings d'un groupe de LUN (GET mapping/associate)."""
        return self._request("get", "mapping/associate", params={
            "ASSOCIATEOBJTYPE": self.OBJ_LUNGROUP, "ASSOCIATEOBJID": group_id}) or []

    def create_mapping(self, host_group_id, lun_group_id):
        """POST /api/v2/mapping (§4.4.87). La réponse porte `error` comme
        l'API v1 (exemples de la doc), d'où une lecture des deux clés."""
        url = f"{self.v2_root_url}/mapping"
        resp = self.session.post(url, verify=self.verify_ssl,
                                 json={"hostGroupId": str(host_group_id), "lunGroupId": str(lun_group_id)})
        resp.raise_for_status()
        data = resp.json()
        err = data.get("error") or data.get("result") or {}
        if err.get("code", 0) != 0:
            raise DoradoAPIError(f"post v2/mapping -> {err}")
        return data.get("data")

    def delete_mapping(self, host_group_id, lun_group_id):
        return self._request("delete", "mapping", json={
            "hostGroupId": int(host_group_id), "lunGroupId": int(lun_group_id)})

    def get_hypermetro_pairs(self):
        return self._request("get", "HyperMetroPair", params={"range": "[0-4095]"}) or []

    def create_hypermetro_pair(self, domain_id, local_lun_id, remote_lun_id, first_sync=False):
        return self._request("post", "HyperMetroPair", json={
            "DOMAINID": domain_id, "HCRESOURCETYPE": 1, "LOCALOBJID": local_lun_id,
            "REMOTEOBJID": remote_lun_id, "ISFIRSTSYNC": bool(first_sync)})

    def suspend_hypermetro_pair(self, pair_id):
        return self._request("put", "HyperMetroPair/disable_hcpair", json={"ID": pair_id})

    def delete_hypermetro_pair(self, pair_id):
        return self._request("delete", f"HyperMetroPair/{pair_id}")

    # Groupes de cohérence HyperMetro (doc 6.1.8 §4.6.22, 89, 123, 288)
    def get_hypermetro_cgs(self):
        return self._request("get", "HyperMetro_ConsistentGroup", params={"range": "[0-4095]"}) or []

    def create_hypermetro_cg(self, name, domain_id):
        return self._request("post", "HyperMetro_ConsistentGroup", json={"NAME": name, "DOMAINID": domain_id})

    def delete_hypermetro_cg(self, cg_id):
        return self._request("delete", f"HyperMetro_ConsistentGroup/{cg_id}", params={"ISLOCALDELETE": "false"})

    def add_pair_to_hypermetro_cg(self, cg_id, pair_id):
        return self._request("post", "hyperMetro/associate/pair", json={"ID": cg_id, "ASSOCIATEOBJID": pair_id})

    def remove_pair_from_hypermetro_cg(self, cg_id, pair_id):
        return self._request("delete", "hyperMetro/associate/pair", params={"ID": cg_id, "ASSOCIATEOBJID": pair_id})

    def sync_hypermetro_cg(self, cg_id):
        return self._request("put", "HyperMetro_ConsistentGroup/sync", json={"ID": cg_id})

    def suspend_hypermetro_cg(self, cg_id):
        # PRIORITYSTATIONTYPE 0 : la baie préférée reste active (exemple doc : "1").
        return self._request("put", "HyperMetro_ConsistentGroup/stop", json={"ID": cg_id, "PRIORITYSTATIONTYPE": "0"})

    # ==================================================================
    # HyperReplication : paires de réplication distante et groupes de
    # cohérence (doc 6.1.8 §4.6.27, 90, 101, 124, 135, 248, 293, 310-312,
    # 321-323)
    # ==================================================================
    REPLICATION_SYNC = "1"
    REPLICATION_ASYNC = "2"

    def get_replication_pairs(self):
        return self._request("get", "REPLICATIONPAIR", params={"range": "[0-4095]"}) or []

    def create_replication_pair(self, local_lun_id, remote_device_id, remote_lun_id, mode, period_s=None,
                                data_consistent=False):
        """`mode` "1" synchrone / "2" asynchrone ; en asynchrone, période
        `period_s` après la fin de chaque synchronisation (SYNCHRONIZETYPE 3).
        `data_consistent` (ISDATASYNC) évite la synchronisation initiale :
        à réserver à des LUN neuves des deux côtés."""
        payload = {"LOCALRESID": local_lun_id, "LOCALRESTYPE": 11, "REMOTEDEVICEID": remote_device_id,
                   "REMOTERESID": remote_lun_id, "REPLICATIONMODEL": str(mode),
                   "ISDATASYNC": bool(data_consistent)}
        if str(mode) == self.REPLICATION_ASYNC:
            payload.update(SYNCHRONIZETYPE=3, TIMINGVAL=int(period_s or 60))
        return self._request("post", "REPLICATIONPAIR", json=payload)

    def split_replication_pair(self, pair_id):
        return self._request("put", "REPLICATIONPAIR/split", json={"ID": pair_id})

    def sync_replication_pair(self, pair_id):
        return self._request("put", "REPLICATIONPAIR/sync", json={"ID": pair_id})

    def delete_replication_pair(self, pair_id):
        return self._request("delete", f"REPLICATIONPAIR/{pair_id}", params={"ISLOCALDELETE": "false"})

    def get_replication_cgs(self):
        return self._request("get", "CONSISTENTGROUP", params={"range": "[0-4095]"}) or []

    def create_replication_cg(self, name, mode, remote_device_id, period_s=None):
        payload = {"NAME": name, "LOCALRESTYPE": 11, "REPLICATIONMODEL": str(mode), "remoteArrayID": remote_device_id}
        if str(mode) == self.REPLICATION_ASYNC:
            payload.update(SYNCHRONIZETYPE=3, TIMINGVALINSEC=int(period_s or 60))
        return self._request("post", "CONSISTENTGROUP", json=payload)

    def delete_replication_cg(self, cg_id):
        return self._request("delete", f"CONSISTENTGROUP/{cg_id}", params={"ISLOCALDELETE": "false"})

    def add_pairs_to_replication_cg(self, cg_id, pair_ids):
        return self._request("put", "ADD_MIRROR", json={"ID": cg_id, "RMLIST": list(pair_ids)})

    def remove_pairs_from_replication_cg(self, cg_id, pair_ids):
        return self._request("put", "DEL_MIRROR", json={"ID": cg_id, "RMLIST": list(pair_ids)})

    def split_replication_cg(self, cg_id):
        return self._request("put", "SPLIT_CONSISTENCY_GROUP", json={"ID": cg_id})

    def sync_replication_cg(self, cg_id):
        return self._request("put", "SYNCHRONIZE_CONSISTENCY_GROUP", json={"ID": cg_id})

    # ==================================================================
    # Suppression des objets de réplication (nettoyage / restauration,
    # doc 6.1.8 §4.6.130, 133, 134, 136, 150, 292). `local=True` :
    # ISLOCALDELETE, suppression du seul côté local quand l'autre baie
    # n'est plus joignable (baie réinitialisée ou remplacée).
    # ==================================================================
    def get_rep_port_groups(self):
        return self._request("get", "repportgroup") or []

    def delete_rep_port_group(self, group_id):
        return self._request("delete", f"repportgroup/{group_id}")

    def delete_remote_device(self, remote_device_id):
        return self._request("delete", f"remote_device/{remote_device_id}", params={"AUTO_FREE_REP_PORT_GROUP": "true"})

    def remove_quorum_from_domain(self, domain_id, quorum_server_id):
        return self._request("put", "HyperMetroDomain/REMOVE_ASSOCIATE",
                             json={"ID": domain_id, "ASSOCIATEOBJID": quorum_server_id})

    def delete_hypermetro_domain(self, domain_id, local=False):
        return self._request("delete", f"HyperMetroDomain/{domain_id}", params={"ISLOCALDELETE": str(bool(local)).lower()})

    def delete_quorum_server_link(self, link_id):
        return self._request("delete", f"QuorumServerLink/{link_id}")

    def delete_quorum_server(self, quorum_server_id):
        return self._request("delete", f"QuorumServer/{quorum_server_id}")

    def delete_hypermetro_pair_local(self, pair_id):
        return self._request("delete", f"HyperMetroPair/{pair_id}", params={"ISLOCALDELETE": "true"})

    def delete_replication_pair_local(self, pair_id):
        return self._request("delete", f"REPLICATIONPAIR/{pair_id}", params={"ISLOCALDELETE": "true"})

    def delete_hypermetro_cg_local(self, cg_id):
        return self._request("delete", f"HyperMetro_ConsistentGroup/{cg_id}", params={"ISLOCALDELETE": "true"})

    def delete_replication_cg_local(self, cg_id):
        return self._request("delete", f"CONSISTENTGROUP/{cg_id}", params={"ISLOCALDELETE": "true"})
