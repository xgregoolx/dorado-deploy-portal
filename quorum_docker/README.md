# Quorum server HyperMetro (conteneur)

Quorum server Huawei (`QuorumServer-Dorado_V6-linux.x86_64.deb`) packagé en conteneur.

## Persistance

La conf vit dans `./data/`, sur l'hôte. Elle est montée dans le conteneur :

| Hôte                   | Conteneur                          | Contenu                                         |
|------------------------|------------------------------------|-------------------------------------------------|
| `data/conf`            | `/opt/quorum_server/conf`          | `qs_conf.db`, clés KMC, CA, cert serveur, whitelist |
| `data/export_import`   | `/opt/quorum_server/export_import` | CSR/certs échangés avec les baies               |
| `data/log`             | `/opt/quorum_server/log`           | logs du démon et de qsadmin                     |

Au premier démarrage avec des dossiers vides, l'entrypoint les initialise depuis l'image. Ensuite, la conf existante est réutilisée telle quelle. Les fichiers appartiennent à root (droits 700/600, exigés par le paquet) : on les lit via `docker exec`, ou avec `sudo` sur l'hôte.

**Sauvegarde :** `sudo tar czf quorum_conf_$(date +%F).tgz -C data conf`. Les clés KMC et `qs_conf.db` vont ensemble : on ne restaure jamais l'un sans l'autre.

## Exploitation

```bash
docker compose up -d          # démarrage (restart: unless-stopped -> redémarre au boot)
docker compose logs -f
./quorum_ctl.sh status        # CA, cert, whitelist, liens établis
```

### Mise à jour du quorum

On remplace le `.deb`, puis :

```bash
docker compose build && docker compose up -d
```

La conf dans `data/` est conservée. Après la mise à jour, les baies se reconnectent seules, en environ 25 s.

### Installation neuve

```bash
docker compose up -d
./quorum_ctl.sh init --ip <IP hôte> --esn <ESN baie 1> --esn <ESN baie 2>
```

`init` est idempotent. Il fait dans l'ordre :
1. il ajoute l'IP d'écoute ;
2. il crée la CA interne `DoradoQuorumCA` ;
3. il **re-signe le certificat serveur du quorum** par cette CA. Sans ça, les baies le rejettent avec `unknown CA`, et `QuorumServerLink` échoue en `Authentication fails` ;
4. il remplit la whitelist. L'import du certificat vide la whitelist ; le script la sauvegarde avant et la restaure après.

### Signer le CSR HyperMetro d'une baie

```bash
./quorum_ctl.sh whitelist <ESN>
./quorum_ctl.sh sign baie.csr baie.crt cps_ca.crt
```

On importe ensuite `baie.crt` et `cps_ca.crt` sur la baie : `import_certificate_files` puis `activate_hypermetro_cert`.
