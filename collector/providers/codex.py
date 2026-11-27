"""ChatGPT/Codex 5-hour + weekly usage via the Codex CLI login (~/.codex/auth.json)."""
from __future__ import annotations

import json
import os

from ..model import SESSION_S, WEEK_S, AuthError, window
from ..net import request_json

URL = "https://chatgpt.com/backend-api/wham/usage"
AUTH_PATH = os.path.expanduser("~/.codex/auth.json")


def _win(w: dict | None, default_s: int) -> dict | None:
    if not w:
        return None
    return window(w.get("used_percent"), w.get("reset_at"), w.get("limit_window_seconds") or default_s)


def parse(data: dict) -> dict:
    rl = data.get("rate_limit") or {}
    plan = data.get("plan_type")
    return {
        "plan": plan.title() if plan else None,
        "session": _win(rl.get("primary_window"), SESSION_S),
        "week": _win(rl.get("secondary_window"), WEEK_S),
    }


def fetch() -> dict:
    try:
        with open(AUTH_PATH) as fh:
            tokens = json.load(fh)["tokens"]
        access, account = tokens["access_token"], tokens["account_id"]
    except (OSError, KeyError, ValueError):
        raise AuthError("no Codex login") from None
    data = request_json(URL, {"Authorization": f"Bearer {access}", "ChatGPT-Account-Id": account})
    return parse(data)
