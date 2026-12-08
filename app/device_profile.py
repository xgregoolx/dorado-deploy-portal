"""Famille d'appareil déduite du modèle, et capacités qui en découlent.

Le portail ne demande pas à l'opérateur de choisir un « profil » : la famille est
détectée depuis `productModeString` (get_system_info), et les capacités en découlent.
Constaté sur le lab le 2026-10-29 : l'API DeviceManager est identique entre Dorado et
OceanProtect ; seuls deux comportements diffèrent, portés ici.

- `hypermetro`   : OceanProtect n'a pas la licence HyperMetro (actif-actif sur LUN) ; on
                   ne propose que HyperReplication.
- `commissioning_banner` : le bandeau rouge de mise en service et son appel de fin
                   (`api/v2/task/quality_inspect/finish`) n'existent que sur Dorado (404
                   sur OceanProtect).
"""

DORADO = "dorado"
OCEANPROTECT = "oceanprotect"


def detect_family(product_mode_string):
    """'OceanProtect X3000' -> 'oceanprotect' ; tout le reste (Dorado, OceanStor
    hybride) -> 'dorado', qui suit la même procédure de mise en service."""
    return OCEANPROTECT if "oceanprotect" in (product_mode_string or "").lower() else DORADO


def capabilities(family):
    """Capacités de la famille, consommées par l'UI (options affichées) et
    l'inspection (étape de bandeau)."""
    is_dorado = family == DORADO
    return {
        "family": family,
        "hypermetro": is_dorado,
        "commissioning_banner": is_dorado,
        # Cible de sauvegarde (partages NFS/CIFS) : vrai pour OceanProtect. Pas encore
        # exploité par l'UI ; réservé pour le futur onglet « Systèmes de fichiers ».
        "backup_target": family == OCEANPROTECT,
    }


def capabilities_for(product_mode_string):
    return capabilities(detect_family(product_mode_string))
