"""Run every provider, isolate failures, and keep last-good values so the watch can show "⚠ 12m old"."""
from __future__ import annotations

import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .model import AuthError, ProviderError, RateLimited

SCHEMA_VERSION = 1
RATE_LIMIT_BACKOFF_S = 300  # pause after a 429; doubles on each consecutive 429
RATE_LIMIT_BACKOFF_MAX_S = 1800

# Minimum seconds between real fetches per provider. Claude paces itself inside its provider
# (cache file first, Claude Code CLI at most every 5 min), so nothing needs pacing here today.
MIN_INTERVAL_S: dict[str, int] = {}


def _default_providers():
    from .providers import antigravity, claude, codex, grok

    return [
        ("claude", "Claude", claude.fetch, MIN_INTERVAL_S.get("claude", 0)),
        ("codex", "Codex", codex.fetch, MIN_INTERVAL_S.get("codex", 0)),
        ("gemini", "Gemini", antigravity.fetch, MIN_INTERVAL_S.get("gemini", 0)),
        ("grok", "Grok", grok.fetch, MIN_INTERVAL_S.get("grok", 0)),
    ]


def _normalize(providers):
    """Accept (id, name, fn) or (id, name, fn, min_interval_s)."""
    return [(p[0], p[1], p[2], p[3] if len(p) > 3 else 0) for p in providers]


def _error_text(e: Exception) -> str:
    if isinstance(e, (ProviderError, AuthError)):
        return str(e)[:60]
    return type(e).__name__  # unexpected errors: type only, never the message (could echo data)


def _run_one(pid: str, name: str, fn: Callable[[], dict], prev: dict | None, now: int,
             min_interval: int = 0) -> dict:
    prev = prev or {}
    if prev and (prev.get("next_at") or 0) > now:
        return dict(prev)  # paced or backing off: keep the last result as-is
    try:
        r = fn()
        return {
            "id": pid, "name": name, "plan": r.get("plan"), "ok": True, "error": None,
            "auth": False, "fetched_at": int(r.get("as_of") or now),
            "session": r.get("session"), "week": r.get("week"),
            "next_at": now + min_interval,
        }
    except RateLimited as e:
        # Not a real failure: keep showing the last good numbers (the watch still greys them
        # once they're old enough) and pause this provider.
        backoff = RATE_LIMIT_BACKOFF_S
        if prev.get("error") == "rate limited" and prev.get("backoff"):
            backoff = min(RATE_LIMIT_BACKOFF_MAX_S, prev["backoff"] * 2)
        wait = max(backoff, min_interval, e.retry_after or 0)
        has_data = bool(prev.get("session") or prev.get("week"))
        return {
            "id": pid, "name": name, "plan": prev.get("plan"), "ok": has_data and prev.get("ok", False),
            "error": "rate limited", "auth": False, "fetched_at": prev.get("fetched_at"),
            "session": prev.get("session"), "week": prev.get("week"), "next_at": now + wait,
            "backoff": backoff,
        }
    except Exception as e:  # noqa: BLE001 - isolation is the point
        return {
            "id": pid, "name": name, "plan": prev.get("plan"), "ok": False, "error": _error_text(e),
            "auth": isinstance(e, AuthError), "fetched_at": prev.get("fetched_at"),
            "session": prev.get("session"), "week": prev.get("week"),
        }


def collect(previous: dict | None = None, providers=None, now: int | None = None,
            timeout: float = 90) -> dict:
    providers = _normalize(providers or _default_providers())
    now = int(now if now is not None else time.time())
    prev_by_id = {s["id"]: s for s in (previous or {}).get("services", [])}
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        futures = [pool.submit(_run_one, pid, name, fn, prev_by_id.get(pid), now, mi)
                   for pid, name, fn, mi in providers]
        services = []
        for (pid, name, _, _mi), f in zip(providers, futures):
            try:
                services.append(f.result(timeout=timeout))
            except Exception:  # timed out
                p = prev_by_id.get(pid) or {}
                services.append({"id": pid, "name": name, "plan": p.get("plan"), "ok": False,
                                 "error": "timeout", "auth": False, "fetched_at": p.get("fetched_at"),
                                 "session": p.get("session"), "week": p.get("week")})
    return {"v": SCHEMA_VERSION, "generated_at": now, "services": services}


def load(path: str) -> dict | None:
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def save(snapshot: dict, path: str) -> None:
    """Atomic write so the server never serves a half-written file."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".usage-", suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(snapshot, fh, separators=(",", ":"))
    os.replace(tmp, path)
