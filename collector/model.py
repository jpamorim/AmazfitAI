"""Normalized usage shape shared by every provider.

A window is {"used": percent 0-100 (float, 1 decimal), "resets_at": epoch seconds | None,
"window_s": length of the window in seconds}. Epoch seconds (not ISO) keeps parsing trivial on the
watch. `resets_at` is None while a window hasn't started (Antigravity does this).
"""
from __future__ import annotations

from datetime import datetime, timezone

SESSION_S = 5 * 3600
WEEK_S = 7 * 24 * 3600


class ProviderError(Exception):
    """A provider failed in a way worth showing on the watch (short, no secrets)."""


class AuthError(ProviderError):
    """Credentials missing or expired."""


class RateLimited(ProviderError):
    """HTTP 429. `retry_after` is the server's hint in seconds, if it sent one."""

    def __init__(self, retry_after: int | None = None):
        super().__init__("rate limited")
        self.retry_after = retry_after


def to_epoch(value) -> int | None:
    """Accept epoch seconds, epoch milliseconds, or an ISO-8601 string; return epoch seconds."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return int(v / 1000) if v > 1e11 else int(v)
    s = str(value).strip()
    if s.isdigit():
        return to_epoch(int(s))
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if dt.year <= 1970:
        return None
    return int(dt.timestamp())


def window(used_pct, resets_at, window_s: int) -> dict | None:
    if used_pct is None:
        return None
    used = max(0.0, min(100.0, float(used_pct)))
    return {"used": round(used, 1), "resets_at": to_epoch(resets_at), "window_s": int(window_s)}
