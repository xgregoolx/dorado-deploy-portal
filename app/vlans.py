"""Catalogue de VLANs déclarés au niveau projet (VID + nom), persisté en JSON
(`backups/vlans.json`).

Déclaré sur la page d'accueil, consommé par la page switch pour proposer les
VLANs à assigner aux ports (liste au lieu d'un VID libre). Volontairement
indépendant du modèle `Project` : un simple catalogue global, même esprit que
`switches.SwitchRegistry`.
"""

import json
import os


class VlanCatalog:
    def __init__(self, path):
        self.path = path

    @staticmethod
    def _norm(entry):
        """Normalise une entrée {vid, name} ou renvoie None si le VID est invalide."""
        try:
            vid = int(entry.get("vid"))
        except (TypeError, ValueError, AttributeError):
            return None
        if not 1 <= vid <= 4094:
            return None
        return {"vid": vid, "name": (entry.get("name") or "").strip()}

    def load(self):
        if not os.path.exists(self.path):
            return []
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            return []
        return [v for v in (self._norm(e) for e in data) if v]

    def _save(self, items):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)

    def list(self):
        """VLANs déclarés, triés par VID."""
        return sorted(self.load(), key=lambda v: v["vid"])

    def upsert(self, vid, name):
        """Ajoute un VLAN, ou remplace le nom d'un VID déjà présent."""
        entry = self._norm({"vid": vid, "name": name})
        if entry is None:
            raise ValueError(f"VID invalide (1–4094) : {vid}")
        items = [v for v in self.load() if v["vid"] != entry["vid"]]
        items.append(entry)
        self._save(items)
        return self.list()

    def remove(self, vid):
        items = [v for v in self.load() if v["vid"] != int(vid)]
        self._save(items)
        return self.list()
