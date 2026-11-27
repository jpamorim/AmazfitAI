"""Load settings from a `.env` file (stdlib only). Real environment variables win over the file."""
from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip().removeprefix("export ").strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].rstrip()
        out[k] = v
    return out


def load(path: str | None = None) -> None:
    try:
        with open(path or os.path.join(ROOT, ".env")) as fh:
            values = parse(fh.read())
    except OSError:
        return
    for k, v in values.items():
        os.environ.setdefault(k, v)


def get(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name, "").strip()
    return v or default
