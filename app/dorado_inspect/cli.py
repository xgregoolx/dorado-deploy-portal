"""Transport CLI : session SSH interactive (TTY) vers la baie, ou rejeu de sorties capturées.

L'exécution d'une commande reproduit la classification de cliUtil.excuteCmdInCliMode :
une sortie vide, sans privilège ou contenant un mot de la liste noire (« Error: »…) donne
NOCHECK ; « does not support » ou une licence absente donne NOSUPPORT.

On utilise un vrai TTY comme SmartKit : sur une commande inexistante, la CLI affiche alors une
ligne « ^ » que les scripts interprètent comme « pas de privilège » et non comme une erreur.

Modes CLI (constaté sur 6.1.8) :
- admin       « admin:/> »            commandes `show` ordinaires ;
- developer   « developer:/> »        `change user_mode current_mode user_mode=developer` + 2 × « y » ;
- debug       « admin:/diagnose> »    `debug` depuis developer (commandes `eam … -devm`) ;
- minisystem  « Storage: minisystem> » `minisystem` depuis developer (`ps -C daemon`) ; sortie : exit + « y ».
Après une commande refusée (« ^ »), la CLI recopie la saisie sur la ligne du prompt : on l'efface
par Ctrl-C avant la commande suivante.
"""
import dataclasses
import os
import re
import time

from .model import Evidence, Status

BLACKLIST = [
    "-bash:", "minisystem>", "upgrade:/>", "System is in safe mode", "System is not ready",
    "The system is powering off", "The system failed to be started", "system is busy",
    "Processing...", "Socket connect failed", "Failed to process the message",
    "Operation timeout", "Receive message time out", "Error:", "Error :",
]

# Prompt en fin de tampon ; le groupe 2 capte une saisie recopiée par la CLI après une erreur.
PROMPT_RE = re.compile(r"(?m)^([\w.@-]*:/(?:diagnose)?>|Storage: minisystem>|minisystem>|Storage:~ #)(.*)$")
DEVELOPER_PROMPT = "developer:/>"
DEBUG_PROMPT = ":/diagnose>"
CONFIRM_RE = re.compile(r"\(y/n\)\s*:?\s*$", re.I)


@dataclasses.dataclass
class CmdResult:
    command: str
    text: str
    status: Status  # PASS = exploitable ; NOCHECK / NOSUPPORT sinon
    reason: str = ""

    @property
    def ok(self):
        return self.status == Status.PASS


def has_privilege(text):
    for line in text.splitlines():
        if line.strip() == "^" or "does not have the permission" in line:
            return False
    return True


def classify(command, text):
    if not text.strip():
        return CmdResult(command, text, Status.NOCHECK, "sortie CLI vide")
    if not has_privilege(text):
        return CmdResult(command, text, Status.NOCHECK, "commande refusée ou inexistante")
    low = text.lower()
    if "the vm service is not started" in low or "does not support" in low or "is not supported" in low:
        return CmdResult(command, text, Status.NOSUPPORT, "fonction non supportée")
    if any("license" in l and ("error" in l or "suggestion" in l) for l in low.splitlines()):
        return CmdResult(command, text, Status.NOSUPPORT, "licence absente")
    if re.search("Command executed successfully", text, re.I) or "internal error" in low:
        return CmdResult(command, text, Status.PASS)
    for line in text.splitlines():
        for kw in BLACKLIST:
            if kw in line:
                return CmdResult(command, text, Status.NOCHECK, line.strip())
    return CmdResult(command, text, Status.PASS)


class BaseCli:
    def __init__(self):
        self.evidence = []
        self._cache = {}

    def _exec(self, command, timeout, mode="admin"):
        raise NotImplementedError

    def run(self, command, timeout=120, cache=True):
        """Exécute une commande en mode admin et enregistre la preuve pour le rapport."""
        return self._run(command, timeout, cache, "admin")

    def run_developer(self, command, timeout=120, try_admin=True, cache=True):
        """excuteCmdInDeveloperMode (try_admin=True) / excuteCmdInDeveloper (False)."""
        if try_admin:
            res = self._run(command, timeout, cache, "admin")
            if res.ok:
                return res
        return self._run(command, timeout, cache, "developer")

    def run_debug(self, command, timeout=180, cache=True):
        """excuteCmdInDebugModel : commandes de diagnostic (`eam … -devm`)."""
        return self._run(command, timeout, cache, "debug")

    def run_minisystem(self, command, timeout=120, cache=True):
        """excuteCmdInMinisystemModel : commandes système du contrôleur (`ps -C daemon`)."""
        return self._run(command, timeout, cache, "minisystem")

    def run_vstore(self, vstore_id, commands, timeout=120):
        """Commandes dans la vue d'un vStore (`change vstore view id=…` … `exit`).

        Renvoie (sortie de l'entrée dans la vue, [CmdResult par commande]).
        """
        enter, outs = self._exec_vstore(vstore_id, list(commands), timeout)
        self.evidence.append(Evidence("change vstore view id=%s" % vstore_id, enter))
        results = []
        for cmd, out in zip(commands, outs):
            res = classify(cmd, out)
            self.evidence.append(Evidence("[vstore %s] %s" % (vstore_id, cmd), out))
            results.append(res)
        return enter, results

    def _exec_vstore(self, vstore_id, commands, timeout):
        return "Command executed successfully.", [self._exec(c, timeout) for c in commands]

    def _run(self, command, timeout, cache, mode):
        key = (mode, command)
        if cache and key in self._cache:
            res = self._cache[key]
        else:
            res = classify(command, self._exec(command, timeout, mode))
            self._cache[key] = res
        label = command if mode == "admin" else "[%s] %s" % (mode, command)
        self.evidence.append(Evidence(label, res.text))
        return res

    def take_evidence(self):
        ev, self.evidence = self.evidence, []
        return ev

    def close(self):
        pass


