import json
import threading
import urllib.error
import urllib.request

import pytest

from collector import collect as C
from collector.model import AuthError, ProviderError, RateLimited, to_epoch, window
from collector.providers import antigravity, claude, codex
from collector.server import Service, make_handler


# ---- model ---------------------------------------------------------------------------------------

def test_to_epoch_accepts_seconds_ms_and_iso():
    assert to_epoch(1795745895) == 1795745895
    assert to_epoch(1795745895123) == 1795745895
    assert to_epoch("2026-11-27T02:30:00.309705+00:00") == 1795746600
    assert to_epoch("2026-11-27T02:30:00Z") == 1795746600
    assert to_epoch("1970-01-01T00:00:00Z") is None
    assert to_epoch(None) is None


def test_window_clamps_and_rounds():
    assert window(104.2, None, 60) == {"used": 100.0, "resets_at": None, "window_s": 60}
    assert window(16.66, 1795745895, 18000) == {"used": 16.7, "resets_at": 1795745895, "window_s": 18000}
    assert window(None, 1, 1) is None


# ---- provider parsing (fixtures mirror the live shapes seen 2026-11-26) --------------------------

def test_claude_parse():
    data = {"five_hour": {"utilization": 62.0, "resets_at": "2026-11-27T02:30:00.309705+00:00"},
            "seven_day": {"utilization": 25.0, "resets_at": "2026-11-27T08:00:00.309724+00:00"},
            "limits": [{"kind": "session", "percent": 62}]}
    r = claude.parse(data, "Pro")
    assert r["plan"] == "Pro"
    assert r["session"] == {"used": 62.0, "resets_at": 1795746600, "window_s": 18000}
    assert r["week"]["used"] == 25.0 and r["week"]["window_s"] == 604800


def test_codex_parse():
    data = {"plan_type": "plus", "rate_limit": {
        "primary_window": {"used_percent": 16, "limit_window_seconds": 18000, "reset_at": 1795745895},
        "secondary_window": {"used_percent": 24, "limit_window_seconds": 604800, "reset_at": 1795791040}}}
    r = codex.parse(data)
    assert r["plan"] == "Plus"
    assert r["session"] == {"used": 16.0, "resets_at": 1795745895, "window_s": 18000}
    assert r["week"] == {"used": 24.0, "resets_at": 1795791040, "window_s": 604800}


def test_codex_parse_missing_windows():
    assert codex.parse({"rate_limit": {}}) == {"plan": None, "session": None, "week": None}


def test_antigravity_parse_picks_gemini_group():
    groups = {
        "Gemini Models": {"session": {"used": 0.0015, "resets_at": None},
                          "week": {"used": 0.0525, "resets_at": "2026-12-03T07:02:14Z"}},
        "Claude and GPT models": {"week": {"used": 0.5, "resets_at": None}},
    }
    r = antigravity.parse(groups)
    assert r["session"] == {"used": 0.1, "resets_at": None, "window_s": 18000}
    assert r["week"]["used"] == pytest.approx(5.25, abs=0.06)
    with pytest.raises(ProviderError):
        antigravity.parse({})


# ---- collect: isolation + stale carry-over --------------------------------------------------------

def _ok(used):
    return lambda: {"plan": "P", "session": window(used, 100, 18000), "week": None}


def _boom(exc):
    def f():
        raise exc
    return f


def test_failure_is_isolated_and_keeps_previous_values():
    first = C.collect(providers=[("a", "A", _ok(10)), ("b", "B", _ok(20))], now=1000)
    assert all(s["ok"] for s in first["services"])

    second = C.collect(first, providers=[("a", "A", _ok(11)), ("b", "B", _boom(AuthError("expired")))], now=2000)
    a, b = second["services"]
    assert a["ok"] and a["session"]["used"] == 11.0 and a["fetched_at"] == 2000
    assert not b["ok"] and b["auth"] and b["error"] == "expired"
    assert b["session"]["used"] == 20.0 and b["fetched_at"] == 1000  # last good, with its age


def test_unexpected_error_message_is_not_leaked():
    snap = C.collect(providers=[("a", "A", _boom(ValueError("Bearer sk-secret")))], now=1)
    assert snap["services"][0]["error"] == "ValueError"


