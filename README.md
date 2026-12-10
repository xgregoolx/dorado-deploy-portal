# Portail de déploiement Huawei OceanStor Dorado

Portail web (Flask + React) qui automatise la mise en service d'une ou deux baies
Huawei OceanStor Dorado **et des switchs de stockage Huawei qui les relient**,
de la sortie d'usine jusqu'au rapport d'installation.

## Ce que le portail automatise

**Switchs de stockage** (paire Huawei CloudEngine S6730-H, optionnelle) :
- une paire, ou **une paire par salle** avec deux baies (HyperMetro sur deux
  salles) : SW1/SW2 avec la 1re baie, SW3/SW4 avec la 2e, chacune en M-LAG,
  reliées par le **lien inter-salles** (Eth-Trunk M-LAG dos à dos, mêmes ports
  sur les quatre switchs, en trunk sur tous les VLAN de stockage) ;
- amorçage jour 0 de chaque switch par le **câble console** : mot de passe,
  compte du portail, IP de management, SSH et NETCONF ;
- création des **VLAN** de stockage ;
- **M-LAG** entre les deux switchs : DFS-group, détection dual-active par le
  management, peer-link ;
- **VLAN des ports Dorado** : le câblage est relevé dans la table MAC des
  switchs, puis chaque port est mis en access dans le VLAN de son réseau
  (service ou réplication) ;
- vue de la façade des switchs : état des ports, VLAN, ports du peer-link,
  rôle M-LAG, port Dorado raccordé et son rôle.

**Baies Dorado** :
- identification des baies sorties d'usine (même IP 192.168.128.101) par scan
  ARP et ESN de la licence, puis IP de management définitives : prises dans la
  plage, ou **imposées par le client** contrôleur par contrôleur (section Baies
  du projet) ;
- licence, storage pool, NTP, DNS, fuseau horaire (Europe/Paris par défaut) ;
- interfaces de service (iSCSI, NFS, CIFS) et de réplication, choix des ports
  sur la vue arrière ; ports FC (WWPN à transmettre pour le zoning) ;
- plages IP par rôle communes aux baies, ou **une plage par baie** (salles ou
  sites sur des sous-réseaux différents : plage, passerelle et VLAN propres) ;
- iSCSI et réplication sur **deux sous-réseaux** (deuxième fault domain /
  fabric, case « 2ᵉ sous-réseau (FT2) ») : plage, passerelle et VLAN propres au
  FT2 ; en adresses imposées, les IP des deux sous-réseaux vont dans la même
  liste par contrôleur, chacune prend le masque, la passerelle et le VLAN de son
  sous-réseau (port switch compris) ; en réplication, le maillage n'attend que
  les liens entre LIF d'un même sous-réseau (FT1↔FT1, FT2↔FT2) ;
- deux modes d'adressage par réseau (management, service, réplication) :
  **plage**, où le portail attribue les IP, ou **adresses imposées** par le
  client, déclarées dans le projet (IP de chaque contrôleur A à D et switch pour le
  management, liste d'IP par contrôleur A à D pour les LIF : chaque port prend la
  suivante) ; une IP peut aussi être saisie à la création d'une LIF ;
- inspection de mise en service (checklist « Site Deployment Quality Inspection »)
  et rapports HTML ;
- hosts, initiateurs, LUN et mapping (tailles saisies en Gio ou Tio, groupe de hosts choisi dans une liste).

**Réplication entre deux baies** :
- HyperMetro : compte remote device administrator, remote device, domaine
  HyperMetro, déploiement du quorum (conteneur Docker) et certificats quorum
  (export, signature, import) ;
- ou HyperReplication.

Validé en lab sur Dorado 3000 (firmware 6.1.8) et switchs S6730-H
(YunShan V600R024C10 / V600R025C00). Le firmware Dorado est le même sur
toute la gamme actuelle.

> Le portail n'a **pas d'authentification** et conserve les mots de passe des
> baies et des switchs en clair dans `backups/`. À utiliser sur un poste
> d'intégration dédié.

## Documentation

- [Réseaux et adressage IP](docs/reseaux.md) : plages, adresses imposées,
  plage par baie, 2ᵉ sous-réseau FT1/FT2, VLAN, pools, contrôles ;
- [Déroulé de déploiement](docs/deroule.md) : étapes, réplication, opérations
  sur une baie existante ;
- [Architecture](docs/architecture.md) : modules, API, frontend, données ;
- [Quorum HyperMetro](hypermetro.md) et [conteneur quorum](quorum_docker/README.md).

## Poste d'intégration

**Linux obligatoire** pour le déroulé guidé (testé sous Ubuntu 24.04, Python 3.12).
Windows natif n'est pas supporté : le scan ARP qui distingue les deux baies
sorties d'usine (même IP 192.168.128.101), la vérification du réseau usine et
le quorum en mode local reposent sur `ip`, `sudo`, `bash` et `docker`.

