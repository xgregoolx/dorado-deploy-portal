"""Famille de modèle Dorado, qui choisit le gabarit des vues dessinées
(vue arrière : app/hardware_layout.py ; vue avant : frontend/src/features/hardware).

Les photos de `Images/` ne sont plus affichées (vues dessinées depuis le
2026-10-29, PROGRESS.md §30) ; elles restent comme référence de dessin.
"""


def detect_model(product_mode_string):
    """'OceanStor Dorado 3000 V6' (get_system_info()['productModeString'])
    -> '3000'. None si non reconnu : gabarit générique.

    Les OceanProtect (famille sauvegarde) utilisent un châssis 2U à 12 disques
    LFF 3,5" (NL-SAS / SSD) et une face arrière à 2 contrôleurs : gabarit
    'op_2u12lff', dessiné par le front en grille 4x3 et face arrière dédiée."""
    s = (product_mode_string or "").lower()
    if "oceanprotect" in s:
        return "op_2u12lff"
    if "3000" in s:
        return "3000"
    if "5000" in s or "6000" in s:
        return "5000_6000"
    if "8000" in s:
        return "8000"
    return None
