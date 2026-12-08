"""Client REST DeviceManager (port 8088), aligné sur Protocol.jar RestConnection de SmartKit."""
import http.cookiejar
import json
import ssl
import urllib.error
import urllib.request

REST_PORT = 8088
FINISH_PATH = "/api/v2/task/quality_inspect/finish"


class RestError(Exception):
    pass


class Rest:
    def __init__(self, host, verify_tls=False, port=REST_PORT, timeout=30):
        self.base = "https://%s:%d" % (host, port)
        self.timeout = timeout
        ctx = ssl.create_default_context()
        if not verify_tls:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ctx),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.token = None
        self.device_id = None

    def call(self, method, path, body=None):
        url = path if path.startswith("http") else self.base + path
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if body is not None or "/api/v2" in url:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("iBaseToken", self.token)
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise RestError("%s %s : %s" % (method, url, e))
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            payload = {"raw": raw[:2000].decode("utf-8", "replace")}
        return status, payload

    def login(self, user, password):
        scope = "1" if user.startswith("domain/") else "0"
        name = user[len("domain/"):] if scope == "1" else user
        status, body = self.call("POST", "/deviceManager/rest/xxxx/sessions",
                                 {"username": name, "password": password, "scope": scope})
        data = body.get("data") or {}
        code = (body.get("error") or {}).get("code")
        if not data.get("iBaseToken"):
            raise RestError("login REST refusé (HTTP %s, code %s)" % (status, code))
        self.token = data["iBaseToken"]
        self.device_id = data.get("deviceid")

    def get(self, resource):
        """GET /deviceManager/rest/<deviceid>/<resource> -> data, ou RestError."""
        status, body = self.call("GET", "/deviceManager/rest/%s/%s" % (self.device_id, resource))
        code = (body.get("error") or {}).get("code", 0)
        if status != 200 or code != 0:
            raise RestError("GET %s : HTTP %s, code %s" % (resource, status, code))
        return body.get("data")

    def finish_quality_inspect(self, retries=3):
        """Appel de fin d'inspection de mise en service (postinspect.py) : 3 tentatives max."""
        last = None
        for _ in range(retries):
            status, body = self.call("POST", FINISH_PATH)
            last = (status, body)
            if (body.get("result") or {}).get("code", 1) == 0:
                return True, status, body
        return False, last[0], last[1]

    def logout(self):
        if self.device_id:
            try:
                self.call("DELETE", "/deviceManager/rest/%s/sessions" % self.device_id)
            except RestError:
                pass
