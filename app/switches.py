"""Registre des switches réseau pilotés par le portail (vue physique, VLAN, M-LAG).

Même principe que `bays.BayRegistry` : persisté en JSON (`backups/switches.json`),
initialisé vide si absent. Mots de passe en clair (usage lab/
opérateur, un seul process).
"""

import json
import os

# Vide à l'installation : rempli par le déroulé de déploiement (deploy._register_switch).
DEFAULT_SWITCHES = {}


class SwitchRegistry:
    def __init__(self, path):
        self.path = path

    def load(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        self._save(DEFAULT_SWITCHES)
        return dict(DEFAULT_SWITCHES)

    def _save(self, data):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)

    def get(self, switch_id):
        switches = self.load()
        if not switch_id:
            switch_id = next(iter(switches), None)
        if switch_id not in switches:
            raise KeyError(f"Switch inconnu : {switch_id}")
        return switches[switch_id]

    def public_list(self):
        """Pour l'UI : sans les mots de passe."""
        return [
            {"id": k, "label": v.get("label") or v["host"], "host": v["host"]}
            for k, v in self.load().items()
        ]
