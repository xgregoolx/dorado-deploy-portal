#!/bin/bash
# Démarrage du quorum server Huawei dans le conteneur.
# - initialise conf/ export_import/ log/ depuis l'image si le volume monté est vide
#   (premier démarrage) ; sinon la conf persistée est utilisée telle quelle ;
# - réapplique les droits attendus par le paquet (cf postinst) ;
# - lance quorum_serverd en avant-plan (il ne fork pas) comme process principal.
set -e
QS=/opt/quorum_server

for d in conf export_import log; do
    if [ -z "$(ls -A "$QS/$d" 2>/dev/null)" ]; then
        echo "[entrypoint] $d vide -> initialisation depuis l'image"
        cp -a "$QS/$d.dist/." "$QS/$d/"
    fi
done

chown -R root:root "$QS/conf" "$QS/export_import" "$QS/log"
chmod 700 "$QS/conf" "$QS/export_import" "$QS/log"
find "$QS/conf" "$QS/log" -type f -exec chmod 600 {} +

cd "$QS"
exec ./bin/quorum_serverd </dev/null
