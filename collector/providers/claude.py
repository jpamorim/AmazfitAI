"""Claude (Pro/Max) 5-hour + weekly usage, read the way the Vorssaint app does it.

1. Read the usage Claude Code caches in ~/.claude.json (`cachedUsageUtilization`): no network.
2. If that is stale, ask the Claude Code CLI itself with a `get_usage` control request (no prompt,
   no model quota). The CLI owns the token refresh and remembers 429s per token, so we never call
   api.anthropic.com/api/oauth/usage directly (that got us HTTP 429 at 30 s polling).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time

from ..model import SESSION_S, WEEK_S, ProviderError, window

CACHE_FRESH_S = 5 * 60  # use Claude Code's own cache while it is this fresh
CLI_MIN_GAP_S = 5 * 60  # ask the CLI at most this often
CLI_TIMEOUT_S = 25
CLI_ARGS = ["--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--tools", "", "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "",
            "--settings", '{"disableAllHooks":true}']

_lock = threading.Lock()
_last_cli: dict = {"at": 0.0, "result": None}


def parse(data: dict, plan: str | None = None) -> dict:
    """`data` has the oauth/usage shape: {five_hour: {utilization, resets_at}, seven_day: {...}}."""
    fh = data.get("five_hour") or {}
    sd = data.get("seven_day") or {}
    return {
        "plan": plan,
        "session": window(fh.get("utilization"), fh.get("resets_at"), SESSION_S),
        "week": window(sd.get("utilization"), sd.get("resets_at"), WEEK_S),
    }


def _config_path() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return os.path.join(base, ".claude.json") if base else os.path.expanduser("~/.claude.json")


def read_cache(path: str | None = None) -> tuple[dict, float] | None:
    """-> (utilization dict, fetched_at epoch s) from Claude Code's cache, or None."""
    try:
        with open(path or _config_path()) as fh:
            c = json.load(fh).get("cachedUsageUtilization") or {}
    except (OSError, ValueError):
        return None
    util, ms = c.get("utilization"), c.get("fetchedAtMs")
    if not isinstance(util, dict) or not ms:
        return None
    return util, ms / 1000


def _claude_bin() -> str:
    found = shutil.which("claude")
    if found:
        return found
    for p in ("/opt/homebrew/bin/claude", "/usr/local/bin/claude", os.path.expanduser("~/.local/bin/claude"),
              os.path.expanduser("~/.claude/local/claude")):
        if os.path.exists(p):
            return p
    raise ProviderError("claude CLI not found")


def ask_cli(timeout: float = CLI_TIMEOUT_S) -> dict:
    """Run Claude Code's `get_usage` control request; returns its response dict."""
    p = subprocess.Popen([_claude_bin(), *CLI_ARGS], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    try:
        for rid, req in (("initialize", {"subtype": "initialize"}),
                         ("usage", {"subtype": "get_usage", "skip_behaviors": True})):
            p.stdin.write(json.dumps({"type": "control_request", "request_id": rid, "request": req}) + "\n")
            p.stdin.flush()
        for line in p.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            r = m.get("response") or {}
            if m.get("type") == "control_response" and r.get("request_id") == "usage":
                if r.get("subtype") != "success":
                    raise ProviderError("claude CLI: usage failed")
                return r.get("response") or {}
        raise ProviderError("claude CLI: no usage reply")
    finally:
        timer.cancel()
        p.kill()
        p.wait()


def from_cli_response(resp: dict) -> dict:
    if not resp.get("rate_limits_available") or not isinstance(resp.get("rate_limits"), dict):
        raise ProviderError("claude CLI: no rate limits (logged out?)")
    plan = (resp.get("subscription_type") or "").title() or None
    return parse(resp["rate_limits"], plan)


def _same_reset_times(a: dict, b: dict) -> bool:
    keys = ("five_hour", "seven_day")
    ra = [(a.get(k) or {}).get("resets_at") for k in keys]
    rb = [(b.get(k) or {}).get("resets_at") for k in keys]
    return any(ra) and ra == rb


def fetch(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    cached = read_cache()
    if cached and now - cached[1] < CACHE_FRESH_S:
        r = parse(cached[0], "Pro")
        r["as_of"] = int(cached[1])
        if _last_cli["result"] and _last_cli["result"].get("plan"):
            r["plan"] = _last_cli["result"]["plan"]
        return r
    with _lock:
        if now - _last_cli["at"] < CLI_MIN_GAP_S:
            if _last_cli["result"]:
                return dict(_last_cli["result"])
            raise ProviderError("claude CLI: waiting to retry")
        _last_cli["at"] = now  # also throttles retries after a failure
        resp = ask_cli()
        result = from_cli_response(resp)
        result["as_of"] = int(now)
        # When its live request is refused (e.g. 429) the CLI silently answers from the same
        # ~/.claude.json cache; identical reset timestamps give that away. Report its real age.
        if cached and _same_reset_times(resp.get("rate_limits") or {}, cached[0]):
            result["as_of"] = int(cached[1])
        _last_cli["result"] = result
        return dict(result)
