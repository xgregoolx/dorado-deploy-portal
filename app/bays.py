"""Registre des baies pilotées par le portail (vue matérielle, HyperMetro).

Persisté en JSON (`backups/bays.json`), initialisé vide si absent
(rempli à l'enregistrement du projet). Les mots de passe y sont en clair : usage lab/opérateur, un seul
process (cf ip_pool.py).
"""

import json
import os

# Vide à l'installation : le registre est rempli par le projet (Project._sync_bays).
DEFAULT_BAYS = {}


class BayRegistry:
    def __init__(self, path):
        self.path = path

    def load(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        self._save(DEFAULT_BAYS)
        return dict(DEFAULT_BAYS)

    def _save(self, data):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)

    def get(self, bay_id):
        bays = self.load()
        if bay_id not in bays:
            raise KeyError(f"Baie inconnue : {bay_id}")
        return bays[bay_id]

    def public_list(self):
        """Pour l'UI : sans les mots de passe."""
        return [{"id": k, "label": v.get("label") or v["ip"], "ip": v["ip"]} for k, v in self.load().items()]
