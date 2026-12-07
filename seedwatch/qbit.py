"""Cliente mínimo da API WebUI do qBittorrent (stdlib only)."""
import http.cookiejar
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request


def lan_ip():
    """IP da LAN deste host (o qBit libera auth só pra 192.168.31.0/24, não pra
    127.0.0.1 atravessando o NAT do Docker)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class QbitError(RuntimeError):
    pass


class Qbit:
    def __init__(self):
        url = os.environ.get("QBIT_URL", "").strip()
        if not url:
            url = f"http://{lan_ip()}:{os.environ.get('QBIT_PORT', '8181')}"
        self.base = url.rstrip("/")
        self.user = os.environ.get("QBIT_USER")
        self.password = os.environ.get("QBIT_PASS")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def _raw(self, method, path, params=None, timeout=20):
        url = f"{self.base}/api/v2/{path}"
        body = None
        if params and method == "GET":
            url += "?" + urllib.parse.urlencode(params)
        elif params:
            body = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Referer", self.base)
        with self.opener.open(req, timeout=timeout) as r:
            return r.read()

    def _login(self):
        if not self.user:
            raise QbitError(
                f"qBittorrent em {self.base} pediu login. Defina QBIT_USER/QBIT_PASS "
                "ou libere a sub-rede no WebUI."
            )
        out = self._raw("POST", "auth/login", {"username": self.user, "password": self.password or ""})
        if out.strip() != b"Ok.":
            raise QbitError("login no qBittorrent recusado")

    def call(self, method, path, params=None, timeout=20):
        try:
            return self._raw(method, path, params, timeout)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                self._login()
                return self._raw(method, path, params, timeout)
            raise
        except urllib.error.URLError as e:
            raise QbitError(f"qBittorrent inacessível em {self.base}: {e.reason}") from e

    def json(self, path, params=None):
        return json.loads(self.call("GET", path, params))

    # --- leitura
    def torrents(self):
        return self.json("torrents/info")

    def transfer(self):
        return self.json("transfer/info")

    def trackers(self, h):
        return self.json("torrents/trackers", {"hash": h})

    def files(self, h):
        return self.json("torrents/files", {"hash": h})

    def version(self):
        return self.call("GET", "app/version").decode()

    # --- ações
    def _hashes(self, hashes):
        return {"hashes": "|".join(h.lower() for h in hashes)}

    def _post_compat(self, new, old, hashes):
        # v5 renomeou pause/resume pra stop/start; v4 só tem os antigos
        try:
            self.call("POST", f"torrents/{new}", self._hashes(hashes))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            self.call("POST", f"torrents/{old}", self._hashes(hashes))

    def stop(self, hashes):
        self._post_compat("stop", "pause", hashes)

    def start(self, hashes):
        self._post_compat("start", "resume", hashes)

    def recheck(self, hashes):
        self.call("POST", "torrents/recheck", self._hashes(hashes))

    def reannounce(self, hashes):
        self.call("POST", "torrents/reannounce", self._hashes(hashes))

    def delete(self, hashes, delete_files):
        p = self._hashes(hashes)
        p["deleteFiles"] = "true" if delete_files else "false"
        self.call("POST", "torrents/delete", p)
