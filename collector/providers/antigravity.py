"""Antigravity (Google AI Pro) quota: 5-hour + weekly, per model group. Never prints tokens."""
import base64, datetime as dt, json, os, re, subprocess, urllib.error, urllib.parse, urllib.request

AGY = os.path.expanduser("~/.gemini/bin/agy")
HOST = "https://daily-cloudcode-pa.googleapis.com"   # same host agy uses; prod host shows no real usage
CLIENT_ID = "1071006060591-tmhssin2h21lcre235vtolojh4g403ep.apps.googleusercontent.com"


def _cred():
    raw = subprocess.run(["security", "find-generic-password", "-s", "gemini", "-a", "antigravity", "-w"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return json.loads(base64.b64decode(raw.split(":", 1)[1]))["token"]


def _expired(tok, slack=120):
    try:
        exp = dt.datetime.fromisoformat(tok["expiry"].replace("Z", "+00:00"))
    except Exception:
        return True
    return exp <= dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=slack)


def _refresh_in_memory(refresh_token):
    """Mint a fresh access token without writing anything back to the keychain.
    The installed-app client secret is read from the agy binary at runtime (not stored here)."""
    blob = open(AGY, "rb").read()
    for secret in sorted(set(re.findall(rb"GOCSPX-[A-Za-z0-9_-]{28}", blob))):
        data = urllib.parse.urlencode({"client_id": CLIENT_ID, "client_secret": secret.decode(),
                                       "refresh_token": refresh_token, "grant_type": "refresh_token"}).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=data),
                                        timeout=15) as r:
                return json.loads(r.read())["access_token"]
        except urllib.error.HTTPError:
            continue
    raise RuntimeError("token refresh failed (no matching client secret in agy binary)")


def _user_agent():
    try:
        ver = json.load(open(AGY + ".version.json"))["version"]
    except Exception:
        ver = "1.5.18"
    # The "antigravity/cli/<ver>" form is what makes the server include the Gemini group.
    return f"antigravity/cli/{ver} (aidev_client; os_type=darwin; arch=arm64; auth_method=consumer)"


def _quota_summary():
    tok = _cred()
    access = _refresh_in_memory(tok["refresh_token"]) if _expired(tok) else tok["access_token"]
    req = urllib.request.Request(
        HOST + "/v1internal:retrieveUserQuotaSummary",
        data=json.dumps({"project": "aicode-consumers"}).encode(), method="POST",
        headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json",
                 "User-Agent": _user_agent()})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def _quota_summary_via_agy():
    """Fallback: exactly what Vorssaint does. Sends no prompt (0 tokens), ~3 s, but agy may rewrite
    its own keychain token when it refreshes."""
    out = subprocess.run([AGY, "-p", "/usage", "--output-format", "json", "--print-timeout", "40s"],
                         capture_output=True, text=True, timeout=60).stdout
    data = json.loads(out)["command"]["data"]
    return {"groups": [{"displayName": g["name"], "buckets": [
        {"bucketId": b["id"], "window": b["window"], "remainingFraction": b.get("remaining_fraction"),
         "resetTime": None if b.get("reset_time", "").startswith("1970") else b.get("reset_time")}
        for b in g["buckets"]]} for g in data["groups"]]}


def antigravity_usage(fallback_to_agy=True):
    """-> {"Gemini Models": {"session": {"used": 0.0, "resets_at": iso|None}, "week": {...}},
           "Claude and GPT models": {...}, ...}"""
    try:
        summary = _quota_summary()
    except Exception:
        if not fallback_to_agy:
            raise
        summary = _quota_summary_via_agy()
    result = {}
    for g in summary.get("groups", []):
        slot = result.setdefault(g.get("displayName", "?"), {})
        for b in g.get("buckets", []):
            key = {"5h": "session", "weekly": "week"}.get(b.get("window"), b.get("window") or b.get("bucketId"))
            rem = b.get("remainingFraction")
            slot[key] = {"used": None if rem is None else round(1.0 - float(rem), 4),
                         "resets_at": b.get("resetTime"),   # absent while the window hasn't started
                         "bucket_id": b.get("bucketId")}
    return result



# ---- collector contract -------------------------------------------------------------------------
from ..model import SESSION_S, WEEK_S, ProviderError, window  # noqa: E402

GROUP = "Gemini Models"


def parse(groups: dict, group: str = GROUP) -> dict:
    """groups: output of antigravity_usage(). `used` there is a 0..1 fraction."""
    g = groups.get(group)
    if g is None:
        raise ProviderError(f"group '{group}' missing")

    def win(slot, secs):
        w = g.get(slot)
        if not w or w.get("used") is None:
            return None
        return window(w["used"] * 100, w.get("resets_at"), secs)

    return {"plan": "AI Pro", "session": win("session", SESSION_S), "week": win("week", WEEK_S)}


def fetch() -> dict:
    return parse(antigravity_usage())


if __name__ == "__main__":
    print(json.dumps(antigravity_usage(), indent=2))
