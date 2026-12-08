"""Configuration du gabarit de nommage des LIF (site, identifiant de baie,
motif) - persistée en JSON pour survivre aux rechargements de page du
portail. Le motif utilise des jetons ({SITE}/{BAY}/{role}/{ROLE}/{ctrl}/
{CTRL}/{port}/{PORTNUM}/{iom}/{IOM}), substitués côté client
(app/templates/hardware.html) au moment de proposer un nom de LIF par
défaut - ce module ne fait que persister la configuration, pas le calcul
du nom.
"""

import json
import os

DEFAULT_TEMPLATE = "{role}_{CTRL}_{port}"


class NamingConfig:
    def __init__(self, path):
        self.path = path

    def load(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = {}
        return {
            "site": data.get("site", ""),
            "bay": data.get("bay", ""),
            "template": data.get("template") or DEFAULT_TEMPLATE,
        }

    def save(self, site, bay, template):
        data = {"site": site or "", "bay": bay or "", "template": template or DEFAULT_TEMPLATE}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)
        return data
