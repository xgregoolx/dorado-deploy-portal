"""Machine qui héberge le conteneur quorum : la machine du portail ("local")
ou un serveur distant joint en SSH ("ssh", via paramiko).

Toutes les commandes quorum (docker, quorum_ctl.sh, openssl) passent par
`QuorumHost.run`, les fichiers (bundle, CSR, certificats) par `put`/`get`.

SSH : mot de passe ou clé privée (texte PEM/OpenSSH). Clé d'hôte vérifiée à
la première connexion puis mémorisée dans `backups/quorum_known_hosts`
(une clé qui change ensuite est refusée). `sudo` optionnel quand le compte
n'est pas dans le groupe docker : `sudo -S` avec le mot de passe SSH, sinon
`sudo -n` (sudo sans mot de passe).
"""

import io
import os
import shlex
import shutil
import subprocess

import paramiko

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_DIR = os.path.join(PROJECT_ROOT, "quorum_docker")
KNOWN_HOSTS = os.path.join(PROJECT_ROOT, "backups", "quorum_known_hosts")
DEFAULT_REMOTE_DIR = "/opt/dorado-quorum"


class QuorumHostError(Exception):
    pass


class _TofuPolicy(paramiko.MissingHostKeyPolicy):
    """Première connexion : la clé est enregistrée. Ensuite paramiko compare
    lui-même et lève BadHostKeyException si elle change."""

    def missing_host_key(self, client, hostname, key):
        client.get_host_keys().add(hostname, key.get_name(), key)
        os.makedirs(os.path.dirname(KNOWN_HOSTS), exist_ok=True)
        client.save_host_keys(KNOWN_HOSTS)


def _load_key(text):
    errors = []
    for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return cls.from_private_key(io.StringIO(text))
        except (paramiko.SSHException, ValueError) as e:
            errors.append(str(e))
    raise QuorumHostError("Clé privée SSH illisible (formats acceptés : ed25519, ecdsa, rsa, sans phrase de passe)")


class QuorumHost:
    def __init__(self, cfg):
        self.mode = cfg.get("quorum_mode") or "local"
        self.sudo = str(cfg.get("quorum_sudo") or "0") == "1"
        self.host = cfg.get("quorum_ssh_host") or ""
        self.port = int(cfg.get("quorum_ssh_port") or 22)
        self.user = cfg.get("quorum_ssh_user") or ""
        self.password = cfg.get("quorum_ssh_password") or ""
        self.key = cfg.get("quorum_ssh_key") or ""
        self.dir = LOCAL_DIR if self.mode == "local" else (cfg.get("quorum_dir") or DEFAULT_REMOTE_DIR)
        self._client = None

    @property
    def label(self):
        return "machine du portail" if self.mode == "local" else f"{self.user}@{self.host}:{self.port}"

    # ------------------------------------------------------------------
    def __enter__(self):
        if self.mode == "ssh":
            if not (self.host and self.user and (self.password or self.key)):
                raise QuorumHostError("Serveur quorum SSH : hôte, utilisateur et mot de passe ou clé requis")
            client = paramiko.SSHClient()
            if os.path.exists(KNOWN_HOSTS):
                client.load_host_keys(KNOWN_HOSTS)
            client.set_missing_host_key_policy(_TofuPolicy())
            try:
                client.connect(self.host, port=self.port, username=self.user,
                               password=self.password or None,
                               pkey=_load_key(self.key) if self.key else None,
                               look_for_keys=False, allow_agent=False, timeout=15)
            except paramiko.BadHostKeyException:
                raise QuorumHostError(f"La clé SSH de {self.host} a changé depuis la première connexion : "
                                      f"connexion refusée (supprimer l'entrée dans {KNOWN_HOSTS} si c'est voulu)")
            except (paramiko.SSHException, OSError) as e:
                raise QuorumHostError(f"Connexion SSH à {self.label} impossible : {e}")
            self._client = client
        return self

    def __exit__(self, *exc):
        if self._client:
            self._client.close()
            self._client = None

    # ------------------------------------------------------------------
    def run(self, cmd, timeout=120, check=True, privileged=False, stdin_data=None):
        """Exécute `cmd` (bash) sur la machine quorum. `privileged` : commande
        docker, passée par sudo si configuré. Retourne (code, sortie)."""
        if privileged and self.sudo:
            inner = f"bash -c {shlex.quote(cmd)}"
            cmd = f"sudo -S -p '' {inner}" if self.password else f"sudo -n {inner}"
        if self.mode == "local":
            try:
                res = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout,
                                     input=(self.password + "\n" if privileged and self.sudo and self.password else None))
            except subprocess.TimeoutExpired:
                raise QuorumHostError(f"Délai dépassé ({timeout} s) : {cmd[:120]}")
            code, out = res.returncode, (res.stdout + res.stderr)
        else:
            try:
                stdin, stdout, stderr = self._client.exec_command(cmd, timeout=timeout)
                if privileged and self.sudo and self.password:
                    stdin.write(self.password + "\n")
                    stdin.flush()
                if stdin_data is not None:
                    stdin.write(stdin_data)
                stdin.channel.shutdown_write()
                out = stdout.read().decode(errors="replace") + stderr.read().decode(errors="replace")
                code = stdout.channel.recv_exit_status()
            except (paramiko.SSHException, OSError) as e:
                raise QuorumHostError(f"Commande SSH interrompue ({e}) : {cmd[:120]}")
        if check and code != 0:
            raise QuorumHostError(f"Échec ({code}) sur {self.label} : {cmd[:160]}\n{out.strip()[-600:]}")
        return code, out

    def put(self, local_path, remote_path):
        if self.mode == "local":
            if os.path.abspath(local_path) != os.path.abspath(remote_path):
                shutil.copyfile(local_path, remote_path)
            return
        sftp = self._client.open_sftp()
        try:
            sftp.put(local_path, remote_path)
        finally:
            sftp.close()

    def put_bytes(self, data, remote_path):
        if self.mode == "local":
            with open(remote_path, "wb") as f:
                f.write(data)
            return
        sftp = self._client.open_sftp()
        try:
            with sftp.open(remote_path, "wb") as f:
                f.write(data)
        finally:
            sftp.close()

    def get_bytes(self, remote_path):
        if self.mode == "local":
            with open(remote_path, "rb") as f:
                return f.read()
        sftp = self._client.open_sftp()
        try:
            with sftp.open(remote_path, "rb") as f:
                return f.read()
        finally:
            sftp.close()

    # ------------------------------------------------------------------
    def ctl(self, *args, timeout=300, container="dorado-quorum"):
        """quorum_ctl.sh sur la machine quorum (copié par le déploiement)."""
        quoted = " ".join(shlex.quote(str(a)) for a in args)
        _, out = self.run(f"cd {shlex.quote(self.dir)} && QUORUM_CONTAINER={shlex.quote(container)} ./quorum_ctl.sh {quoted}",
                          timeout=timeout, privileged=True)
        return out

    def docker_exec(self, container, cmd, timeout=60):
        _, out = self.run(f"docker exec {shlex.quote(container)} bash -c {shlex.quote(cmd)}", timeout=timeout, privileged=True)
        return out.strip()