def test_as_of_overrides_fetched_at():
    snap = C.collect(providers=[("g", "G", lambda: {"week": None, "as_of": 42})], now=1000)
    assert snap["services"][0]["fetched_at"] == 42


def test_save_and_load_roundtrip(tmp_path):
    p = tmp_path / "x" / "usage.json"
    C.save({"v": 1, "services": []}, str(p))
    assert C.load(str(p)) == {"v": 1, "services": []}
    assert C.load(str(tmp_path / "missing.json")) is None


# ---- server ---------------------------------------------------------------------------------------

@pytest.fixture
def server(tmp_path):
    from http.server import ThreadingHTTPServer

    svc = Service(str(tmp_path / "usage.json"), providers=[("a", "A", _ok(5))])
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc, "sekret"))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _get(url, method="GET", headers=None):
    req = urllib.request.Request(url, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.read()


def test_server_requires_key(server):
    with pytest.raises(urllib.error.HTTPError) as e:
        _get(server + "/usage.json")
    assert e.value.code == 401
    code, body = _get(server + "/usage.json", headers={"X-Watch-Key": "sekret"})
    assert code == 200 and json.loads(body)["services"][0]["id"] == "a"
    code, _ = _get(server + "/usage.json?k=sekret")
    assert code == 200


def test_server_refresh_and_health(server):
    code, body = _get(server + "/refresh?k=sekret", method="POST")
    assert code == 200 and json.loads(body)["v"] == 1
    assert _get(server + "/healthz") == (200, b"ok")


# ---- pacing + 429 backoff --------------------------------------------------------------------------

def _counting(used):
    calls = []

    def f():
        calls.append(1)
        return {"plan": "P", "session": window(used, 100, 18000), "week": None}
    return f, calls


def test_min_interval_paces_a_provider():
    fn, calls = _counting(10)
    first = C.collect(providers=[("c", "C", fn, 300)], now=1000)
    second = C.collect(first, providers=[("c", "C", fn, 300)], now=1030)
    assert len(calls) == 1
    assert second["services"][0]["ok"] and second["services"][0]["fetched_at"] == 1000
    C.collect(second, providers=[("c", "C", fn, 300)], now=1300)
    assert len(calls) == 2


def test_rate_limit_keeps_good_data_and_backs_off():
    fn, calls = _counting(10)
    first = C.collect(providers=[("c", "C", fn)], now=1000)
    limited = C.collect(first, providers=[("c", "C", _boom(RateLimited(None)))], now=1030)
    s = limited["services"][0]
    assert s["ok"] is True and s["error"] == "rate limited"
    assert s["session"]["used"] == 10.0 and s["fetched_at"] == 1000
    assert s["next_at"] == 1030 + C.RATE_LIMIT_BACKOFF_S
    # during the backoff the provider isn't called at all
    C.collect(limited, providers=[("c", "C", fn)], now=1100)
    assert len(calls) == 1


def test_rate_limit_honours_longer_retry_after():
    first = C.collect(providers=[("c", "C", _ok(1))], now=0)
    s = C.collect(first, providers=[("c", "C", _boom(RateLimited(900)))], now=10)["services"][0]
    assert s["next_at"] == 910


def test_rate_limit_without_previous_data_is_not_ok():
    s = C.collect(providers=[("c", "C", _boom(RateLimited(None)))], now=0)["services"][0]
    assert s["ok"] is False and s["error"] == "rate limited"


def test_consecutive_rate_limits_double_the_backoff_up_to_a_cap():
    snap = C.collect(providers=[("c", "C", _ok(1))], now=0)
    t, waits = 0, []
    for _ in range(5):
        t = (snap["services"][0].get("next_at") or t) + 1
        snap = C.collect(snap, providers=[("c", "C", _boom(RateLimited(None)))], now=t)
        waits.append(snap["services"][0]["next_at"] - t)
    assert waits == [300, 600, 1200, 1800, 1800]
    # a success resets it
    t = snap["services"][0]["next_at"] + 1
    snap = C.collect(snap, providers=[("c", "C", _ok(2))], now=t)
    snap = C.collect(snap, providers=[("c", "C", _boom(RateLimited(None)))], now=t + 1)
    assert snap["services"][0]["next_at"] - (t + 1) == 300


# ---- claude via Claude Code (cache file, then CLI) ---------------------------------------------------

def _util(sess, week):
    return {"five_hour": {"utilization": sess, "resets_at": "2026-11-27T12:20:00+00:00"},
            "seven_day": {"utilization": week, "resets_at": "2026-11-27T08:00:00+00:00"}}


@pytest.fixture
def claude_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(claude, "_last_cli", {"at": 0.0, "result": None})
    calls = []
    monkeypatch.setattr(claude, "ask_cli", lambda: calls.append(1) or {
        "rate_limits_available": True, "subscription_type": "pro", "rate_limits": _util(27, 30)})

    def write_cache(fetched_s, sess=10, week=27):
        (tmp_path / ".claude.json").write_text(json.dumps({"cachedUsageUtilization": {
            "fetchedAtMs": fetched_s * 1000, "utilization": _util(sess, week)}}))
    return write_cache, calls


def test_claude_uses_fresh_cache_without_cli(claude_env):
    write_cache, calls = claude_env
    write_cache(1000)
    r = claude.fetch(now=1100)
    assert r["session"]["used"] == 10.0 and r["week"]["used"] == 27.0 and r["as_of"] == 1000
    assert calls == []


def test_claude_asks_cli_when_cache_stale_and_paces_it(claude_env):
    write_cache, calls = claude_env
    write_cache(0)
    r = claude.fetch(now=10_000)
    assert r["session"]["used"] == 27.0 and r["plan"] == "Pro" and r["as_of"] == 10_000
    claude.fetch(now=10_030)
    assert len(calls) == 1  # second call within 5 min reuses the CLI result
    claude.fetch(now=10_000 + claude.CLI_MIN_GAP_S)
    assert len(calls) == 2


def test_claude_cli_without_rate_limits_is_an_error():
    with pytest.raises(ProviderError):
        claude.from_cli_response({"rate_limits_available": False})


def test_claude_cli_answer_from_cache_keeps_cache_age(claude_env, monkeypatch):
    write_cache, calls = claude_env
    write_cache(1, sess=10, week=27)
    monkeypatch.setattr(claude, "ask_cli", lambda: {
        "rate_limits_available": True, "subscription_type": "pro", "rate_limits": _util(10, 27)})
    r = claude.fetch(now=10_000)
    assert r["as_of"] == 1  # same reset timestamps as the file cache -> it's the cached reading


# ---- .env settings --------------------------------------------------------------------------------

def test_env_parse_handles_quotes_comments_and_export():
    from collector import env
    text = '# c\nA=1\nexport B="two words"\nC=x #note\nD=\nE=\'a#b\'\nnot a line\n'
    assert env.parse(text) == {"A": "1", "B": "two words", "C": "x", "D": "", "E": "a#b"}


def test_env_file_does_not_override_real_env(tmp_path, monkeypatch):
    from collector import env
    f = tmp_path / ".env"
    f.write_text("AMZ_T1=file\nAMZ_T2=file\n")
    monkeypatch.setenv("AMZ_T1", "real")
    monkeypatch.delenv("AMZ_T2", raising=False)
    env.load(str(f))
    assert env.get("AMZ_T1") == "real" and env.get("AMZ_T2") == "file"
    monkeypatch.delenv("AMZ_T2")
    assert env.get("AMZ_EMPTY_X", "dflt") == "dflt"


def test_grok_prefers_env_cookie(monkeypatch):
    from collector.providers import grok
    seen = {}
    monkeypatch.setenv("GROK_SESSION_TOKEN", "tok")
    monkeypatch.setattr(grok, "keychain", lambda *a: pytest.fail("keychain read"))
    monkeypatch.setattr(grok, "grok_usage", lambda c: seen.update(c) or {"usagePercent": 5})
    monkeypatch.setattr(grok, "_normalize", lambda r, src: {"source": src})
    assert grok.fetch()["source"] == "api" and seen == {"WorkosCursorSessionToken": "tok"}


def test_key_comes_from_env_first(monkeypatch):
    from collector import __main__ as M
    monkeypatch.setenv("COLLECTOR_KEY", "from-env")
    monkeypatch.setattr(M, "keychain", lambda *a: pytest.fail("keychain read"))
    assert M.get_or_create_key() == "from-env"
