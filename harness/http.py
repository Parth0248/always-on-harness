from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
from pathlib import Path
import re

from .model import Conflict, Invalid, integer, string


STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
MAX_BODY = 65536
CSP = "default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"


class Server(ThreadingHTTPServer):
    def __init__(self, address, store, service, token):
        self.store = store
        self.service = service
        self.token = token.encode()
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, format, *args):
        pass

    def _send(self, status, data, media="application/json; charset=utf-8", disposition=None):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if disposition:
            self.send_header("Content-Disposition", disposition)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, value):
        self._send(status, json.dumps(value, ensure_ascii=True).encode())

    def _path(self):
        return self.path.partition("?")[0]

    def _authorized(self):
        header = self.headers.get("Authorization", "")
        scheme, _, candidate = header.partition(" ")
        if scheme.lower() == "bearer" and hmac.compare_digest(candidate.encode("utf-8"), self.server.token):
            return True
        self._json(401, {"error": "A valid Relay access token is required."})
        return False

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise Invalid("Send an application/json body.")
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeError, RecursionError) as error:
            raise Invalid("Send a valid JSON object up to 64 KiB.") from error
        if not isinstance(data, dict):
            raise Invalid("Send a JSON object.")
        return data

    def do_GET(self):
        path = self._path()
        if path in ASSETS:
            filename, media = ASSETS[path]
            self._send(200, (STATIC / filename).read_bytes(), media)
            return
        if path == "/healthz":
            healthy = all(thread.is_alive() for thread in self.server.service.threads)
            self._json(200 if healthy else 503, {"status": "ok" if healthy else "unavailable"})
            return
        if not self._authorized():
            return
        store = self.server.store
        if path == "/api/state":
            self._json(200, store.snapshot() | {"runner": self.server.service.runner.name})
            return
        match = re.fullmatch(r"/api/artifacts/([0-9]{1,18})", path)
        if match:
            artifact = store.artifact(int(match[1]))
            if artifact:
                self._send(200, artifact["content"].encode(), "text/plain; charset=utf-8",
                           f'attachment; filename="{artifact["filename"]}"')
                return
        self._json(404, {"error": "This resource is unavailable."})

    def do_POST(self):
        if not self._authorized():
            return
        try:
            status, result = self._mutate(self._path(), self._body())
        except Invalid as error:
            status, result = 400, {"error": str(error)}
        except Conflict as error:
            status, result = 409, {"error": str(error)}
        self._json(status, result)

    def _mutate(self, path, data):
        store = self.server.store
        if path == "/api/inbox":
            event = store.enqueue(string(data.get("prompt"), "Prompt", 8000))
            return 201, {"id": event}
        if path == "/api/timers":
            label = string(data.get("label"), "Timer name", 64)
            prompt = string(data.get("prompt"), "Prompt", 8000)
            delay = integer(data.get("delay"), "Delay", 1, 31536000)
            interval = data.get("interval")
            if interval is not None:
                interval = integer(interval, "Repeat interval", 10, 31536000)
            return 201, {"id": store.add_timer(label, prompt, delay, interval)}
        if path == "/api/memory":
            store.save_memory(string(data.get("key"), "Key", 48), string(data.get("value"), "Note", 800))
            return 200, {"status": "saved"}
        match = re.fullmatch(r"/api/(timers|approvals)/([0-9]{1,18})/(cancel|decision)", path)
        if match:
            area, identifier, operation = match.groups()
            if (area, operation) == ("timers", "cancel") and store.cancel_timer(int(identifier)):
                return 200, {"status": "cancelled"}
            if (area, operation) == ("approvals", "decision"):
                decision = data.get("decision")
                if decision not in ("approved", "denied"):
                    raise Invalid("Choose approved or denied.")
                record = store.decide(int(identifier), decision)
                if record:
                    return 200, {"status": record["status"]}
        if path == "/api/memory/delete":
            key = string(data.get("key"), "Key", 48)
            if store.delete_memory(key):
                return 200, {"status": "deleted"}
        return 404, {"error": "This resource is unavailable."}
