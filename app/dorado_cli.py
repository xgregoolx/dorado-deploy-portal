"""Client CLI (SSH, port 22) pour les baies Dorado V6.

Complément à `dorado_api.py` (REST/DeviceManager, port 8088) : certaines
opérations n'existent qu'en CLI, ex. `change system restore_factory_setting`.

Le CLI Huawei est un shell interactif propriétaire (pas d'exec_command one-shot
fiable) : on ouvre un canal shell avec paramiko, on envoie la commande suivie
d'un retour chariot, et on lit la sortie jusqu'à accalmie. Certaines commandes
demandent une confirmation interactive (ex. "(y/n)") : `confirm` envoie une
réponse supplémentaire après la commande.
"""

import time

import paramiko


class DoradoCLIError(Exception):
    pass


class DoradoCLI:
    def __init__(self, ip, user, password, port=22, timeout=10):
        self.ip = ip
        self.user = user
        self.password = password
        self.port = port
        self.timeout = timeout
        self.client = None
        self.shell = None

    def connect(self):
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self.client.connect(
            self.ip,
            port=self.port,
            username=self.user,
            password=self.password,
            timeout=self.timeout,
            look_for_keys=False,
            allow_agent=False,
        )
        self.shell = self.client.invoke_shell()
        self._drain(wait=1.0)

    def _drain(self, wait=0.5):
        """Lit tout ce qui est disponible sur le canal, avec une petite
        pause pour laisser le temps à la baie de finir d'écrire."""
        time.sleep(wait)
        output = ""
        while self.shell.recv_ready():
            output += self.shell.recv(65535).decode("utf-8", errors="ignore")
            time.sleep(0.2)
        # Pager "--More--" : le CLI Huawei attend un caractère pour continuer
        # (espace = page suivante, q/Q = quitter). On vide systématiquement
        # pour ne pas laisser de pagination active avant la commande suivante.
        # Recherche "--More--" n'importe où dans le buffer (pas en suffixe
        # exact) : le flux peut arriver en plusieurs morceaux et le marqueur
        # être suivi de séquences de contrôle du terminal.
        while "--More--" in output:
            self.shell.send("q")
            time.sleep(0.3)
            more = ""
            while self.shell.recv_ready():
                more += self.shell.recv(65535).decode("utf-8", errors="ignore")
                time.sleep(0.2)
            if not more:
                break
            output += more
        return output

    def run(self, command, wait=1.5, confirm=None, confirm_wait=1.5):
        """Envoie une commande CLI et retourne la sortie brute.

        confirm : si la commande déclenche une invite de confirmation
        (ex. "y"), fournir la réponse à envoyer après la commande.
        """
        if not self.shell:
            raise DoradoCLIError("Session non connectée (appeler connect() d'abord)")
        self.shell.send(command + "\n")
        output = self._drain(wait)
        if confirm is not None:
            self.shell.send(confirm + "\n")
            output += self._drain(confirm_wait)
        return output

    def run_auto_confirm(self, command, answer="y", max_confirms=5, wait=1.5, confirm_wait=2.0):
        """Comme `run()`, mais répond automatiquement à une cascade
        d'invites "(y/n)" (nombre réel inconnu à l'avance, ex.
        `restore system factory_mode`), au lieu d'un nombre fixe de
        `confirm=` codé en dur. S'arrête dès qu'aucune invite n'est détectée
        dans la fin de la sortie, ou après `max_confirms` réponses (garde-fou).
        """
        if not self.shell:
            raise DoradoCLIError("Session non connectée (appeler connect() d'abord)")
        self.shell.send(command + "\n")
        output = self._drain(wait)
        chunk = output
        for _ in range(max_confirms):
            # On ne répond que si le dernier morceau reçu se TERMINE par
            # l'invite - pas juste "contient (y/n) quelque part dans le
            # cumul", qui peut encore matcher un prompt déjà répondu plus
            # tôt et provoquer une réponse "y" envoyée en trop (testée :
            # elle atterrit comme commande invalide au prompt suivant).
            if not chunk.rstrip().endswith("(y/n)"):
                break
            self.shell.send(answer + "\n")
            chunk = self._drain(confirm_wait)
            output += chunk
            if not chunk.strip():
                break
        return output

    def connect_with_empty_password(self, username="admin"):
        """Connexion initiale juste après un factory reset, quand le compte
        n'a pas encore de mot de passe. CONFIRMÉ par l'Administrator Guide
        officiel (§5 et §6, procédure de connexion série) : "press Enter
        directly when the system prompts you to input the password" - on
        envoie une chaîne vide comme mot de passe SSH.
        """
        self.user = username
        self.password = ""
        self.connect()

    def initialize_password_via_shell(self, new_password, wait=2):
        """À utiliser juste après connect_with_empty_password() : la baie
        passe directement en mode "Passwd_init" et affiche deux invites
        (PAS des confirmations (y/n), directement les valeurs à saisir) :
            *****Please enter new password for {user}:*****
            *****Please re-enter new password for {user}:*****
        Séquence confirmée par l'Administrator Guide officiel (§5.3/§6.6,
        récupération de mot de passe via console série) - PAS ENCORE
        TESTÉE en conditions réelles sur cette baie (nécessite un factory
        reset préalable).
        """
        output = self._drain(wait)
        self.shell.send(new_password + "\n")
        output += self._drain(wait)
        self.shell.send(new_password + "\n")
        output += self._drain(wait)
        return output

    def close(self):
        if self.client:
            self.client.close()
        self.client = None
        self.shell = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# ----------------------------------------------------------------------
