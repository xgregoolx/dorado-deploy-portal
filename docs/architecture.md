# Architecture

Repères pour modifier le portail.

## Vue d'ensemble

```
navigateur ──> Flask (main.py) ──> app/*.py ──> baies Dorado (REST deviceManager / api/v2, HTTPS 8088)
  /ui/ (React,                                 ──> switchs Huawei (NETCONF sur SSH, console série)
   frontend/dist)                              ──> machine quorum (Docker, local ou SSH)
                     backups/ (JSON) <──┘
```

- **Backend** : Flask, un seul processus, sans base de données. L'état est dans
  des fichiers JSON sous `backups/` (non versionné). Les traitements longs
  (déroulé, workflows HyperMetro, inspection, opérations de baie) tournent dans
  des threads et enregistrent leur état sur disque.
- **Frontend** : React + Vite + TypeScript, servi sous `/ui/` depuis
  `frontend/dist/` (versionné, Node.js non nécessaire pour l'utiliser).
- Un seul opérateur à la fois : pas d'authentification ni de verrouillage.

## Backend (`app/`)

| Module | Rôle |
|---|---|
| `project.py` | Modèle du projet (baies, réseaux, protocoles, réplication), validation, synchronisation des pools d'IP et du registre des baies. Voir [réseaux](reseaux.md). |
| `ip_pool.py` | Pools d'IP et journal d'attribution (`backups/ip_allocations.json`). |
| `preflight.py` | Contrôles avant déploiement et plan du déroulé (`build_plan`). |
| `deploy.py` | Déroulé guidé : étapes, attentes opérateur, reprise. Voir [déroulé](deroule.md). |
| `dorado_api.py` | Client REST Dorado (session, LIF, licence, pool, remote device, HyperMetro, quorum, certificats…). Les docstrings indiquent ce qui a été validé en écriture sur la baie de lab. |
| `dorado_cli.py` | Accès CLI (SSH) pour ce que le REST ne couvre pas. |
| `base_config.py` | Licence, storage pool, NTP, DNS. |
| `hardware_layout.py`, `hardware_images.py`, `device_profile.py` | Vue avant / arrière reconstituée à partir de l'inventaire réel de la baie (cartes, ports, LIF). |
| `naming.py` | Nomenclature des LIF (jetons `{SITE}`, `{BAY}`, `{role}`…). |
| `fc.py` | Ports FC, WWPN, état des liens. |
| `hosts.py`, `luns.py` | Hosts, initiateurs, groupes, LUN, mapping. |
| `hypermetro.py` | Workflow HyperMetro / HyperReplication / quorum seul. |
| `quorum_deploy.py`, `quorum_host.py` | Construction et pilotage du conteneur quorum (local ou SSH). |
| `hm_topology.py`, `hr_status.py` | État de la réplication pour l'affichage. |
| `switch_api.py`, `switch_console.py`, `switches.py`, `vlans.py` | Switchs Huawei : NETCONF/CLI, amorçage par console série, registre, catalogue VLAN. |
| `arp_discovery.py`, `net_helper.py` | Scan ARP des baies sorties d'usine (`net_helper.py` est le seul code lancé en root, via sudo). |
| `bays.py` | Registre des baies joignables (`backups/bays.json`, rempli depuis le projet). |
| `bay_backup.py`, `bay_ops.py` | Sauvegarde, restauration, nettoyage, retour usine d'une baie. |
| `inspection.py`, `dorado_inspect/` | Inspection de mise en service (checklist « Site Deployment Quality Inspection »), rapports. |
| `install_report.py` | Rapport d'installation (lecture des équipements, câblage déduit de la table MAC). |
| `project_files.py` | Archives de projet (enregistrer / charger un projet). |

`main.py` déclare toutes les routes `/api/...` et sert l'interface.

## API principale

| Route | Usage |
|---|---|
| `GET/POST /api/project` | Projet (lecture sans mots de passe / enregistrement validé) |
| `GET /api/project/preflight` | Contrôles avant déploiement et plan |
| `GET /api/pools` | État des pools d'IP |
| `GET /api/hardware/layout?bay=` | Vue de la baie (cartes, ports, LIF) |
| `POST /api/hardware/assign` | Création d'une LIF : rôle, contrôleur, port, IP (facultative), `subnet` (1 / 2) |
| `POST /api/hardware/lif/delete` | Suppression d'une LIF, IP libérée |
| `POST /api/config/{license,pool,ntp,dns}` | Configuration de base d'une baie |
| `GET /api/deploy/state`, `POST /api/deploy/start`, `POST /api/deploy/<action>` | Déroulé ; actions `continue` (aussi pour réessayer), `skip`, `stop`, `reset` |
| `POST /api/hypermetro/run`, `GET /api/hypermetro/state` | Workflow HyperMetro |
| `/api/switch/...`, `/api/vlans` | Switchs et VLAN |
| `/api/hosts`, `/api/luns` | Hosts et LUN |
| `/api/bay-ops/...` | Sauvegarde, restauration, nettoyage, retour usine |
| `/api/inspection/...`, `/api/reports` | Inspection et rapports |

## Frontend (`frontend/src/`)

- `api/` : types des réponses (`types.ts`, à garder alignés sur le backend),
  appels et cache (`queries.ts`, TanStack Query).
- `features/` : une page ou un domaine par dossier (`project`, `bay`,
  `hardware`, `deploy`, `replication`, `switch`, `hosts`, `luns`, `ops`,
  `inspection`, `config`).
- `i18n/` : textes en français (référence), anglais et chinois. Une clé
  ajoutée en français doit l'être dans les trois fichiers (vérifié par
  TypeScript).

Développement :

```bash
cd frontend && npm ci
```

```bash
npm run build
```

`npm run dev` lance Vite avec un proxy vers le Flask local. Commiter
`frontend/dist/` après un build : c'est ce que les postes d'intégration servent.

## Données (`backups/`)

| Fichier | Contenu |
|---|---|
| `project.json` | Projet (mots de passe en clair) |
| `ip_allocations.json` | Pools d'IP et journal d'attribution |
| `bays.json`, `switches.json`, `vlans.json` | Registres des équipements et VLAN |
| `naming_config.json` | Nomenclature des LIF |
| `deploy/state.json` | État du déroulé |
| `bay_backups/<ESN>/` | Sauvegardes de configuration des baies |
| `licenses/`, rapports, inspections | Fichiers déposés ou produits |

## Tests

```bash
.venv/bin/python -m unittest discover -s tests/inspect
```

Les fonctions qui écrivent sur la baie ont été validées sur la baie de lab
(Dorado 3000, firmware 6.1.8). Les docstrings de `dorado_api.py` indiquent la
date et le contexte de chaque validation.
