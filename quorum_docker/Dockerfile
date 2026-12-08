FROM ubuntu:22.04

COPY QuorumServer-Dorado_V6-linux.x86_64.deb /tmp/qs.deb
RUN apt-get update \
    && apt-get install -y --no-install-recommends sudo openssl \
    && ln -sf bash /bin/sh \
    && dpkg -i /tmp/qs.deb \
    && rm -f /tmp/qs.deb \
    && rm -rf /var/lib/apt/lists/* \
    && for d in conf export_import log; do cp -a /opt/quorum_server/$d /opt/quorum_server/$d.dist; done

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh

# conf/ export_import/ log/ sont montés depuis l'hôte (cf docker-compose.yml) ;
# l'entrypoint les initialise depuis *.dist s'ils sont vides.
VOLUME ["/opt/quorum_server/conf", "/opt/quorum_server/export_import", "/opt/quorum_server/log"]

WORKDIR /opt/quorum_server
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
