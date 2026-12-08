"""Amorçage (jour 0) d'un switch Huawei CloudEngine S6730-H par la console
série : mot de passe, compte du portail, IP de management sur MEth0/0/0,
SSH et NETCONF. Ensuite tout passe par le réseau (app/switch_api.py).

Reprend la méthode validée sur SW2 le 2026-11-03 : port série ouvert en
continu (pyserial, 9600 8N1), lecture jusqu'au silence, réponse automatique
« Y » aux confirmations [Y/N]. Un mot de passe demandé au premier login
(« Enter Password: » / « Confirm Password: ») est créé ; un « Password: »
seul est un login (mot de passe déjà posé).
"""

import glob
import re
import time

import serial

BAUDRATE = 9600
PROMPT_RE = re.compile(r"(<[^<>\s]+>|\[[^\[\]\s]+\])\s*$")
SYSTEM_PROMPT_RE = re.compile(r"\[[^\[\]\s]+\]\s*$")


class ConsoleError(Exception):
    pass


def serial_devices():
    """Adaptateurs USB-série présents sur le poste."""
    return sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))


class SwitchConsole:
    def __init__(self, device, password, user=None, log=None):
        self.device = device
        self.password = password
        self.user = user
        self.log = log or (lambda msg: None)
        self.ser = None

    def __enter__(self):
        try:
            self.ser = serial.Serial(self.device, BAUDRATE, timeout=0.2)
        except (serial.SerialException, OSError) as e:
            raise ConsoleError(f"Console {self.device} : {e}") from e
        return self

    def __exit__(self, *exc):
        if self.ser is not None:
            self.ser.close()

    # -- bas niveau -------------------------------------------------------
    def _write(self, text):
        self.ser.write(text.encode())

    def _drain(self, settle=1.2, maxwait=15):
        """Lit jusqu'à `settle` s de silence (ou `maxwait`), en répondant aux
        invites connues. Retourne le texte reçu."""
        buf, start, last, answered = "", time.time(), time.time(), -1
        while time.time() - start < maxwait:
            chunk = self.ser.read(4096).decode(errors="replace")
            if chunk:
                buf += chunk
                last = time.time()
                tail = buf[-80:]
                confirm = buf.rfind("[Y/N]")
                if confirm > answered:  # une seule réponse par confirmation
                    self._write("Y\r")
                    answered = confirm
                elif "Please Press ENTER" in tail or "Press any key" in tail:
                    self._write("\r")
                elif re.search(r"(Enter|Confirm) Password:\s*$", tail, re.I):
                    self._write(self.password + "\r")
                    self.log("console : création du mot de passe (premier login)")
                elif re.search(r"Password:\s*$", tail):
                    self._write(self.password + "\r")
                elif re.search(r"Username:\s*$", tail):
                    self._write((self.user or "admin") + "\r")
            elif PROMPT_RE.search(buf) and time.time() - last > 0.4:
                break  # invite revenue et silence : la commande est terminée
            if time.time() - last > settle:
                break
        return buf

    # -- session ----------------------------------------------------------
    def login(self):
        """Réveille la console et amène le switch en vue utilisateur <...>."""
        out = ""
        for _ in range(4):
            self._write("\r")
            out += self._drain(settle=2.0, maxwait=25)
            if "Error: Password" in out or "Authentication fail" in out:
                raise ConsoleError("Mot de passe console refusé : le switch a déjà un autre mot de passe "
                                   "(remise à zéro usine ou mot de passe du projet à corriger)")
            if SYSTEM_PROMPT_RE.search(out):
                self._write("return\r")
                out += self._drain()
            if PROMPT_RE.search(out):
                self.send("screen-length 0 temporary", check=False)
                return out
        raise ConsoleError("Pas d'invite de commande sur la console : câble branché sur le port CONSOLE du switch ?")

    def send(self, cmd, settle=1.2, maxwait=20, check=True, ok_errors=()):
        self._write(cmd + "\r")
        time.sleep(0.2)
        out = self._drain(settle, maxwait)
        if check and "Error:" in out:
            err = next((ln.strip() for ln in out.splitlines() if "Error:" in ln), out.strip())
            if not any(p in err for p in ok_errors):
                raise ConsoleError(f"« {cmd} » -> {err}")
            self.log(f"console : {cmd} -> {err} (sans conséquence)")
        return out

    def esn(self):
        """Numéro de série du châssis (« Equipment SN(ESN) », YunShan V600 ;
        `display esn` n'existe pas sur ce NOS)."""
        out = self.send("display device elabel brief", check=False, maxwait=25)
        m = re.search(r"Equipment SN\(ESN\)\s*:\s*([0-9A-Za-z]{6,})", out)
        return m.group(1) if m else None

    def local_user_exists(self, user):
        out = self.send(f"display local-user username {user}", check=False)
        return "does not exist" not in out and "Error" not in out and user in out

    def bootstrap(self, sysname, user, password, mgmt_ip, mask):
        """Configuration jour 0 (cf PROGRESS.md / mémoire SW2). Idempotente : le
        mot de passe du compte n'est posé que s'il n'existe pas encore."""
        exists = self.local_user_exists(user)
        lines = [
            ("system-view", ()),
            (f"sysname {sysname}", ()),
            ("aaa", ()),
        ]
        if not exists:
            lines.append((f"local-user {user} password irreversible-cipher {password}", ()))
        lines += [
            (f"local-user {user} privilege level 3", ()),
            (f"local-user {user} service-type ssh http", ()),
            (f"local-user {user} password-force-change disable", ()),
            ("quit", ()),
            ("interface MEth0/0/0", ()),
            (f"ip address {mgmt_ip} {mask}", ()),
            ("quit", ()),
            ("stelnet server enable", ("already",)),
            ("snetconf server enable", ("already",)),
            ("ssh server-source -i MEth0/0/0", ("already", "exist")),
            (f"ssh user {user}", ("already", "exist")),
            (f"ssh user {user} authentication-type password", ()),
            (f"ssh user {user} service-type all", ()),
            ("user-interface vty 0 4", ()),
            ("authentication-mode aaa", ()),
            ("protocol inbound ssh", ()),
            ("idle-timeout 1440 0", ()),
            ("quit", ()),
            # Mode de validation en deux temps : commit ; en un temps, la commande
            # est refusée (« Incomplete ») et la configuration est déjà appliquée.
            ("commit", ("Incomplete", "Unrecognized")),
            ("return", ()),
        ]
        for cmd, ok in lines:
            shown = cmd.replace(password, "********")
            self.log(f"console : {shown}")
            self.send(cmd, ok_errors=ok)
        self.send("save", settle=3.0, maxwait=60)
        self.log("console : configuration enregistrée (save)")
        return not exists
