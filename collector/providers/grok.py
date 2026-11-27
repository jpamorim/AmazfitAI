import base64, json, os, time, urllib.request, urllib.error
from datetime import datetime, timezone

SAND_URL = "https://cursor.com/api/dashboard/get-sand-usage-status"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"


def _iso_from_ms(ms):
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def grok_usage(cookies, timeout=20):
    """Grok Bot (Cursor/xAI "sand") weekly usage - the number Vorssaint shows as "Grok".

    cookies: dict containing at least {"WorkosCursorSessionToken": "<userId>%3A%3A<jwt>"}
             (the httpOnly cookie from grok.com/dashboard or cursor.com; same value works on cursor.com).
    Returns {"session": None, "week": {"used": 0..1, "resets_at": iso|None, ...}}.
    Raises PermissionError when the token is missing/expired.
    """
    tok = cookies.get("WorkosCursorSessionToken")
    if not tok:
        raise PermissionError("WorkosCursorSessionToken cookie missing")
    req = urllib.request.Request(
        SAND_URL,
        data=b"{}",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Origin": "https://cursor.com",  # required: without it -> 403 "Invalid origin"
            "User-Agent": UA,
            "Cookie": f"WorkosCursorSessionToken={tok}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        # invalid/expired token -> 307 redirect to login; missing Origin -> 403
        if e.code in (301, 302, 303, 307, 308, 401, 403):
            raise PermissionError(f"grok usage auth failed: HTTP {e.code}") from e
        raise
    pct = data.get("usagePercent")
    week = {
        "used": None if pct is None else max(0.0, min(1.0, float(pct) / 100.0)),
        "resets_at": data.get("nextResetTimestampUtc"),
        "period_start": data.get("currentPeriodStart"),
        "has_available_usage": data.get("hasAvailableUsage"),
        "plan": data.get("grokPlanLabel"),
    }
    return {"session": None, "week": week}


def grok_usage_from_cache(path=None, max_age_s=None):
    """No-auth fallback: read the weekly-usage cache the Grok Bot desktop app writes.
    Freshness depends on Grok Bot running (it refreshes it roughly hourly-ish; readAtMs tells you when)."""
    base = os.path.expanduser("~/Library/Application Support/Grok Bot/sand-client-persistence")
    if path is None:
        for f in os.listdir(base):
            if not f.endswith(".blob"):
                continue
            s = f[:-5].upper()
            s += "=" * (-len(s) % 8)
            try:
                name = base64.b32decode(s).decode()
            except Exception:
                continue
            if name.endswith(".weekly-usage.cache"):
                path = os.path.join(base, f)
                break
        else:
            return None
    with open(path) as fh:
        v = json.load(fh).get("value") or {}
    if v.get("kind") != "present":
        return None
    reading = v.get("reading") or {}
    u = reading.get("usage") or {}
    read_at = reading.get("readAtMs")
    if max_age_s and read_at and time.time() - read_at / 1000 > max_age_s:
        return None
    pct = u.get("percentUsed")
    return {
        "session": None,
        "week": {
            "used": None if pct is None else max(0.0, min(1.0, float(pct) / 100.0)),
            "resets_at": _iso_from_ms(u["nextResetMs"]) if u.get("nextResetMs") else None,
            "read_at": _iso_from_ms(read_at) if read_at else None,
            "plan": u.get("grokPlanLabel"),
        },
    }


# ---- collector contract -------------------------------------------------------------------------
# Grok Bot (Cursor/xAI "sand") weekly included usage, the number Vorssaint shows as "Grok".
# Preferred: live API with the WorkosCursorSessionToken cookie, from GROK_SESSION_TOKEN in .env or the
# keychain item `watch-grok` (account `session`). Fallback: Grok Bot's own on-disk cache (fresh while Grok Bot runs).
from ..model import WEEK_S, AuthError, ProviderError, to_epoch, window  # noqa: E402
from ..env import get as env_get  # noqa: E402
from ..net import keychain  # noqa: E402

KEYCHAIN_SERVICE = "watch-grok"
CACHE_MAX_AGE_S = 12 * 3600


def _normalize(raw: dict, source: str) -> dict:
    w = raw["week"] or {}
    used = w.get("used")
    out = {
        "plan": w.get("plan"),
        "session": None,
        "week": window(None if used is None else used * 100, w.get("resets_at"), WEEK_S),
        "source": source,
    }
    if w.get("read_at"):
        out["as_of"] = to_epoch(w["read_at"])
    return out


def fetch() -> dict:
    cookie = env_get("GROK_SESSION_TOKEN") or keychain(KEYCHAIN_SERVICE, "session")
    api_error = "no Grok cookie set"
    if cookie:
        try:
            return _normalize(grok_usage({"WorkosCursorSessionToken": cookie}), "api")
        except PermissionError:
            api_error = "cookie expired"
        except Exception as e:  # network etc: still try the cache
            api_error = type(e).__name__
    try:
        cached = grok_usage_from_cache(max_age_s=CACHE_MAX_AGE_S)
    except OSError:
        cached = None
    if cached is None:
        if cookie:
            raise ProviderError(f"api: {api_error}; no fresh Grok Bot cache")
        raise AuthError("no cookie, Grok Bot cache stale")
    return _normalize(cached, "cache")
