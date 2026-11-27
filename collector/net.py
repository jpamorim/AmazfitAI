"""Tiny HTTP + keychain helpers (stdlib only). Errors never include request headers or bodies we sent."""
from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request

from .model import AuthError, ProviderError, RateLimited

DEFAULT_UA = "amazfitai-collector/0.1"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # a redirect here means "go log in"
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def request_json(url: str, headers: dict, method: str = "GET", body=None, timeout: float = 20):
    data = None if body is None else json.dumps(body).encode()
    hdrs = {"Accept": "application/json", "User-Agent": DEFAULT_UA, **headers}
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with _opener.open(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308, 401, 403):
            raise AuthError(f"auth failed (HTTP {e.code})") from None
        if e.code == 429:
            ra = (e.headers or {}).get("Retry-After", "")
            raise RateLimited(int(ra) if str(ra).strip().isdigit() else None) from None
        raise ProviderError(f"HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise ProviderError(f"network: {e.reason}") from None
    except TimeoutError:
        raise ProviderError("timeout") from None


def keychain(service: str, account: str | None = None) -> str | None:
    """Read a generic password from the login keychain. Returns None if the item doesn't exist."""
    cmd = ["security", "find-generic-password", "-s", service]
    if account:
        cmd += ["-a", account]
    cmd.append("-w")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return r.stdout.strip()
