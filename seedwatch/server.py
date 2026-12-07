"""Servidor HTTP (stdlib) com a UI e a API JSON."""
import json
import os
import re
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .store import Store

STATIC = os.path.join(os.path.dirname(__file__), "static")
HASH_RE = re.compile(r"^[0-9a-fA-F]{40}$|^[0-9a-fA-F]{64}$")
TYPES = {".html": "text/html; charset=utf-8", ".svg": "image/svg+xml",
         ".js": "text/javascript", ".css": "text/css"}

store = Store()


class Handler(BaseHTTPRequestHandler):
    server_version = "seedwatch"

    def log_message(self, fmt, *args):  # só loga erro
        pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, msg):
        self._send(code, {"error": msg})

    def do_GET(self):
        u = urlparse(self.path)
        try:
            if u.path == "/api/torrents":
                return self._send(200, store.snapshot())
            if u.path == "/api/files":
                h = (parse_qs(u.query).get("hash") or [""])[0]
                if not HASH_RE.match(h):
                    return self._err(400, "hash inválido")
                data = store.files(h)
                return self._send(200, data) if data else self._err(404, "torrent não existe mais")
            if u.path == "/api/health":
                return self._send(200, {"ok": True, "qbit": store.qbit.version()})
            name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            path = os.path.realpath(os.path.join(STATIC, name))
            if not path.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(path):
                return self._err(404, "não encontrado")
            with open(path, "rb") as fh:
                return self._send(200, fh.read(), TYPES.get(os.path.splitext(path)[1], "application/octet-stream"))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._err(502, str(e))

    def do_POST(self):
        if urlparse(self.path).path != "/api/action":
            return self._err(404, "não encontrado")
        # exigir JSON barra formulário cross-site (que não consegue mandar esse content-type sem preflight)
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._err(415, "use application/json")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            hashes = body.get("hashes") or []
            if not hashes or not all(isinstance(h, str) and HASH_RE.match(h) for h in hashes):
                return self._err(400, "hashes inválidos")
            store.action(body.get("action"), hashes, body.get("deleteFiles"))
            return self._send(200, {"ok": True})
        except ValueError as e:
            return self._err(400, str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._err(502, str(e))


def main():
    port = int(os.environ.get("PORT", "8995"))
    threading.Thread(target=store.loop, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"seedwatch ouvindo em :{port} (qBittorrent: {store.qbit.base})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
