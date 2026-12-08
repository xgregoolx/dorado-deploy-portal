# Réseaux et adressage IP

Comment le portail choisit les IP des baies, des switchs et des interfaces
logiques (LIF). Tout se déclare dans la section **Plages IP** de la page Projet ;
le code est dans `app/project.py` (modèle, validation), `app/ip_pool.py`
(attribution) et `app/preflight.py` (contrôles avant déploiement).

## Rôles

| Rôle | Porté par | Plage par baie | 2ᵉ sous-réseau (FT2) |
|---|---|---|---|
| `management` | IP de management des contrôleurs A à D, MEth0/0/0 des switchs | non | non |
| `iscsi` | LIF de service iSCSI | oui | **oui** |
| `nfs`, `cifs` | LIF de service NFS / CIFS (une LIF NFS+CIFS si les deux sont cochés) | oui | non |
| `replication` | LIF de réplication (HyperMetro / HyperReplication sur lien IP) | oui | **oui** |

Seuls les réseaux utiles au projet sont affichés : management toujours,
protocoles cochés dans « Protocoles d'accès », réplication si une réplication
sur lien IP est choisie. Le FC n'a pas de plage (WWPN, zoning à la charge du
client).

## Ce qu'on déclare par réseau

- **Plage** : CIDR (`10.0.20.0/24`, le masque en est déduit) ou intervalle
  (`10.0.20.10-10.0.20.29`, masque à saisir à la création de la LIF).
- **Passerelle** (facultative) : jamais attribuée, même si elle est dans la plage.
- **VLAN** (switchs Huawei seulement) : VLAN dans lequel le déroulé met en
  access les ports Dorado de ce réseau. Sans VLAN, les ports restent en VLAN 1.
  Le management n'a pas de VLAN : il n'est pas sur les switchs de stockage.
- **Mode d'adressage** :
  - **Plage (IP attribuées)** : le portail prend les IP dans l'ordre, sans
    jamais réattribuer une IP déjà donnée ;
  - **Adresses imposées** : le client fournit les IP. La plage n'est que le
    sous-réseau (CIDR obligatoire) et le portail ne choisit aucune IP lui-même.

Une IP précise peut toujours être saisie dans la fenêtre de création des LIF,
dans les deux modes.

## Adresses imposées

- **Management** : IP de chaque contrôleur (A, B, et C, D sur les baies à quatre
  contrôleurs) dans la section Baies, et de chaque switch dans la section
  Switchs Huawei.
- **Service et réplication** : une liste d'IP par baie et par contrôleur
  (séparées par des virgules). À la création des LIF, chaque port prend la
  prochaine IP libre de la liste de son contrôleur.

## Une plage par baie

Case « Une plage différente par baie » : pour des baies dans des salles ou des
sites sur des sous-réseaux différents. Chaque baie a alors sa plage, sa
passerelle et son VLAN (à défaut, le VLAN commun). Une baie sans plage propre
utilise la plage commune.

## Deux sous-réseaux : FT1 / FT2

Pour l'iSCSI et la réplication, case **« 2ᵉ sous-réseau (FT2) »** : un deuxième
fault domain / fabric sur un autre sous-réseau, avec sa propre passerelle et son
propre VLAN (à défaut, celui du premier sous-réseau). Il existe aussi par baie
quand les plages sont propres à chaque baie.

- **Adresses imposées** : les IP des deux sous-réseaux vont dans la **même
  liste** par contrôleur. Chaque IP est rattachée au sous-réseau qui la contient.
- **Création d'une LIF** : l'IP (saisie, ou prochaine IP déclarée du contrôleur)
  détermine le sous-réseau, donc le masque et la passerelle posés sur la baie.
  La fenêtre propose aussi un choix « Sous-réseau » (selon l'IP / FT1 / FT2)
  pour forcer l'un des deux. En mode plage, le portail prend dans le FT1 sauf
  si FT2 est choisi.
- **Switchs** : le port Dorado est mis dans le VLAN du sous-réseau de l'IP de
  sa LIF.
- **Réplication HyperMetro** : le maillage relie chaque LIF locale à chaque LIF
  distante, mais seules les paires d'un même sous-réseau (FT1↔FT1, FT2↔FT2) sont
  attendues ; les paires croisées ne montent pas sans routage.
- **Refusé à l'enregistrement** : un FT2 sans premier sous-réseau, ou un FT2 qui
  chevauche le premier.

### Exemple : iSCSI imposé sur deux fault domains

| Champ | Valeur |
|---|---|
| iscsi · plage | `10.10.10.0/24`, VLAN 10, mode « Adresses imposées » |
| ↳ FT2 · plage | `10.10.30.0/24`, VLAN 30 |
| Baie 1 · contrôleur A | `10.10.10.101, 10.10.30.101` |
| Baie 1 · contrôleur B | `10.10.10.102, 10.10.30.102` |

En créant les LIF des ports `A IOM2.P0` puis `A IOM2.P1` sans saisir d'IP, le
premier reçoit `10.10.10.101/24` (VLAN 10), le second `10.10.30.101/24` (VLAN 30).

## Pools d'IP

Chaque plage déclarée devient un pool dans `backups/ip_allocations.json`, avec
le journal des IP attribuées (propriétaire, LIF, date) :

| Clé du pool | Plage |
|---|---|
| `<rôle>` | plage commune, ex. `iscsi` |
| `<rôle>@<baie>` | plage propre à une baie, ex. `iscsi@baie2` |
| `<rôle>#2` | 2ᵉ sous-réseau commun, ex. `iscsi#2` |
| `<rôle>#2@<baie>` | 2ᵉ sous-réseau propre à une baie |

Une plage dont des IP sont déjà attribuées ne peut pas être retirée. La
suppression d'une LIF depuis la vue arrière libère son IP.

## Contrôles avant déploiement (préflight)

Section « Plages IP » du préflight :
- plage invalide, réseau coché sans plage, plages qui se chevauchent ;
- passerelle invalide, hors de son sous-réseau, ou déjà attribuée à un équipement ;
- plage de management trop petite (2 IP par baie, + 2 avec les switchs Huawei) ;
- adresses imposées : IP manquante, hors des sous-réseaux, égale à une
  passerelle ou déjà prise ; avertissement si un contrôleur A ou B n'a pas d'IP ;
- switchs Huawei : réseaux sans VLAN, VLAN retenu pour chaque réseau (FT2 compris).