class SshCli(BaseCli):
    """Shell interactif paramiko avec pseudo-terminal, comme la session CLI de SmartKit."""

    def __init__(self, host, user, password, port=22, connect_timeout=20):
        super().__init__()
        import paramiko  # dépendance optionnelle : seulement pour le mode réel

        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self.client.connect(host, port=port, username=user, password=password,
                            timeout=connect_timeout, look_for_keys=False, allow_agent=False)
        self.chan = self.client.invoke_shell(width=512, height=2000)
        self.mode = "admin"
        self.dev_switch_opened = False  # vue developer activée par nous : à refermer
        self._read_until_prompt(60)
        self._send("change cli more_enabled=no", 30)

    def _read_until_prompt(self, timeout, confirm=False):
        """Lit jusqu'au prompt. Une demande (y/n) reçoit « y » si confirm, sinon « n »."""
        buf, end = "", time.time() + timeout
        while time.time() < end:
            if self.chan.recv_ready():
                buf += self.chan.recv(65536).decode("utf-8", "replace")
                tail = buf[-400:].replace("\r", "")
                last = tail.rsplit("\n", 1)[-1]
                m = PROMPT_RE.match(last)
                if m:
                    if m.group(2).strip():
                        # Saisie recopiée après une erreur (la fin de la ligne déjà tapée y est
                        # rejouée) : Ctrl-C puis vidage jusqu'à un prompt vide et stable.
                        buf = buf[: len(buf) - len(m.group(2))]
                        self._resync()
                    return buf, m.group(1)
                if CONFIRM_RE.search(tail):
                    self.chan.send("y\n" if confirm else "n\n")
                    buf += "\n"
            else:
                time.sleep(0.05)
        return buf, None

    def _resync(self, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            self.chan.send("\x03")
            buf, quiet_until = "", time.time() + 0.5
            while time.time() < quiet_until:
                if self.chan.recv_ready():
                    buf += self.chan.recv(65536).decode("utf-8", "replace")
                    quiet_until = time.time() + 0.5
                else:
                    time.sleep(0.05)
            m = PROMPT_RE.match(buf.replace("\r", "").rsplit("\n", 1)[-1])
            if m and not m.group(2).strip():
                return

    def _send(self, command, timeout, confirm=False):
        self.chan.send(command + "\n")
        raw, prompt = self._read_until_prompt(timeout, confirm)
        if prompt:
            self.mode = ("minisystem" if "minisystem>" in prompt else
                         "debug" if prompt.endswith(DEBUG_PROMPT) else
                         "developer" if prompt == DEVELOPER_PROMPT else
                         "admin" if prompt.endswith(":/>") else "other")
        text = raw.replace("\r", "")
        lines = text.split("\n")
        # Retire l'écho de la commande et le prompt final.
        if lines and command and command in lines[0]:
            lines = lines[1:]
        if lines and PROMPT_RE.match(lines[-1]):
            lines = lines[:-1]
        out = "\n".join(lines)
        return out if prompt else out + "\nOperation timeout (dorado_inspect)"

    # --- changements de mode (cliUtil.enterDeveloperMode, enterCliModeFromSomeModel…) ---

    def _to_admin(self):
        for _ in range(3):
            if self.mode == "admin":
                return
            self._send("exit", 30, confirm=True)  # minisystem demande « Are you sure to exit? »

    def _to_developer(self):
        if self.mode == "developer":
            return True
        if self.mode != "admin":
            self._to_admin()
        if not self.dev_switch_opened:
            out = self._send("show user_mode enabled", 30)
            if re.search(r"Developer View\s*:\s*Disabled", out):
                self._send("change user_mode enabled user_mode=developer enabled=yes", 30, confirm=True)
                self.dev_switch_opened = True
        self._send("change user_mode current_mode user_mode=developer", 60, confirm=True)
        return self.mode == "developer"

    def _to_minisystem(self):
        if self.mode == "minisystem":
            return True
        if not self._to_developer():
            return False
        self._send("minisystem", 30)
        return self.mode == "minisystem"

    def _to_debug(self):
        if self.mode == "debug":
            return True
        if not self._to_developer():
            return False
        self._send("debug", 30)
        return self.mode == "debug"

    def _exec_vstore(self, vstore_id, commands, timeout):
        self._to_admin()
        enter = self._send("change vstore view id=%s" % vstore_id, 30)
        try:
            if "successfully" not in enter:
                return enter, ["" for _ in commands]
            return enter, [self._send(c, timeout) for c in commands]
        finally:
            if "successfully" in enter:
                self._send("exit", 30)
            self._to_admin()

    def _exec(self, command, timeout, mode="admin"):
        if mode == "developer" and not self._to_developer():
            return "Error: impossible de passer en mode developer (dorado_inspect)."
        if mode == "debug" and not self._to_debug():
            return "Error: impossible de passer en mode debug (dorado_inspect)."
        if mode == "minisystem" and not self._to_minisystem():
            return "Error: impossible de passer en mode minisystem (dorado_inspect)."
        if mode == "admin":
            self._to_admin()
        out = self._send(command, timeout)
        if mode != "admin":
            self._to_admin()  # SmartKit revient en mode CLI après chaque commande
        return out

    def close(self):
        try:
            self._to_admin()
            if self.dev_switch_opened:
                self._send("change user_mode enabled user_mode=developer enabled=no", 30, confirm=True)
            self.chan.send("exit\n")
            time.sleep(0.2)
            self.chan.send("y\n")
        finally:
            self.client.close()


class ReplayCli(BaseCli):
    """Rejoue des sorties capturées (dossier cli/NN_<commande>.txt, ou export d'une inspection).

    La correspondance se fait sur la commande sans ses filtres « |filterColumn… », que la sonde
    n'appliquait pas : les colonnes en plus n'affectent pas les parseurs. Une capture exacte
    (avec filtre) est préférée si elle existe. Le mode CLI est ignoré.
    """

    def __init__(self, cli_dir):
        super().__init__()
        self.outputs = {}
        for name in sorted(os.listdir(cli_dir)):
            with open(os.path.join(cli_dir, name), encoding="utf-8") as f:
                content = f.read()
            first, _, rest = content.partition("\n")
            cmd = re.sub(r"\s+", " ", first.lstrip("#")).strip()
            rest = re.split(r"(?m)^#exit\s*$", rest)[0]
            # Libellé complet (« [debug] … », « [vstore 0] … ») et, à défaut, la commande seule.
            self.outputs.setdefault(cmd, rest)
            if cmd.startswith("[") and "] " in cmd:
                self.outputs.setdefault(cmd.split("] ", 1)[1], rest)

    @staticmethod
    def _base(command):
        return re.sub(r"\s+", " ", command.split("|")[0]).strip()

    def _exec_vstore(self, vstore_id, commands, timeout):
        return "Command executed successfully.", [self._exec(c, timeout, "vstore %s" % vstore_id) for c in commands]

    def _exec(self, command, timeout, mode="admin"):
        exact = re.sub(r"\s+", " ", command).strip()
        if mode != "admin" and "[%s] %s" % (mode, exact) in self.outputs:
            return self.outputs["[%s] %s" % (mode, exact)]
        if exact in self.outputs:
            return self.outputs[exact]
        base = self._base(command)
        if base in self.outputs:
            return self.outputs[base]
        return ""  # inconnue -> NOCHECK « sortie CLI vide », comme une commande qui échoue


def export_fixture(items, out_dir):
    """Écrit les sorties d'une inspection (to_dict(with_evidence=True)["items"]) au format rejouable.

    Les preuves REST et celles des baies distantes sont ignorées : le rejeu ne porte que sur la CLI locale.
    """
    os.makedirs(out_dir, exist_ok=True)
    seen = set()
    for it in items:
        for ev in it.get("evidence", []):
            cmd = ev["command"]
            if cmd.startswith(("[REST]", "[baie ", "[contrôleur ")) or cmd in seen:
                continue
            seen.add(cmd)
            slug = re.sub(r"[^\w]+", "_", cmd)[:80].strip("_")
            with open(os.path.join(out_dir, "%03d_%s.txt" % (len(seen), slug)), "w", encoding="utf-8") as f:
                f.write("#%s\n%s" % (cmd, ev["output"]))
