"""Brain key rotation: precomputed health is used eagerly, not rediscovered.

A recorded "this key is dry" verdict must steer rotation without a request, and
must survive past the freshness window for as long as the reset it names is
still ahead. A live 429 must teach the pool the same fact.

Run with the project venv:  .venv/bin/python test_brain_rotation.py
Points the usage cache and the cooldown state at throwaway files and fakes the
chain, so it never reads provider config or touches the live stores.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import json
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from freeda_app.runtime import brains

TMP = Path(tempfile.mkdtemp(prefix="freeda-brain-rotation-"))
CACHE = TMP / "brain-usage-cache.json"
STATE = TMP / "brain_state.json"
brains._usage_cache_path = lambda: CACHE
brains._state_path = lambda: STATE

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


def cand(key: str, provider: str = "tokenharbor",
         model: str = "deepseek-v4.1-flash:free") -> brains.Candidate:
    return brains.Candidate(brain="think", provider=provider, model=model,
                            base_url="https://tokenharbor.ai/v1", api_key=key)


def write_reading(key: str, provider: str, used_pct: float,
                  resets: float, at: float) -> None:
    cache = brains._read_json(CACHE)
    cache[brains._usage_ident(provider, key)] = {
        "used_pct": used_pct, "resets": resets, "at": at}
    brains._write_json(CACHE, cache)


NOW = time.time()
DAY = 86400.0

print("=== a fresh reading is trusted, a stale one is not ===")
write_reading("k_fresh", "tokenharbor", 26.0, NOW + DAY, NOW)
r = brains._usage_reading("tokenharbor", "k_fresh")
check("a fresh reading is returned", r is not None and r["used_pct"] == 26.0, r)
write_reading("k_stale", "tokenharbor", 26.0, NOW - 10, NOW - 3 * DAY)
check("a stale reading is dropped", brains._usage_reading("tokenharbor", "k_stale") is None)

print()
print("=== a named future reset outlives the freshness window ===")
write_reading("k_dry", "tokenharbor", 100.0, NOW + 3 * DAY, NOW - 3 * DAY)
check("an old dry reading is dropped by default",
      brains._usage_reading("tokenharbor", "k_dry") is None)
check("but is trusted with allow_reset while its reset is ahead",
      brains._usage_reading("tokenharbor", "k_dry", allow_reset=True) is not None)
write_reading("k_done", "tokenharbor", 100.0, NOW - 60, NOW - 3 * DAY)
check("a passed reset is never trusted",
      brains._usage_reading("tokenharbor", "k_done", allow_reset=True) is None)

print()
print("=== blocked means blocked for the whole reset window ===")
check("a dry key stays blocked past the window", brains._live_usage_blocked(cand("k_dry")) is True)
check("a recovered key is not blocked", brains._live_usage_blocked(cand("k_done")) is False)
check("a key with headroom is not blocked", brains._live_usage_blocked(cand("k_fresh")) is False)

print()
print("=== _usage_exhausted reads the reset, not the clock ===")
check("under 100% is never exhausted",
      brains._usage_exhausted({"used_pct": 26.0, "resets": NOW + DAY}) is False)
check("100% with a future reset is exhausted",
      brains._usage_exhausted({"used_pct": 100.0, "resets": NOW + DAY}) is True)
check("100% with a passed reset is not exhausted",
      brains._usage_exhausted({"used_pct": 100.0, "resets": NOW - 60}) is False)
check("100% with no reset trusts the reading",
      brains._usage_exhausted({"used_pct": 100.0}) is True)

print()
print("=== order() drops dry keys and ranks by recorded headroom ===")
brains.chain = lambda brain: [cand("ka"), cand("kb"), cand("kc")]
brains._load_state = dict
write_reading("ka", "tokenharbor", 26.0, NOW + DAY, NOW)
write_reading("kb", "tokenharbor", 2.0, NOW + DAY, NOW)
write_reading("kc", "tokenharbor", 100.0, NOW + 3 * DAY, NOW - 3 * DAY)  # dry, stale reading
ordered = brains.order("think")
keys = [c.api_key for c in ordered]
check("a dry key is left out of the order", "kc" not in keys, keys)
check("the lower-usage key leads", keys[0] == "kb", keys)
check("the higher-usage key follows", keys[1] == "ka", keys)

print()
print("=== order() falls open when every key is dry, rather than returning nothing ===")
write_reading("ka", "tokenharbor", 100.0, NOW + DAY, NOW)
write_reading("kb", "tokenharbor", 100.0, NOW + DAY, NOW)
ordered = brains.order("think")
check("a turn still has somewhere to go", len(ordered) == 3, [c.api_key for c in ordered])

print()
print("=== a live 429 teaches the usage pool ===")
brains._load_state = dict  # setdefault then _save_state of the throwaway file
err = ("Error code: 429 - Rate limit reached for the free route. "
       "Please try again in 600s.")
before = brains._live_usage_blocked(cand("kz"))
brains.report_failure("think", cand("kz"), "rate_limit", err)
after = brains._live_usage_blocked(cand("kz"))
check("the key is not blocked before the failure", before is False)
check("the 429's reset is recorded in the usage pool", after is True)
saved = brains._read_json(STATE).get("brains", {}).get("think", {})
cooldown = saved.get(cand("kz").id, {})
check("the cooldown also carries the reset", cooldown.get("resets", 0) > NOW, cooldown)

print()
print("=== a recorded dry verdict beats a chat probe (check agrees with rotation) ===")
brains._probe_models = lambda pcfg, key, timeout=30.0: {"status": "active", "httpStatus": 200}
calls = {"chat": 0}


def fake_chat_active(provider, pcfg, key, model, timeout=45.0):
    calls["chat"] += 1
    return {"status": "active", "httpStatus": 200}


def fake_chat_dry(provider, pcfg, key, model, timeout=45.0):
    calls["chat"] += 1
    return {"status": "quota_exhausted", "httpStatus": 429,
            "quotaUntil": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()}


TH_CFG = {"baseUrl": "https://tokenharbor.ai/v1"}
write_reading("pkey_dry", "tokenharbor", 100.0, NOW + 3 * DAY, NOW - 3 * DAY)  # stale, future reset
brains._probe_chat = fake_chat_active
res = brains._probe_key("tokenharbor", TH_CFG, "pkey_dry", "m", meta=None)
check("a recorded dry verdict is preferred", res["status"] == "quota_exhausted", res)
check("...without spending a chat probe", calls["chat"] == 0, calls)
check("...and the reset is carried through", bool(res.get("quotaUntil")), res)

calls["chat"] = 0
brains._probe_chat = fake_chat_dry
res = brains._probe_key("tokenharbor", TH_CFG, "pkey_fresh", "m",
                        meta={"status": "active", "lastChecked": brains._now_iso()})
check("a /models 'active' is never taken as a quota verdict", res["status"] == "quota_exhausted", res)
check("...so a chat probe is spent", calls["chat"] == 1, calls)

calls["chat"] = 0
res = brains._probe_key("tokenharbor", TH_CFG, "pkey_fresh2", "m",
                        meta={"status": "quota_exhausted",
                              "lastChecked": brains._now_iso(),
                              "quotaUntil": (datetime.now(timezone.utc)
                                             + timedelta(days=2)).isoformat()})
check("a fresh exhausted verdict is reused unprobed",
      res["status"] == "quota_exhausted" and bool(res.get("chatSkipped")), res)
check("...and no chat probe is spent", calls["chat"] == 0, calls)

print()
print("=== check_keys keeps a known verdict when a probe is inconclusive ===")
SECRETS = TMP / "freeda.secrets.json"
brains.secrets_path = lambda: SECRETS
brains._providers = lambda: {"tokenharbor": {
    "baseUrl": "https://tokenharbor.ai/v1", "model": "deepseek-v4.1-flash:free"}}
brains._provider_keys = lambda name, pcfg: ["knowndry"]
brains._probe_key = lambda name, pcfg, key, model, meta=None, force_chat=False: {
    "status": "error", "httpStatus": None, "error": "network blip"}
SECRETS.write_text(json.dumps({"providers": {"tokenharbor": {"keysgeneral": [
    {"apiKey": "knowndry", "status": "quota_exhausted",
     "lastChecked": brains._now_iso()}]}}}))
brains.check_keys("tokenharbor")
kept = json.loads(SECRETS.read_text())["providers"]["tokenharbor"]["keysgeneral"][0]
check("a blip does not erase a known verdict", kept["status"] == "quota_exhausted", kept)

print()
print("=== an account-level free cap is told apart from a per-key 429 ===")
CAP = ("Error: Rate limit exceeded: free-models-per-day. Add 10 credits to "
       "unlock 1000 free model requests per day: "
       "https://openrouter.ai/settings/credits?utm_campaign=free_daily_limit")
check("OpenRouter's free daily cap is an account cap",
      brains.account_cap_reached(CAP) is True)
check("a per-key 429 is not an account cap",
      brains.account_cap_reached("Error code: 429 - try again in 600s") is False)
check("a non-quota error is not an account cap",
      brains.account_cap_reached("opencode failed: Warning: Server ...") is False)
check("an empty error is not an account cap",
      brains.account_cap_reached("") is False)
check("the cap still classifies as rate_limit for the cooldown",
      brains.classify_error(CAP) == "rate_limit")

print()
print("=== OpenRouter's free counter is read as a quota, not ignored ===")
brains._load_state = dict


def write_raw(key: str, provider: str, reading: dict) -> None:
    cache = brains._read_json(CACHE)
    cache[brains._usage_ident(provider, key)] = reading
    brains._write_json(CACHE, cache)


write_raw("osk_full", "openrouter", {"free_used": 50, "free_limit": 50,
                                     "usd_used": 0.0, "at": NOW})
write_raw("osk_free", "openrouter", {"free_used": 0, "free_limit": 50,
                                     "usd_used": 0.0, "at": NOW})
check("a 50/50 free counter reads as 100% used",
      brains._usage_used_pct({"free_used": 50, "free_limit": 50, "at": NOW}) == 100.0)
check("a 50/50 key is exhausted",
      brains._usage_exhausted({"free_used": 50, "free_limit": 50, "at": NOW}) is True)
check("a 0/50 key is not exhausted",
      brains._usage_exhausted({"free_used": 0, "free_limit": 50, "at": NOW}) is False)
check("a spent credit budget is exhausted",
      brains._usage_exhausted({"usd_used": 100.0, "usd_limit": 100.0, "at": NOW}) is True)
check("the reset is the next UTC midnight after the reading",
      brains._usage_reset_at({"free_limit": 50, "at": NOW}) > NOW)
check("a dry OpenRouter key is blocked for the turn",
      brains._live_usage_blocked(cand("osk_full", provider="openrouter")) is True)
check("an unused OpenRouter key is not",
      brains._live_usage_blocked(cand("osk_free", provider="openrouter")) is False)
check("a dry key ranks behind one with headroom",
      brains._usage_rank(cand("osk_full", provider="openrouter")) >
      brains._usage_rank(cand("osk_free", provider="openrouter")))

print()
print("=== order() leaves a spent OpenRouter key out ===")
brains.chain = lambda brain: [cand("osk_full", provider="openrouter"),
                              cand("osk_free", provider="openrouter")]
brains._load_state = dict
keys = [c.api_key for c in brains.order("think")]
check("the 50/50 key is not offered", "osk_full" not in keys, keys)
check("the 0/50 key leads", keys[:1] == ["osk_free"], keys)

print()
print("=== an all-dry pool reports its soonest recovery ===")
brains.chain = lambda brain: [cand("osk_full", provider="openrouter")]
write_raw("osk_full", "openrouter", {"free_used": 50, "free_limit": 50, "at": NOW})
label, when = brains.next_recovery("think")
check("the dry key is named as the next recovery", label.startswith("openrouter/"), label)
check("and it names a future moment", when > time.time(), when)
check("the message says the pool is out of quota",
      "out of quota" in brains.exhausted_message("think"))
check("order() still falls open so the turn can report rather than hang",
      [c.api_key for c in brains.order("think")] == ["osk_full"])

print()
print("=== refresh_usage re-probes only stale keys ===")
brains._usage_refresh_enabled = lambda: True
probes = {"n": 0}


class _FakeProbe:
    @staticmethod
    def fetch_all(cands, refresh=False):
        probes["n"] += 1
        return {}


brains._usage_probe_module = lambda: _FakeProbe
write_reading("rf_stale", "tokenharbor", 10.0, NOW + DAY, NOW - 3600)
check("a stale key asks for a refresh", brains.refresh_usage([cand("rf_stale")]) == 1)
check("...and the reader ran once", probes["n"] == 1, probes)
write_reading("rf_fresh", "tokenharbor", 10.0, NOW + DAY, NOW)
check("a fresh key asks for nothing", brains.refresh_usage([cand("rf_fresh")]) == 0)
check("...and the reader did not run again", probes["n"] == 1, probes)
write_reading("rf_off", "tokenharbor", 10.0, NOW + DAY, NOW - 3600)
brains._usage_refresh_enabled = lambda: False
check("the refresh can be turned off", brains.refresh_usage([cand("rf_off")]) == 0)
brains._usage_refresh_enabled = lambda: True
brains._usage_probe_module = lambda: None
check("a missing reader is not an error", brains.refresh_usage([cand("rf_off")]) == 0)

print()
print("=== the wiring is in place ===")
repo = Path(__file__).resolve().parents[2]
b_src = "".join(
    (repo / "app" / "freeda_app" / "runtime" / f).read_text()
    for f in ("brains.py", "brains_config.py", "brains_chains.py", "brains_health.py",
              "brains_usage.py", "brains_probe.py"))
l_src = "".join(
    (repo / "app" / "freeda_app" / "runtime" / f).read_text()
    for f in ("local_qwen_client.py", "lqc_util.py", "lqc_transcript.py", "lqc_ratelimit.py",
              "lqc_providers.py", "lqc_sessions.py", "lqc_timeout.py", "lqc_memory.py",
              "lqc_direct.py", "lqc_summarize.py", "lqc_tools.py", "lqc_drain.py",
              "lqc_pyclaw.py", "lqc_chat.py"))
check("order ranks by recorded usage", "_usage_rank" in b_src)
check("a 429 feeds the usage pool", "_record_usage_reset" in b_src)
check("the rotation loop re-consults health each pass",
      "while pending:" in l_src and "mod.next_available(brain, exclude=tried)" in l_src)
check("a capped account drops its other keys from the turn",
      "if c.provider != capped" in l_src)
check("the account-cap guard is available to the loop",
      "def _account_free_cap" in l_src and "account_cap_reached" in b_src)
check("the usage filter reads OpenRouter's free counter",
      "_usage_used_pct" in b_src and "free_limit" in b_src)
check("the loop skips known-dry keys before trying",
      "_known_dry(mod, c)" in l_src)
check("an all-dry pool is reported, not walked",
      "mod.exhausted_message(brain)" in l_src)
check("a turn refreshes stale usage before filtering",
      "mod.refresh_usage, candidates" in l_src)
check("the refresh re-probes only stale keys",
      "def refresh_usage" in b_src and "_USAGE_REFRESH_S" in b_src)

print()
print("FAILURES:", FAILURES or "none")
raise SystemExit(1 if FAILURES else 0)
