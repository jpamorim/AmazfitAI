"""python -m collector {once|serve|key}

once   collect once, write the snapshot, print it (no secrets in it)
serve  refresh every --interval seconds and serve it over HTTP for the phone
key    print the shared key the phone sends: COLLECTOR_KEY from .env, else one kept in keychain `watch-amazfitai`

Settings come from `.env` in the repo root (see .env.example); command-line flags override them.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import subprocess
import sys

from . import collect as C
from . import env
from .net import keychain

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(ROOT, "out", "usage.json")
KEY_SERVICE, KEY_ACCOUNT = "watch-amazfitai", "serve-key"


def get_or_create_key() -> str:
    k = env.get("COLLECTOR_KEY")
    if k:
        return k
    k = keychain(KEY_SERVICE, KEY_ACCOUNT)
    if k:
        return k
    k = secrets.token_urlsafe(18)
    subprocess.run(["security", "add-generic-password", "-U", "-s", KEY_SERVICE, "-a", KEY_ACCOUNT, "-w", k],
                   check=True, capture_output=True)
    return k


def main(argv=None) -> int:
    env.load()
    ap = argparse.ArgumentParser(prog="collector")
    sub = ap.add_subparsers(dest="cmd", required=True)
    once = sub.add_parser("once")
    once.add_argument("--out", default=DEFAULT_OUT)
    sv = sub.add_parser("serve")
    sv.add_argument("--out", default=DEFAULT_OUT)
    sv.add_argument("--host", default=env.get("COLLECTOR_HOST", "127.0.0.1"))
    sv.add_argument("--port", type=int, default=int(env.get("COLLECTOR_PORT", "8787")))
    sv.add_argument("--interval", type=int, default=int(env.get("COLLECTOR_INTERVAL", "30")))
    sv.add_argument("--no-key", action="store_true", help="only allowed when bound to loopback")
    sub.add_parser("key")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if a.cmd == "once":
        snap = C.collect(C.load(a.out))
        C.save(snap, a.out)
        json.dump(snap, sys.stdout, indent=1)
        print()
        return 0
    if a.cmd == "key":
        print(get_or_create_key())
        return 0
    if a.cmd == "serve":
        from .server import Service, serve

        loopback = a.host in ("127.0.0.1", "localhost", "::1")
        if a.no_key and not loopback:
            ap.error("--no-key is only allowed with --host 127.0.0.1")
        key = None if a.no_key else get_or_create_key()
        serve(Service(a.out, a.interval), a.host, a.port, key)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
