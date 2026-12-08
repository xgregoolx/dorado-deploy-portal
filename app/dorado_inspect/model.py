"""Types partagés : statuts, résultat d'un check, métadonnées d'item."""
import dataclasses
import enum
from typing import List, Optional


class Status(str, enum.Enum):
    PASS = "PASS"
    NOTPASS = "NOTPASS"
    WARNING = "WARNING"
    NOCHECK = "NOCHECK"
    NOSUPPORT = "NOSUPPORT"
    DISABLED = "DISABLED"  # item hors périmètre de la version (verRegx) ou du type de baie

    @property
    def label_fr(self):
        return {
            "PASS": "Réussi",
            "NOTPASS": "Échec",
            "WARNING": "Avertissement",
            "NOCHECK": "Non vérifié",
            "NOSUPPORT": "Non supporté",
            "DISABLED": "Non applicable",
        }[self.value]

    @property
    def blocks_finish(self):
        """Règle SmartKit (CheckItem.isOpeningDeliveryPass) : seuls NOTPASS et NOCHECK bloquent."""
        return self in (Status.NOTPASS, Status.NOCHECK)


@dataclasses.dataclass
class Evidence:
    """Une commande envoyée et sa sortie brute, pour le rapport."""
    command: str
    output: str


@dataclasses.dataclass
class CheckResult:
    status: Status
    message: str = ""
    evidence: List[Evidence] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class ItemMeta:
    id: str
    category: str
    risk: str
    version_regex: Optional[str]
    tags: List[str]
    criterion_fr: str
    needs_developer_mode: bool


@dataclasses.dataclass
class ItemOutcome:
    meta: ItemMeta
    result: CheckResult
    implemented: bool
    duration_s: float = 0.0
