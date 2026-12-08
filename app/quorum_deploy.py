"""Déploiement du conteneur quorum sur la machine quorum (cf quorum_host.py).

Idempotent :
  1. machine : x86_64, docker accessible, IP du quorum portée par la machine ;
  2. conteneur déjà présent et sain -> seul quorum_ctl.sh est remis à jour ;
  3. sinon : dossier `<dir>` (+ data/conf, data/export_import, data/log),
     envoi du bundle (Dockerfile, entrypoint.sh, quorum_ctl.sh, .deb) si
     différent, image construite sur place (ubuntu:22.04 téléchargée par la
     machine quorum) ou, si la construction échoue (site sans Internet),
     image du portail transférée (docker save | docker load) ;
  4. conteneur lancé comme docker-compose.yml : réseau hôte, redémarrage
     automatique, healthcheck sur le port d'administration 30001 ;
  5. attente de l'état healthy.
"""

import hashlib
import os
import shlex
import subprocess
import tempfile
import time

from app.quorum_host import LOCAL_DIR, QuorumHostError

IMAGE = "dorado-quorum-server:x86"
DEB = "QuorumServer-Dorado_V6-linux.x86_64.deb"
BUNDLE = ["Dockerfile", "entrypoint.sh", "quorum_ctl.sh", DEB]
QUORUM_PORT = 30002
HEALTH_TIMEOUT = 120


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def container_state(host, container):
    """(état, santé) du conteneur, ou (None, None) s'il n'existe pas."""
    code, out = host.run(f"docker inspect -f '{{{{.State.Status}}}}|{{{{if .State.Health}}}}{{{{.State.Health.Status}}}}{{{{end}}}}' "
                         f"{shlex.quote(container)}", check=False, privileged=True)
    if code != 0:
        return None, None
    state, _, health = out.strip().partition("|")
    return state, health or None


def check_host(host, quorum_ip):
    """Pré-requis de la machine. Retourne un dict d'informations."""
    _, arch = host.run("uname -m")
    if arch.strip() != "x86_64":
        raise QuorumHostError(f"Le paquet quorum est x86_64, la machine est {arch.strip()}")
    code, out = host.run("docker version --format '{{.Server.Version}}'", check=False, privileged=True)
    if code != 0:
        hint = " (compte hors du groupe docker : cocher « sudo »)" if "permission denied" in out.lower() else ""
        raise QuorumHostError(f"Docker indisponible sur {host.label}{hint} : {out.strip()[-300:]}")
    _, addrs = host.run("ip -4 -o addr show 2>/dev/null || hostname -I")
    if quorum_ip and quorum_ip not in addrs.split() and f"{quorum_ip}/" not in addrs:
        raise QuorumHostError(f"L'IP du quorum {quorum_ip} n'est pas portée par {host.label} : "
                              "les baies doivent joindre le quorum sur une IP de cette machine")
    return {"docker": out.strip()}


def _port_busy(host, quorum_ip):
    _, out = host.run(f"ss -ltnH '( sport = :{QUORUM_PORT} )' 2>/dev/null || true", check=False)
    return any(f"{quorum_ip}:{QUORUM_PORT}" in l or f"0.0.0.0:{QUORUM_PORT}" in l or f"*:{QUORUM_PORT}" in l
               for l in out.splitlines())


def _sync_bundle(host, log, files=BUNDLE):
    """Envoie les fichiers absents ou différents. Retourne True si le .deb a changé."""
    host.run(f"mkdir -p {shlex.quote(host.dir)}/data/conf {shlex.quote(host.dir)}/data/export_import "
             f"{shlex.quote(host.dir)}/data/log {shlex.quote(host.dir)}/certs", privileged=True)
    if host.mode == "ssh" and host.sudo:
        host.run(f"chown {shlex.quote(host.user)} {shlex.quote(host.dir)} {shlex.quote(host.dir)}/certs", privileged=True)
    deb_changed = False
    for name in files:
        local = os.path.join(LOCAL_DIR, name)
        remote = f"{host.dir}/{name}"
        _, out = host.run(f"sha256sum {shlex.quote(remote)} 2>/dev/null || true", check=False)
        if out.split()[:1] == [_sha256(local)]:
            continue
        host.put(local, remote)
        log(f"{name} envoyé ({os.path.getsize(local) // 1024} Kio)")
        if name == DEB:
            deb_changed = True
    host.run(f"chmod 755 {shlex.quote(host.dir)}/quorum_ctl.sh {shlex.quote(host.dir)}/entrypoint.sh")
    return deb_changed