# Retour usine (PROGRESS.md §7.1, §7.2, §14.2) : séquence validée deux fois
# en manuel sur le lab, automatisée ici.
# ----------------------------------------------------------------------
FACTORY_IP_A = "192.168.128.101"
FACTORY_IP_B = "192.168.128.102"
IBMC_DEFAULT_USER = "admin"
IBMC_DEFAULT_PASSWORD = "Admin@storage"


def factory_reset(ip, user, password, log=print):
    """`change user_mode current_mode user_mode=developer` (2 confirmations)
    puis `restore system factory_mode` (2 confirmations + ressaisie du mot de
    passe actuel). La session tombe ~1 min après « Processing ». Retourne la
    sortie brute ; lève DoradoCLIError si la commande n'a pas été acceptée."""
    with DoradoCLI(ip, user, password, timeout=20) as cli:
        out = cli.run_auto_confirm("change user_mode current_mode user_mode=developer")
        if "developer:/>" not in out:
            raise DoradoCLIError(f"Passage en mode developer refusé : {out.strip()[-300:]}")
        log("mode developer")
        out = cli.run_auto_confirm("restore system factory_mode", confirm_wait=3.0)
        # 3e invite : ressaisie du mot de passe actuel (pas un « y/n »).
        if "assword" in out[-200:]:
            cli.shell.send(password + "\n")
            out += cli._drain(8)
        if "successfully" not in out and "Processing" not in out:
            raise DoradoCLIError(f"Retour usine non accepté : {out.strip()[-400:]}")
        log("retour usine accepté par la baie")
        return out


def ibmc_power_on(ip=FACTORY_IP_A, user=IBMC_DEFAULT_USER, password=IBMC_DEFAULT_PASSWORD):
    """Après le retour usine, le cluster reste éteint : seul l'iBMC répond
    en SSH sur l'IP usine (banner « Welcome to RTOS »). `cliset -d
    clusterpoweron 1` le rallume. Retourne True si l'iBMC a accepté, None si
    ce n'est pas l'iBMC qui répond (cluster déjà démarré ou mauvais compte)."""
    try:
        cli = DoradoCLI(ip, user, password, timeout=15)
        cli.connect()
    except (paramiko.SSHException, OSError):
        return None
    try:
        out = cli.run("help", wait=2)
        if "clusterpoweron" not in out:
            return None
        out = cli.run("cliset -d clusterpoweron 1", wait=5)
        if "OK" not in out:
            raise DoradoCLIError(f"iBMC : mise sous tension refusée : {out.strip()[-300:]}")
        return True
    finally:
        cli.close()
