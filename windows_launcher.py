"""Servidor PUDOSKY para el navegador local, sin dependencias de Python."""
import argparse
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import platform
import socket
import ssl
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import webbrowser

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 3000
VERSION = "9.3.5"
HEALTH = {
    "app": "pudosky-v93-local",
    "version": VERSION,
    "directoryId": sha256(os.fsencode(os.path.normcase(ROOT))).hexdigest(),
}
REST_URL = "https://demo-api.binance.com/api/v3/time"
FILES = {
    "/index.html", "/diagnostico.html", "/styles.css",
    "/src/analysis.mjs", "/src/app.mjs", "/src/chart.mjs", "/src/feed.mjs",
    "/src/history-worker.mjs", "/src/history-audit.mjs", "/src/execution.mjs",
    "/src/simulation.mjs", "/src/diagnostic.mjs", "/src/strategy-lab.mjs", "/src/structure-study.mjs", "/src/live-decisions.mjs", "/src/historical-windows.mjs",
}


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, response, status, message, headers, new_url):
        return None


def rest_probe(opener=None):
    opener = opener or build_opener(RejectRedirects())
    start = time.monotonic()
    status = None
    try:
        with opener.open(Request(REST_URL, headers={"Accept": "application/json"}), timeout=6) as response:
            status = response.status
            payload = json.loads(response.read(8192))
            stamp = payload.get("serverTime") if isinstance(payload, dict) else None
            reason = "ok" if status == 200 and type(stamp) is int and stamp > 0 else "invalid_payload"
    except HTTPError as error:
        status = error.code
        reason = "http"
        error.close()
    except (URLError, OSError, HTTPException) as error:
        cause = getattr(error, "reason", error)
        if isinstance(cause, ssl.SSLError):
            reason = "tls"
        elif isinstance(cause, socket.gaierror):
            reason = "dns"
        elif isinstance(cause, TimeoutError):
            reason = "timeout"
        else:
            reason = "connection"
    except (ValueError, UnicodeError):
        reason = "invalid_payload"
    return {"status": status, "reason": reason, "elapsedMs": round((time.monotonic() - start) * 1000)}


def system_info():
    return {"system": platform.system(), "release": platform.release(), "build": platform.version(),
            "python": platform.python_version()}


class LocalHandler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".mjs": "text/javascript"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def reply_json(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def authorized_path(self):
        # Only the explicit loopback origin can use the launcher and its diagnostic endpoint.
        if self.headers.get("Host") != f"{HOST}:{self.server.server_port}":
            self.send_error(403)
            return None
        path = urlsplit(self.path).path
        if path == "/":
            path = "/index.html"
        if path in FILES or path in {"/local/health", "/local/rest-probe"}:
            return path
        self.send_error(404)
        return None

    def do_GET(self):
        path = self.authorized_path()
        if path == "/local/health":
            self.reply_json({**HEALTH, "system": system_info()})
        elif path == "/local/rest-probe":
            if self.headers.get("Sec-Fetch-Site", "same-origin") not in {"same-origin", "none"}:
                self.send_error(403)
                return
            self.reply_json(rest_probe())
        elif path:
            self.path = path
            super().do_GET()

    def do_HEAD(self):
        path = self.authorized_path()
        if path and path in FILES:
            self.path = path
            super().do_HEAD()
        elif path:
            self.send_error(405)

    def log_message(self, fmt, *args):
        pass


class LocalServer(ThreadingHTTPServer):
    allow_reuse_port = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            # Winsock must reject a second listener even if the old launcher allowed address reuse.
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def browser_open(url):
    print(f"Abre esta direccion en Microsoft Edge, Chrome o Firefox actualizado: {url}", flush=True)
    try:
        webbrowser.open(url)
    except (OSError, webbrowser.Error):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=f"Iniciador local PUDOSKY V{VERSION}")
    parser.add_argument("--diagnostico", action="store_true", help="abre y ejecuta el diagnostico de lectura")
    parser.add_argument("--no-browser", action="store_true", help="sirve sin abrir el navegador")
    args = parser.parse_args(argv)
    base = f"http://{HOST}:{PORT}"
    url = base + ("/diagnostico.html?auto=1" if args.diagnostico else "/index.html")
    try:
        server = LocalServer((HOST, PORT), LocalHandler)
    except OSError:
        connection = HTTPConnection(HOST, PORT, timeout=2)
        active = {}
        try:
            connection.request("GET", "/local/health")
            with connection.getresponse() as response:
                if response.status == 200:
                    active = json.loads(response.read(1024))
        except (OSError, HTTPException, ValueError):
            pass
        finally:
            connection.close()
        if isinstance(active, dict) and all(active.get(key) == value for key, value in HEALTH.items()):
            print(f"Se reutilizara PUDOSKY V{VERSION} de esta carpeta.", flush=True)
            if not args.no_browser:
                browser_open(url)
            return 0
        if isinstance(active, dict) and active.get("app") == HEALTH["app"]:
            print(f"PUDOSKY V{VERSION} necesita el puerto {PORT}. Otra version o carpeta de PUDOSKY lo esta usando.")
            print("Pulsa Ctrl+C en la ventana del iniciador anterior y vuelve a abrir este archivo.")
            return 1
        print(f"No se pudo abrir el puerto local {PORT}. Cierra la aplicacion que lo usa y reintenta.")
        return 1
    with server:
        print(f"PUDOSKY V{VERSION} DEMO. Deja esta ventana abierta. Ctrl+C detiene el servidor.", flush=True)
        if not args.no_browser:
            browser_open(url)
        else:
            print(url, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    # Windows browsers still use the OS's proxy configuration. This process does not alter it.
    sys.exit(main())
