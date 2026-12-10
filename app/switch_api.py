"""Pilote NETCONF du switch de stockage Huawei (testé sur S6730-H24X6C-V2,
YunShan OS V600R024C10SPC500).

Même esprit que `dorado_api.DoradoAPI` : un wrapper fin, une méthode par ressource,
utilisable en context manager. Ici le transport est NETCONF-over-SSH (ncclient,
`device_params={"name": "huaweiyang"}`), qui expose des modèles YANG natifs et
structurés — bien plus robuste que le scraping de CLI :

- `huawei-devm` : entités physiques (châssis, cartes, ports, ventilateurs, alims), ESN, modèle.
- `huawei-ifm`  : interfaces (nom, type 10GE/40GE/MEth, admin/oper-status, MTU, débit).
- `huawei-vlan` : VLANs et leurs ports membres (access-type, tag-mode) — base de
                  l'assignation VLAN↔port en un clic.

Pré-requis côté switch (bootstrap jour-0, cf memory `huawei-s6730h-lab`) :
`snetconf server enable`, `ssh server-source -i MEth0/0/0`, un user AAA niveau 3
`service-type ssh`. Le NETCONF écoute sur le port SSH (22), pas 830.
"""

import re
import time
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import paramiko
from ncclient import manager


class SwitchAPIError(Exception):
    pass


# Nom de port Huawei : <type><chassis>/<slot>/<port>, ex. "10GE1/0/17", "40GE1/0/3",
# "MEth0/0/0". Le type peut contenir des chiffres (« 10GE »), donc on prend le
# numéro de port = dernier segment après « / ».
_PORT_NUM_RE = re.compile(r"/(\d+)$")

# Type d'interface -> famille de cage pour la vue physique.
#   sfp28  : ports 25GE/10GE SFP28 (façade, data stockage)
#   qsfp28 : ports 100GE/40GE QSFP28 (façade, uplinks)
#   mgmt   : port de management out-of-band RJ45 (MEth)
_KIND_BY_TYPE = {
    "10GE": "sfp28", "25GE": "sfp28", "GE": "sfp28",
    "40GE": "qsfp28", "100GE": "qsfp28",
    "METH": "mgmt", "MANAGEMENTETH": "mgmt",
}


def classify_port(name, itf_type):
    """-> (kind, index) : famille de cage et numéro de port, ou (None, None) si
    ce n'est pas un port physique de façade/mgmt."""
    kind = _KIND_BY_TYPE.get((itf_type or "").upper())
    if kind is None:
        return None, None
    m = _PORT_NUM_RE.search(name or "")
    index = int(m.group(1)) if m else None
    return kind, index


# Namespaces des modèles YANG utilisés (confirmés en live le 2026-11-02).
NS_DEVM = "urn:huawei:yang:huawei-devm"
NS_IFM = "urn:huawei:yang:huawei-ifm"
NS_VLAN = "urn:huawei:yang:huawei-vlan"
NS_ETH = "urn:huawei:yang:huawei-ethernet"
NS_MLAG = "urn:huawei:yang:huawei-m-lag"
NS_NC = "urn:ietf:params:xml:ns:netconf:base:1.0"


def _strip_ns(elem):
    """Retire le namespace `{...}` de tous les tags de l'arbre, pour parser au
    nom local (les réponses NETCONF taguent chaque élément de son namespace)."""
    for e in elem.iter():
        if isinstance(e.tag, str) and "}" in e.tag:
            e.tag = e.tag.rsplit("}", 1)[1]
    return elem


def _text(elem, path, default=None):
    """Texte d'un sous-élément (nom local), ou `default`."""
    found = elem.find(path)
    return found.text if found is not None and found.text is not None else default