Depuis un poste Windows, utiliser :
- une VM Ubuntu avec une carte réseau **en mode pont (bridge)** sur l'interface
  du réseau de management (pas en NAT : l'ARP doit atteindre les baies) ;
- ou une clé USB Ubuntu bootable.

WSL2 est déconseillé (NAT par défaut, accès série USB compliqué).

**Matériel**, si le portail amorce les switchs : un **adaptateur USB-série** et
le câble console Huawei (RJ45). Il apparaît comme `/dev/ttyUSB0` ; dans une VM,
le passer à la VM (filtre USB VirtualBox / VMware). Le compte doit pouvoir
l'ouvrir :

```bash
sudo usermod -aG dialout $USER
```

(se déconnecter puis se reconnecter pour que le groupe soit pris en compte).

## Installation

Paquets système (Ubuntu/Debian) :

```bash
sudo apt install -y python3 python3-venv git
```

Récupération et environnement Python :

```bash
git clone <url-du-dépôt> dorado-portal
```

```bash
cd dorado-portal
```

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

Node.js n'est **pas** nécessaire : l'interface compilée (`frontend/dist/`) est
versionnée. Pour la modifier : `cd frontend && npm ci && npm run build`.

### Droits sudo pour le scan ARP

Seul `app/net_helper.py` a besoin de root. Ajouter la règle (remplacer
`<utilisateur>` et `<dépôt>` par le compte et le chemin absolu du clone) :

```bash
sudo visudo -f /etc/sudoers.d/dorado-portal
```

```
<utilisateur> ALL=(root) NOPASSWD: <dépôt>/.venv/bin/python <dépôt>/app/net_helper.py *
```

La ligne exacte est aussi affichée par le préflight du portail si elle manque.

### Accès au réseau usine des baies

Les baies sortent d'usine en 192.168.128.101/16 (et .102). Le poste doit avoir
une adresse dans 192.168.0.0/16 sur l'interface de management, à reposer après
chaque redémarrage :

```bash
sudo ip addr add 192.168.128.10/16 dev <interface>
```

### Switchs de stockage

Pour que le portail configure les switchs, choisir **« Switchs Huawei »** dans
le projet (sinon le réseau est considéré comme géré par le client). À préparer :
- les deux switchs **en configuration usine**, câblés entre eux pour le
  peer-link (deux ports recommandés) et sur le réseau de management (MEth0/0/0) ;
- dans la plage de management du projet, **2 IP de plus** pour les switchs
  (en plus des 2 IP par baie) ;
- le compte et le mot de passe que le portail posera sur les switchs ;
- les VLAN de stockage (section VLANs) et le VLAN de chaque réseau de service
  et de réplication ; un réseau sans VLAN reste dans le VLAN 1.

Pendant le déroulé, le portail demande de brancher le câble console sur le
switch 1, puis sur le switch 2. Après l'amorçage, tout passe par le réseau
(NETCONF sur SSH, port 22). Le préflight signale un mot de passe, un VLAN ou
un adaptateur console manquant.

**Sans accès console** (portail installé loin des switchs, par exemple sur la
machine quorum) : l'ingénieur pose lui-même l'IP de management et l'accès
NETCONF sur chaque switch, puis saisit ces IP dans le projet (« IP de
management SW1 / SW2 », section Switchs Huawei). Le portail réserve ces IP dans
la plage de management et, s'il joint le switch en NETCONF avec le compte du
projet, saute l'amorçage console et enchaîne VLAN, M-LAG et VLAN des ports.
Configuration minimale à appliquer sur chaque switch :

```
system-view
sysname <nom>
aaa
 local-user <compte> password irreversible-cipher <mot de passe>
 local-user <compte> privilege level 3
 local-user <compte> service-type ssh http
 local-user <compte> password-force-change disable
 quit
interface MEth0/0/0
 ip address <IP> <masque>
 quit
stelnet server enable
snetconf server enable
ssh server-source -i MEth0/0/0
ssh user <compte>
ssh user <compte> authentication-type password
ssh user <compte> service-type all
user-interface vty 0 4
 authentication-mode aaa
 protocol inbound ssh
 quit
commit
return
save
```

(`commit` ne sert qu'en mode de validation en deux temps ; sinon la commande
est refusée sans conséquence.)

### Serveur quorum (HyperMetro)

Le quorum tourne dans un conteneur Docker, soit sur le poste du portail (mode
« local »), soit sur un serveur Linux x86_64 joint en SSH (mode « ssh »,
recommandé en production). Dans les deux cas :
- Docker installé sur la machine quorum ; compte dans le groupe `docker`, sinon
  cocher l'option « sudo » dans le portail ;
- l'IP du quorum portée par cette machine ;
- le paquet Huawei `QuorumServer-Dorado_V6-linux.x86_64.deb` (support Huawei,
  **non fourni dans ce dépôt**) copié dans `quorum_docker/`.

Le portail construit l'image, lance le conteneur et gère les certificats
(export, signature, import). Détails : `quorum_docker/README.md` et `hypermetro.md`.

## Lancement

```bash
.venv/bin/python main.py
```

Puis ouvrir <http://127.0.0.1:5000/>.

Variables d'environnement :

| Variable | Défaut | Rôle |
|---|---|---|
| `PORTAL_HOST` | `127.0.0.1` | `0.0.0.0` pour accéder au portail depuis un autre poste (ex. navigateur Windows vers la VM) |
| `PORTAL_PORT` | `5000` | Port d'écoute |
| `PORTAL_DEBUG` | désactivé | `1` pour le mode debug Flask (développement uniquement) |

## Données

Tout ce que le portail produit est écrit dans `backups/` (non versionné) :
projet, registre des baies et switches, plages IP, licences déposées, état du
déroulé de déploiement (reprise après redémarrage), rapports d'installation.
Pour repartir de zéro sur un nouveau site, archiver puis vider ce dossier.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests/inspect
```
