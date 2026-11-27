"""Collector service: refresh every N seconds and serve the snapshot to the phone.

GET  /usage.json   current snapshot (needs the shared key unless bound to loopback)
POST /refresh      collect now (rate limited), then return the new snapshot
GET  /healthz      "ok"

The key is sent as header `X-Watch-Key` or query `?k=`. It only guards usage percentages;
provider tokens never leave this process.
"""
from __future__ import annotations

import hmac
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import collect as C

log = logging.getLogger("collector")

MIN_REFRESH_GAP_S = 30


class Service:
    def __init__(self, out_path: str, interval: int = 30, providers=None):
        self.out_path = out_path
        self.interval = interval
        self.providers = providers
        self.snapshot = C.load(out_path)
        self._lock = threading.Lock()
        self._last_run = 0.0
        self._wake = threading.Event()

    def refresh(self, force: bool = False) -> dict:
        with self._lock:
            if not force and self.snapshot and time.time() - self._last_run < MIN_REFRESH_GAP_S:
                return self.snapshot
            self._last_run = time.time()
            snap = C.collect(self.snapshot, self.providers)
            C.save(snap, self.out_path)
            self.snapshot = snap
            summary = " ".join(
                f"{s['id']}={'ok' if s['ok'] else 'ERR(' + (s['error'] or '') + ')'}" for s in snap["services"])
            log.info("collected: %s", summary)
            return snap

    def loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.refresh(force=True)
            except Exception:  # never let the loop die
                log.exception("collect failed")
            stop.wait(self.interval)


def make_handler(service: Service, key: str | None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "amazfitai/0.1"

        def log_message(self, fmt, *args):  # keep keys (query strings) out of logs
            log.debug("%s %s", self.command, urlparse(self.path).path)

        def _authorized(self, query) -> bool:
            if not key:
                return True
            given = self.headers.get("X-Watch-Key") or (query.get("k") or [""])[0]
            return hmac.compare_digest(given.encode(), key.encode())

        def _send(self, code: int, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, separators=(",", ":")).encode())

        def _route(self, method: str):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/healthz":
                return self._send(200, b"ok", "text/plain")
            if u.path not in ("/usage.json", "/refresh"):
                return self._json({"error": "not found"}, 404)
            if not self._authorized(q):
                return self._json({"error": "unauthorized"}, 401)
            if u.path == "/refresh" and method == "POST":
                return self._json(service.refresh())
            if u.path == "/usage.json" and method == "GET":
                snap = service.snapshot or service.refresh(force=True)
                return self._json(snap)
            return self._json({"error": "method not allowed"}, 405)

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

    return Handler


def serve(service: Service, host: str, port: int, key: str | None) -> None:
    stop = threading.Event()
    t = threading.Thread(target=service.loop, args=(stop,), daemon=True)
    t.start()
    httpd = ThreadingHTTPServer((host, port), make_handler(service, key))
    log.info("serving on http://%s:%d (key %s)", host, port, "required" if key else "off")
    try:
        httpd.serve_forever()
    finally:
        stop.set()
        httpd.server_close()