class SwitchAPI:
    """Session NETCONF vers un switch Huawei. Lecture d'inventaire pour l'instant ;
    l'écriture (VLAN, M-LAG) viendra via `edit-config` sur le datastore candidate."""

    def __init__(self, host, user, password, port=22, timeout=30):
        self.host = host
        self.user = user
        self.password = password
        self.port = port
        self.timeout = timeout
        self.m = None

    # ------------------------------------------------------------------
    # Session
    # ------------------------------------------------------------------
    def connect(self):
        try:
            self.m = manager.connect(
                host=self.host, port=self.port,
                username=self.user, password=self.password,
                hostkey_verify=False, look_for_keys=False, allow_agent=False,
                device_params={"name": "huaweiyang"}, timeout=self.timeout,
            )
        except Exception as exc:  # ncclient lève des exceptions variées
            raise SwitchAPIError(f"Connexion NETCONF {self.host}:{self.port} échouée : {exc}") from exc
        return self

    def close(self):
        if self.m is not None:
            try:
                self.m.close_session()
            finally:
                self.m = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    # ------------------------------------------------------------------
    # Requête générique
    # ------------------------------------------------------------------
    def _get(self, subtree):
        """`get` avec filtre subtree (XML string), renvoie l'élément `<data>`
        racine, namespaces retirés."""
        if self.m is None:
            raise SwitchAPIError("Session NETCONF non ouverte (appeler connect())")
        try:
            reply = self.m.get(filter=("subtree", subtree))
        except Exception as exc:
            raise SwitchAPIError(f"get NETCONF échoué : {exc}") from exc
        return _strip_ns(ET.fromstring(reply.data_xml))

    # ==================================================================
    # Lecture / inventaire
    # ==================================================================
    def get_physical_entities(self):
        """Liste des entités physiques (`huawei-devm`) : châssis, cartes, ports,
        ventilateurs, alimentations. Chaque entrée = dict des champs présents."""
        root = self._get(f'<devm xmlns="{NS_DEVM}"><physical-entitys/></devm>')
        out = []
        for pe in root.iter("physical-entity"):
            out.append({child.tag: child.text for child in pe})
        return out

    def get_system_info(self, entities=None):
        """Infos système agrégées depuis les entités physiques : le châssis donne
        modèle/ESN/état, la carte principale (`mpuModule`) donne le type de carte
        exact et la version OS (`software-version`, ex. V600R024C10SPC500). On
        compte aussi ventilateurs et alimentations présents."""
        entities = entities if entities is not None else self.get_physical_entities()
        info = {"fans": 0, "power_supplies": 0}
        for pe in entities:
            cls = pe.get("class")
            if cls == "chassis":
                info.update({
                    "model": pe.get("name"),
                    "vendor_type": pe.get("vendor-type"),
                    "esn": pe.get("esn"),
                    "manufacture_date": pe.get("manufacture-date"),
                    "vendor": pe.get("vendor-name"),
                    "running_state": pe.get("running-state"),
                    "role": pe.get("standby-state"),
                })
            elif cls == "mpuModule":
                # Le nom de carte porte un index de position en suffixe (« … V2 1 ») : on le retire.
                info.setdefault("board_type", re.sub(r"\s+\d+$", "", pe.get("name") or ""))
                info.setdefault("os_version", pe.get("software-version"))
                info.setdefault("hardware_version", pe.get("hardware-version"))
            elif cls == "fan":
                info["fans"] += 1
            elif cls == "powerSupply":
                info["power_supplies"] += 1
        return info

    def get_interfaces(self):
        """Interfaces (`huawei-ifm`) : nom, classe, type (10GE/40GE/MEth…),
        admin/oper-status, MTU, débit. Les ports physiques du switch pour la vue."""
        subtree = (
            f'<ifm xmlns="{NS_IFM}"><interfaces><interface>'
            "<name/><class/><type/><admin-status/><mtu/>"
            "<dynamic><oper-status/><physical-status/><bandwidth/></dynamic>"
            "</interface></interfaces></ifm>"
        )
        root = self._get(subtree)
        out = []
        for itf in root.iter("interface"):
            out.append({
                "name": _text(itf, "name"),
                "class": _text(itf, "class"),
                "type": _text(itf, "type"),
                "admin_status": _text(itf, "admin-status"),
                "oper_status": _text(itf, "dynamic/oper-status"),
                "physical_status": _text(itf, "dynamic/physical-status"),
                "mtu": _text(itf, "mtu"),
                "bandwidth": _text(itf, "dynamic/bandwidth"),
            })
        return out

    def get_vlans(self):
        """VLANs (`huawei-vlan`) et leurs ports membres (access-type, tag-mode).
        Source de l'assignation VLAN↔port."""
        root = self._get(f'<vlan xmlns="{NS_VLAN}"><vlans/></vlan>')
        out = []
        # NB : l'élément racine du module se nomme aussi `vlan` ; on ne prend que
        # les vraies entrées sous `vlans/`, pas le conteneur du module.
        for vlan in root.findall(".//vlans/vlan"):
            members = []
            for mp in vlan.iter("member-port"):
                members.append({
                    "interface": _text(mp, "interface-name"),
                    "access_type": _text(mp, "access-type"),
                    "tag_mode": _text(mp, "tag-mode"),
                })
            out.append({
                "id": _text(vlan, "id"),
                "description": _text(vlan, "description"),
                "type": _text(vlan, "type"),
                "member_ports": members,
            })
        return out

    def get_modules(self, entities=None):
        """Alimentations et ventilateurs pour la vue de face arrière : une entrée
        par baie physique (slot) avec présence et état. Les baies viennent des
        conteneurs `phyPowerSlot`/`phyFanSlot` ; la présence/modèle des entités
        `powerSupply`/`fan` correspondantes."""
        entities = entities if entities is not None else self.get_physical_entities()
        psus = {e.get("position"): e for e in entities if e.get("class") == "powerSupply"}
        fans = {e.get("position"): e for e in entities if e.get("class") == "fan"}

        def slot_num(name):
            m = re.search(r"(\d+)\s*$", name or "")
            return int(m.group(1)) if m else None

        power_bays, fan_bays = [], []
        for e in entities:
            vt = e.get("vendor-type")
            if vt == "phyPowerSlot":
                dev = psus.get((e.get("name") or "").replace("slot ", ""))
                model = None
                if dev:
                    m = re.search(r"\b(PAC\w[\w-]*)", dev.get("entity-description") or "")
                    model = m.group(1) if m else dev.get("vendor-type")
                power_bays.append({
                    "slot": slot_num(e.get("name")),
                    "present": dev is not None,
                    "state": dev.get("running-state") if dev else None,
                    "model": model,
                })
            elif vt == "phyFanSlot":
                dev = fans.get((e.get("name") or "").replace("slot ", ""))
                fan_bays.append({
                    "slot": slot_num(e.get("name")),
                    "present": dev is not None,
                    "state": dev.get("running-state") if dev else None,
                })
        power_bays.sort(key=lambda b: b["slot"] or 0)
        fan_bays.sort(key=lambda b: b["slot"] or 0)
        return {"power_supplies": power_bays, "fans": fan_bays}

    # ------------------------------------------------------------------
    # Agrégat prêt pour l'UI
    # ------------------------------------------------------------------
    def inventory(self):
        """Inventaire agrégé pour le portail : système, ports physiques (avec
        leur VLAN d'accès untag déduit), et liste des VLANs."""
        entities = self.get_physical_entities()
        system = self.get_system_info(entities)
        modules = self.get_modules(entities)
        interfaces = self.get_interfaces()
        vlans = self.get_vlans()

        # Index inverse port -> (vlan_id, tag_mode, access_type) depuis les VLANs.
        port_vlans = {}
        for v in vlans:
            for mp in v["member_ports"]:
                port_vlans.setdefault(mp["interface"], []).append({
                    "vlan": v["id"], "tag_mode": mp["tag_mode"], "access_type": mp["access_type"],
                })

        # On ne garde pour la « vue physique » que les vrais ports de façade/mgmt
        # (10GE = SFP28, 40GE = QSFP28, MEth = management), pas les interfaces
        # logiques (Vlanif, NULL, MEth inclus car physique côté face arrière).
        ports = []
        for itf in interfaces:
            if itf["class"] != "main-interface":
                continue
            kind, index = classify_port(itf["name"], itf["type"])
            if kind is None:
                continue
            itf = dict(itf)
            itf["kind"] = kind
            itf["index"] = index
            itf["vlans"] = port_vlans.get(itf["name"], [])
            ports.append(itf)
        # Tri par famille (sfp28, qsfp28, mgmt) puis par numéro de port, pour une
        # vue stable quel que soit l'ordre de remontée NETCONF.
        order = {"sfp28": 0, "qsfp28": 1, "mgmt": 2}
        ports.sort(key=lambda p: (order.get(p["kind"], 9), p["index"] or 0))

        return {"system": system, "modules": modules, "ports": ports, "vlans": vlans}

    # Mapping des libellés LLDP vers nos clés.
    _LLDP_FIELDS = {
        "Chassis ID": "chassis_id",
        "Port ID subtype": "port_id_subtype",
        "Port ID": "port_id",
        "Port description": "port_description",
        "System name": "system_name",
        "Management address": "mgmt_address",
    }

    def get_lldp(self):
        """Voisins LLDP par interface locale, pour savoir quel équipement/port
        distant est câblé sur chaque port du switch (ex. une Dorado annonce son
        IP de management et le port IOM). Renvoie
        {nom_port_local: {chassis_id, port_id, port_id_subtype, port_description,
        system_name, mgmt_address}} — 1er voisin de chaque port. Une seule commande
        CLI (`display lldp neighbor`), parsée par blocs « <itf> has N neighbor(s): »."""
        try:
            # `screen-length 0` : la sortie LLDP dépasse une page (24+ ports), la
            # pagination « ---- More ---- » la tronquerait sinon.
            out = self.cli(["screen-length 0 temporary", "display lldp neighbor"], enter_system_view=False)
        except SwitchAPIError:
            return {}
        neighbors, cur, fields = {}, None, None

        def flush():
            if cur and fields and fields.get("port_id"):
                neighbors[cur] = {k: (None if v in ("--", "") else v) for k, v in fields.items()}

        for raw in out.splitlines():
            line = raw.strip()
            m = re.match(r"^(\S+)\s+has\s+(\d+)\s+neighbor", line)
            if m:
                flush()
                cur = m.group(1) if int(m.group(2)) > 0 else None
                fields = {} if cur else None
                continue
            if fields is None:
                continue
            m = re.match(r"^(.+?)\s*:\s*(.*)$", line)
            if not m:
                continue
            key = self._LLDP_FIELDS.get(m.group(1).strip())
            if key and key not in fields:  # 1re occurrence = 1er voisin du port
                fields[key] = m.group(2).strip()
        flush()
        return neighbors

    def get_mac_table(self):
        """Table d'adresses MAC dynamiques (FDB) : port local -> MAC apprises. Permet
        de corréler les ports Dorado par MAC **même quand la baie n'émet pas de LLDP**
        (cas courant du stockage). Parse `display mac-address`."""
        try:
            out = self.cli(["screen-length 0 temporary", "display mac-address"], enter_system_view=False)
        except SwitchAPIError:
            return {}
        table = {}
        # Ligne type : « c0bc-9a79-9a43  1/-/-  10GE1/0/24  dynamic  63698 ».
        rx = re.compile(r"^([0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4})\s+\S+\s+(\S+)\s+(\S+)")
        for line in out.splitlines():
            m = rx.match(line.strip())
            if m and m.group(3).lower() == "dynamic":
                table.setdefault(m.group(2), []).append(m.group(1))
        return table

    # ==================================================================
    # Écriture (edit-config sur le datastore `candidate` + commit)
    # ==================================================================
    def _edit(self, inner, label):
        """edit-config candidate + commit d'un fragment `<config>…</config>`. En
        cas d'échec, on annule la candidate (`discard-changes`) pour ne rien
        laisser en suspens, et on lève SwitchAPIError. Confirmé réversible en
        live le 2026-11-02."""
        if self.m is None:
            raise SwitchAPIError("Session NETCONF non ouverte (appeler connect())")
        try:
            self.m.edit_config(target="candidate", config=f"<config>{inner}</config>")
            self.m.commit()
        except Exception as exc:
            try:
                self.m.discard_changes()
            except Exception:
                pass
            raise SwitchAPIError(f"{label} : {exc}") from exc

    def create_vlan(self, vlan_id, description=None):
        """Crée (ou met à jour) un VLAN. `huawei-vlan`, opération merge."""
        desc = f"<description>{escape(description)}</description>" if description else ""
        self._edit(
            f'<vlan xmlns="{NS_VLAN}"><vlans>'
            f'<vlan xmlns:nc="{NS_NC}" nc:operation="merge"><id>{int(vlan_id)}</id>{desc}</vlan>'
            f"</vlans></vlan>",
            f"création VLAN {vlan_id}",
        )

    def delete_vlan(self, vlan_id):
        """Supprime un VLAN (les ports access qui l'utilisaient reviennent en VLAN 1)."""
        self._edit(
            f'<vlan xmlns="{NS_VLAN}"><vlans>'
            f'<vlan xmlns:nc="{NS_NC}" nc:operation="delete"><id>{int(vlan_id)}</id></vlan>'
            f"</vlans></vlan>",
            f"suppression VLAN {vlan_id}",
        )

    def set_port_access_vlan(self, port_name, vlan_id):
        """Met un port en mode access sur un VLAN (link-type access + PVID). La
        config L2 est un augment `huawei-ethernet` imbriqué dans l'interface
        `huawei-ifm` (wrapper `main-interface` obligatoire)."""
        self._edit(
            f'<ifm xmlns="{NS_IFM}"><interfaces><interface>'
            f"<name>{escape(port_name)}</name>"
            f'<ethernet xmlns="{NS_ETH}"><main-interface>'
            f"<l2-mode>enable</l2-mode>"
            f"<l2-attribute><link-type>access</link-type><pvid>{int(vlan_id)}</pvid></l2-attribute>"
            f"</main-interface></ethernet>"
            f"</interface></interfaces></ifm>",
            f"assignation {port_name} -> VLAN {vlan_id} (access)",
        )

    # ==================================================================
    # M-LAG / peer-link
    # ------------------------------------------------------------------
    # La lecture d'état se fait en NETCONF (dfs-groups), mais la *configuration*
    # M-LAG passe par la CLI over SSH : les augments NETCONF Eth-Trunk/peer-link/
    # m-lag sont très profondément imbriqués, et surtout le M-LAG ne se valide
    # qu'avec la seconde baie (peer-link up, dual-active, bascule). La CLI est
    # canonique et a été appliquée sans erreur en live le 2026-11-03.
    # ==================================================================
    def cli(self, lines, enter_system_view=True):
        """Exécute des lignes de configuration en CLI (shell SSH). Répond « Y » aux
        confirmations `[Y/N]`, lève SwitchAPIError sur « Error: ». Renvoie la sortie."""
        try:
            cli = paramiko.SSHClient()
            cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            cli.connect(self.host, self.port, self.user, self.password, timeout=self.timeout,
                        look_for_keys=False, allow_agent=False)
        except Exception as exc:
            raise SwitchAPIError(f"Connexion SSH {self.host} échouée : {exc}") from exc
        try:
            sh = cli.invoke_shell()
            time.sleep(1)

            def send(cmd):
                sh.send(cmd + "\n")
                out = ""
                # Draine jusqu'au silence ; répond Y à une éventuelle confirmation.
                for _ in range(12):
                    time.sleep(0.35)
                    chunk = ""
                    while sh.recv_ready():
                        chunk += sh.recv(65535).decode(errors="replace")
                    out += chunk
                    if "[Y/N]" in chunk:  # répond une seule fois par prompt
                        sh.send("Y\n")
                        continue
                    if not chunk:
                        break
                return out

            seq = (["system-view"] if enter_system_view else []) + list(lines)
            output = ""
            for cmd in seq:
                res = send(cmd)
                output += res
                if "Error:" in res:
                    msg = next((ln.strip() for ln in res.splitlines() if "Error:" in ln), res.strip())
                    raise SwitchAPIError(f"CLI « {cmd.strip()} » -> {msg}")
            return output
        finally:
            cli.close()

    def _eth_trunk_members(self, trunk_id):
        """Noms des ports membres d'un Eth-Trunk (parse `display eth-trunk`)."""
        out = self.cli([f"display eth-trunk {int(trunk_id)}"])
        # Les membres apparaissent en début de ligne (ex. "10GE1/0/1 ...").
        return re.findall(r"\b((?:\d+)?GE\d+/\d+/\d+)\b", out)

    def create_dfs_group(self, group_id=1, priority=None, dual_active=None):
        """Crée le DFS-group (contrôle M-LAG). `priority` arbitre le rôle maître
        (plus haut = maître). `dual_active` : lignes de détection dual-active
        supplémentaires (dépend du câblage de la paire), passées telles quelles."""
        lines = [f"dfs-group {int(group_id)}"]
        if priority is not None:
            lines.append(f"priority {int(priority)}")
        for extra in (dual_active or []):
            lines.append(extra)
        lines.append("quit")
        self.cli(lines)

    def delete_dfs_group(self, group_id=1):
        self.cli([f"undo dfs-group {int(group_id)}", "quit"])

    def create_peer_link(self, trunk_id, member_ports, mode="lacp-static"):
        """Crée l'Eth-Trunk peer-link (lien de synchro inter-switch). Nécessite un
        DFS-group déjà configuré."""
        # mode=None : mode par défaut (manuel), celui validé en lab pour le peer-link.
        lines = [f"interface Eth-Trunk {int(trunk_id)}"] + ([f"mode {mode}"] if mode else []) + ["peer-link 1"]
        lines += [f"trunkport {escape(p)}" for p in member_ports]
        lines.append("quit")
        self.cli(lines)

    def create_mlag_member(self, trunk_id, mlag_id, member_ports, group_id=1, mode="lacp-static"):
        """Crée un Eth-Trunk membre M-LAG (face serveurs/stockage), lié au DFS-group
        avec un identifiant M-LAG commun aux deux switches."""
        lines = [f"interface Eth-Trunk {int(trunk_id)}", f"mode {mode}",
                 f"dfs-group {int(group_id)} m-lag {int(mlag_id)}"]
        lines += [f"trunkport {escape(p)}" for p in member_ports]
        lines.append("quit")
        self.cli(lines)

    def set_trunk_vlans(self, trunk_id, vlan_ids):
        """Eth-Trunk en trunk L2, VLAN autorisés ajoutés (jamais retirés)."""
        vids = " ".join(str(int(v)) for v in vlan_ids)
        self.cli([f"interface Eth-Trunk {int(trunk_id)}", "port link-type trunk",
                  f"port trunk allow-pass vlan {vids}", "quit"])

    def eth_trunk_up_ports(self, trunk_id):
        """Nombre de ports membres actifs (`display eth-trunk`), None si illisible."""
        out = self.cli([f"display eth-trunk {int(trunk_id)}"], enter_system_view=False)
        m = re.search(r"Number Of Up Ports? In Trunk\s*:\s*(\d+)", out, re.I)
        return int(m.group(1)) if m else None

    def delete_eth_trunk(self, trunk_id, member_ports=None):
        """Supprime un Eth-Trunk. Les ports membres doivent d'abord être retirés
        (sinon « the trunk has member interfaces ») ; on les détecte au besoin."""
        members = member_ports if member_ports is not None else self._eth_trunk_members(trunk_id)
        lines = []
        for port in dict.fromkeys(members):  # dédupe, ordre stable
            lines += [f"interface {escape(port)}", "undo eth-trunk", "quit"]
        lines.append(f"undo interface Eth-Trunk {int(trunk_id)}")
        self.cli(lines)

    def get_mlag(self):
        """État M-LAG pour l'UI : DFS-groups (NETCONF) + Eth-Trunks présents (ifm)."""
        groups = []
        root = self._get(f'<m-lag xmlns="{NS_MLAG}"><dfs-groups/></m-lag>')
        for g in root.findall(".//dfs-groups/dfs-group"):
            groups.append({
                "group_id": _text(g, "group-id"),
                "priority": _text(g, "priority"),
            })
        trunks = []
        for itf in self.get_interfaces():
            if (itf.get("type") or "") == "Eth-Trunk":
                trunks.append({
                    "name": itf["name"],
                    "admin_status": itf["admin_status"],
                    "oper_status": itf["oper_status"],
                })
        # Ports physiques membres du peer-link, pour les identifier sur la vue de
        # façade. Le peer-link référence son Eth-Trunk dans `display dfs-group peer-link`.
        peer_link_ports = []
        try:
            out = self.cli(["display dfs-group 1 peer-link"], enter_system_view=False)
            m = re.search(r"Port Name\s*:\s*Eth-Trunk(\d+)", out)
            if m:
                peer_link_ports = self._eth_trunk_members(int(m.group(1)))
        except SwitchAPIError:
            pass
        return {"dfs_groups": groups, "eth_trunks": trunks, "peer_link_ports": peer_link_ports}