def _image_present(host):
    code, _ = host.run(f"docker image inspect {IMAGE} >/dev/null 2>&1", check=False, privileged=True)
    return code == 0


def _build_or_transfer(host, log):
    log(f"construction de l'image {IMAGE} sur {host.label} (téléchargement d'ubuntu:22.04)")
    code, out = host.run(f"cd {shlex.quote(host.dir)} && docker build -q -t {IMAGE} .", timeout=1200, check=False,
                         privileged=True)
    if code == 0:
        log("image construite")
        return
    log(f"construction impossible ({out.strip().splitlines()[-1][:200] if out.strip() else code}), "
        "transfert de l'image du portail")
    if host.mode == "local":
        raise QuorumHostError(f"Construction de l'image impossible : {out.strip()[-400:]}")
    if subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode != 0:
        res = subprocess.run(["docker", "build", "-q", "-t", IMAGE, LOCAL_DIR], capture_output=True, text=True, timeout=1200)
        if res.returncode != 0:
            raise QuorumHostError(f"Ni la machine quorum ni le portail ne peuvent construire l'image : {res.stderr[-300:]}")
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "quorum_image.tar.gz")
        with open(archive, "wb") as f:
            save = subprocess.Popen(["docker", "save", IMAGE], stdout=subprocess.PIPE)
            subprocess.run(["gzip", "-1"], stdin=save.stdout, stdout=f, check=True)
            save.wait()
        log(f"image exportée ({os.path.getsize(archive) // (1024 * 1024)} Mio), envoi")
        remote = f"{host.dir}/quorum_image.tar.gz"
        host.put(archive, remote)
    host.run(f"gunzip -c {shlex.quote(remote)} | docker load && rm -f {shlex.quote(remote)}", timeout=600, privileged=True)
    log("image chargée")


def _run_container(host, container, network):
    d = shlex.quote(host.dir)
    host.run(
        f"docker run -d --name {shlex.quote(container)} --network {network} --restart unless-stopped --init "
        f"-v {d}/data/conf:/opt/quorum_server/conf -v {d}/data/export_import:/opt/quorum_server/export_import "
        f"-v {d}/data/log:/opt/quorum_server/log "
        "--health-cmd 'bash -c \"exec 3<>/dev/tcp/127.0.0.1/30001\"' --health-interval 30s --health-timeout 5s "
        f"--health-retries 3 --health-start-period 20s {IMAGE}", privileged=True)


def deploy(host, quorum_ip, container="dorado-quorum", network="host", log=print, dry_run=False, sleep=time.sleep):
    """Retourne (fait, détail). En dry_run, rien n'est écrit."""
    info = check_host(host, quorum_ip)
    log(f"{host.label} : docker {info['docker']}, IP {quorum_ip} présente")
    state, health = container_state(host, container)
    if state == "running" and health == "healthy":
        if not dry_run:
            _sync_bundle(host, log, files=["quorum_ctl.sh"])
        return True, f"conteneur {container} déjà en place sur {host.label} (healthy)"
    if dry_run:
        return False, f"conteneur {container} à {'démarrer' if state else 'installer'} sur {host.label}"

    deb_changed = _sync_bundle(host, log)
    if deb_changed or not _image_present(host):
        _build_or_transfer(host, log)
    if state is None:
        if network == "host" and _port_busy(host, quorum_ip):
            raise QuorumHostError(f"Le port {QUORUM_PORT} est déjà utilisé sur {host.label} par un autre processus")
        _run_container(host, container, network)
        log(f"conteneur {container} lancé")
    elif state != "running":
        host.run(f"docker start {shlex.quote(container)}", privileged=True)
        log(f"conteneur {container} redémarré (était {state})")
    deadline = time.monotonic() + HEALTH_TIMEOUT
    while time.monotonic() < deadline:
        state, health = container_state(host, container)
        if state == "running" and health == "healthy":
            return True, f"conteneur {container} installé et healthy sur {host.label}"
        if state not in ("running", "created", "restarting"):
            break
        sleep(5)
    _, logs = host.run(f"docker logs --tail 20 {shlex.quote(container)}", check=False, privileged=True)
    raise QuorumHostError(f"Conteneur {container} pas healthy (état {state}/{health}) :\n{logs.strip()[-600:]}")
