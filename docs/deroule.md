# Déroulé de déploiement

Ce que fait le portail, dans l'ordre, une fois le projet rempli (page Projet)
et le préflight au vert. Le plan est construit par `app/preflight.py`
(`build_plan`) selon le projet, et exécuté par `app/deploy.py` (page
**Déploiement**).

## Fonctionnement

- Les étapes s'enchaînent dans un thread. Leur état est enregistré dans
  `backups/deploy/` : après un redémarrage du portail, le déroulé reprend où il
  s'était arrêté.
- Une étape peut **attendre l'opérateur** (câble console à brancher, ports à
  choisir dans la vue arrière, zoning FC à confirmer…) : bouton **Continuer**.
  Certaines attentes acceptent **Ignorer**.
- En cas d'erreur, le message de la baie ou du switch est affiché ; corriger
  puis **Réessayer**. Les étapes sont idempotentes : ce qui est déjà en place
  n'est pas refait.

## Étapes

Selon le projet (switchs Huawei ou non, une ou deux baies, protocoles,
réplication) :

| # | Étape | Contenu |
|---|---|---|
| 1 | Réseau : switch 1 | Amorçage par câble console : compte, IP de management, SSH/NETCONF, VLAN. Sautée si l'IP du switch est saisie dans le projet et qu'il répond en NETCONF. |
| 2 | Réseau : switch 2 | Idem sur le 2ᵉ switch. |
| 3 | Réseau : M-LAG | DFS-group, détection dual-active par le management, peer-link ; attente de l'appairage. |
| 4 | Baie : identification et management | Scan ARP sur l'IP d'usine (192.168.128.101), départage des baies par l'ESN de la licence, IP de management définitives sur tous les contrôleurs. |
| 5 | Baie : configuration | Licence, storage pool, NTP, DNS. |
| 6 | Baie : interfaces | L'opérateur choisit les ports sur la vue arrière (onglet Matériel) et crée les LIF de service et de réplication, puis Continuer. Voir [réseaux](reseaux.md). |
| 7 | Baie : ports FC | WWPN à transmettre à l'équipe SAN, confirmation du zoning, état des liens. |
| 8 | Réseau : VLAN des ports Dorado | Câblage relevé dans la table MAC des switchs ; chaque port Dorado mis en access dans le VLAN de son réseau (et de son sous-réseau FT1/FT2). |
| 9 | Vérification d'installation | Inspection de chaque baie, rapports HTML. |
| 10 | Hosts et initiateurs | Hosts, groupes, initiateurs iSCSI (IQN) / FC (WWPN). |
| 11 | HyperMetro / HyperReplication | Voir ci-dessous. |
| 12 | Mapping des LUN | LUN (répliquées le cas échéant) présentées aux hosts. |
| 13 | Rapport d'installation | Rapport lu sur les équipements, schéma des connexions, sauvegarde du projet. |

Les étapes 4 à 7 sont répétées pour chaque baie.

## Réplication

Workflow `app/hypermetro.py` (page **HyperMetro**, aussi lancé par le
déroulé) :

1. Pré-vérifications : connexion aux deux baies, ESN, LIF de réplication.
2. Compte *remote device administrator* sur la baie distante.
3. Remote device depuis la baie locale (paire de LIF dans un même sous-réseau,
   ou découverte par la fabric en lien FC).
4. Maillage des ports de réplication : un groupe de ports par baie, associés au
   remote device. Liens attendus : paires de LIF d'un même sous-réseau.
5. Conteneur quorum : installation sur la machine quorum (locale ou SSH).
6. Conteneur quorum : IP, CA, certificat serveur, whitelist des ESN.
7. et 8. Certificats HyperMetro de chaque baie : export de la CSR, signature par
   la CA du quorum, import.
9. et 10. Quorum server et ses liens sur chaque baie.
11. Domaine HyperMetro, puis association du quorum au domaine.

HyperReplication s'arrête après l'étape 4 (pas de quorum ni de domaine). Le
quorum peut aussi être préparé seul (site tiers) depuis la page HyperMetro.
Détails du quorum : [`hypermetro.md`](../hypermetro.md) et
[`quorum_docker/README.md`](../quorum_docker/README.md).

## Opérations sur une baie existante

Page de la baie, onglet **Sauvegarde et reset** (`app/bay_ops.py`) :
- **Sauvegarde** de la configuration (JSON dans `backups/bay_backups/<ESN>/`) ;
- **Restauration** d'une sauvegarde : IP de management, licence, pool, NTP/DNS,
  LIF, hosts, LUN, liaison de réplication, LUN répliquées ;
- **Nettoyage** (sauvegarde automatique d'abord) : mappings, réplication, LUN,
  hosts, LIF, pool ;
- **Retour usine**.

Chaque opération a un mode « à blanc » qui liste ce qui serait fait.

## Changer les IP de management d'une baie en HyperMetro

Le quorum bloque le changement d'IP de management : retirer le quorum du
domaine, changer les IP, puis recréer le quorum (relancer le workflow
HyperMetro, qui ne refait que ce qui manque).
