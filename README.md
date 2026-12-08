# Portail de déploiement Huawei OceanStor Dorado V6

Portail web (Flask + React) qui automatise la mise en service d'une ou deux baies
Dorado V6 : pool de stockage, licence, NTP, DNS, interfaces de management,
interfaces de service (iSCSI, NFS, CIFS, FC), interfaces de réplication, puis
HyperMetro (compte remote device administrator, remote device, domaine, quorum
et certificats quorum).

> Le portail n'a **pas d'authentification** et conserve les mots de passe des
> baies en clair dans `backups/`. À utiliser sur un poste d'intégration dédié.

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
