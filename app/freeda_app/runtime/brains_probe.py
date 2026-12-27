"""Live key checking and rotation commands for the brain registry.

Extracted from ``brains`` — probing keys for expiry/quota, chat probes,
key rotation and _bf().chain editing."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional


def _bf():
    """The brains facade, lazily — constants, Candidate and sibling-leaf names
    resolve through it."""
    import sys
    return sys.modules.get("freeda_app.runtime.brains") or __import__("freeda_app.runtime.brains", fromlist=["x"])

# ---------------------------------------------------------------------------
# Live key checking (expiry / quota), recorded in the keysgeneral metadata
# ---------------------------------------------------------------------------
#: Model used to probe a provider's keys for real chat availability.
_CHECK_MODEL = {
    "tokenharbor": "deepseek-v4.1-flash:free",
    "openrouter": "openrouter/free",
}
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3,
             "fri": 4, "sat": 5, "sun": 6}
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}

#: How long recorded quota metadata stays trusted without a fresh check.
_QUOTA_STALE_S = 24 * 3600.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _parse_dt(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 or ``13 Nov 2026 at 09:55 UTC`` time to aware UTC.

    Returns ``None`` for anything unrecognised. Naive ISO values are read as
    UTC; provider reset strings without an explicit zone are also UTC.
    """
    text = str(value or "").strip()
    if not text:
        return None
    iso = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        dt = None
    if dt is not None:
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    m = re.match(
        r"^(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})"
        r"(?:\s+at\s+|\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([A-Za-z]{2,5})?$",
        text)
    if not m:
        return None
    month = _MONTHS.get(m.group(2).lower())
    if month is None:
        return None
    try:
        return datetime(int(m.group(3)), month, int(m.group(1)),
                        int(m.group(4)), int(m.group(5)),
                        int(m.group(6) or 0), tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize_refresh(value: Any, tz_hours: int = 3) -> Optional[str]:
    """Normalise a refresh time to the ISO-8601 next occurrence.

    Accepts the ``fri-1208`` shorthand (next Friday 12:08 in ``tz_hours``) and
    an existing ISO-8601 value, rolling the latter forward a week at a time
    until it is in the future so a recurring refresh never goes stale.
    """
    text = str(value or "").strip()
    if not text:
        return None

    m = re.match(r"^([a-z]{3})-(\d{2})(\d{2})$", text.lower())
    if m:
        weekday = _WEEKDAYS.get(m.group(1))
        hour, minute = int(m.group(2)), int(m.group(3))
        if weekday is None or not (0 <= hour < 24 and 0 <= minute < 60):
            return None
        tz = timezone(timedelta(hours=tz_hours))
        now = datetime.now(tz)
        days = (weekday - now.weekday()) % 7
        target = (now + timedelta(days=days)).replace(
            hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=7)
        return target.isoformat(timespec="seconds")

    # An ISO-8601 time: keep its wall clock, roll forward by whole weeks.
    if re.match(r"^\d{4}-\d{2}-\d{2}T", text):
        parsed = _parse_dt(text)
        if parsed is None:
            return None
        tz = timezone(timedelta(hours=tz_hours))
        now = datetime.now(tz)
        target = parsed.astimezone(tz)
        while target <= now:
            target += timedelta(days=7)
        return target.isoformat(timespec="seconds")
    return None


def _next_reset(interval: Any, now: Optional[datetime] = None) -> Optional[str]:
    """ISO-8601 UTC instant of the next ``daily``/``weekly``/``monthly`` reset."""
    now = now or datetime.now(timezone.utc)
    name = str(interval or "").strip().lower()
    if name == "daily":
        target = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0)
    elif name == "weekly":
        days = (7 - now.weekday()) % 7 or 7  # next Monday
        target = (now + timedelta(days=days)).replace(
            hour=0, minute=0, second=0, microsecond=0)
    elif name == "monthly":
        if now.month == 12:
            target = now.replace(year=now.year + 1, month=1, day=1,
                                 hour=0, minute=0, second=0, microsecond=0)
        else:
            target = now.replace(month=now.month + 1, day=1,
                                 hour=0, minute=0, second=0, microsecond=0)
    else:
        return None
    return target.astimezone(timezone.utc).isoformat(timespec="seconds")


def _probe_openrouter(pcfg: dict[str, Any], key: str,
                      timeout: float = 30.0) -> dict[str, Any]:
    """Classify an OpenRouter key from ``GET /api/v1/key``.

    Unlike a chat 429, this endpoint reports the exact gate: the free-model
    daily counter (resets at midnight UTC) and any per-key credit budget
    (with ``resets_at``). Using it lets rotation skip a key until its true
    reset instead of guessing from a hand-written refresh.
    """
    base = str(pcfg.get("baseUrl") or "https://openrouter.ai/api/v1").rstrip("/")
    request = urllib.request.Request(
        f"{base}/key", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read(65536).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        text = exc.read(600).decode("utf-8", "replace")
        status = "expired" if exc.code in (401, 403) else "error"
        return {"status": status, "httpStatus": exc.code, "error": text[:240]}
    except Exception as exc:  # noqa: BLE001 - a probe never raises
        return {"status": "error", "httpStatus": None,
                "error": f"{type(exc).__name__}: {exc}"[:240]}

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return {"status": "error", "httpStatus": 200,
                "error": "unexpected /key response"}

    now = datetime.now(timezone.utc)
    result: dict[str, Any] = {"status": "active", "httpStatus": 200}

    # A budget that blocks first (per-key cap, workspace budget, etc.).
    budget = data.get("effective_budget")
    if isinstance(budget, dict):
        remaining = budget.get("remaining_usd")
        try:
            blocked = remaining is not None and float(remaining) <= 0
        except (TypeError, ValueError):
            blocked = False
        if blocked:
            until = _parse_dt(budget.get("resets_at")) or _parse_dt(
                _next_reset(budget.get("reset_interval"), now))
            result.update({"status": "quota_exhausted", "gate": "budget"})
            if until is not None:
                result["quotaUntil"] = until.astimezone().isoformat(
                    timespec="seconds")
            return result

    # Free-model daily counter: resets at 00:00 UTC.
    free = data.get("free_model_daily_requests")
    if isinstance(free, dict):
        try:
            remaining = int(free.get("remaining"))
            limit = int(free.get("limit") or 0)
            used = int(free.get("used") or 0)
        except (TypeError, ValueError):
            remaining = limit = used = -1
        if limit > 0:
            result["freeRemaining"] = remaining
            result["freeLimit"] = limit
            result["freeUsed"] = used
        if limit > 0 and remaining <= 0:
            result.update({"status": "quota_exhausted", "gate": "free_daily",
                           "quotaUntil": _next_reset("daily", now)})
            return result
    return result


def _probe_models(pcfg: dict[str, Any], key: str,
                  timeout: float = 30.0) -> dict[str, Any]:
    """Validate a key with ``GET {base}/models`` (no chat request spent).

    A 200 proves the key exists and authenticates; 401/403 means it is really
    rejected. This does **not** reveal quota — callers only fall back to a
    chat probe when they need the quota verdict.
    """
    base = str(pcfg.get("baseUrl") or "").rstrip("/")
    if not base:
        return {"status": "unknown", "httpStatus": None,
                "error": "no baseUrl"}
    request = urllib.request.Request(
        f"{base}/models", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(64)
            return {"status": "active", "httpStatus": response.status}
    except urllib.error.HTTPError as exc:
        text = exc.read(600).decode("utf-8", "replace")
        status = "expired" if exc.code in (401, 403) else "error"
        return {"status": status, "httpStatus": exc.code, "error": text[:240]}
    except Exception as exc:  # noqa: BLE001 - a probe never raises
        return {"status": "error", "httpStatus": None,
                "error": f"{type(exc).__name__}: {exc}"[:240]}


def _quota_probe_needed(meta: Optional[dict[str, Any]],
                        quota_known: bool = True) -> bool:
    """Whether a key needs a (paid) chat probe to learn its quota verdict.

    Skip it only when the recorded verdict is fresh and still actionable: a
    recently-checked ``active`` key, or a ``quota_exhausted`` key whose reset
    is still in the future. Unknown or stale keys get a real chat probe, as
    does an exhausted key whose window has passed (it may have recovered).

    ``quota_known`` says whether some probe has actually established this
    key's allowance. ``GET /models`` cannot — it answers 200 at 100% used — so
    a fresh ``active`` from it is not evidence of quota and must not skip the
    probe; pass False unless a live usage reading already covers the key.
    """
    if not isinstance(meta, dict):
        return True
    status = str(meta.get("status") or "")
    if status not in ("active", "quota_exhausted"):
        return True
    checked = _parse_dt(meta.get("lastChecked"))
    if checked is None:
        return True
    now = datetime.now(timezone.utc)
    if (now - checked).total_seconds() > _QUOTA_STALE_S:
        return True
    if status == "active":
        return not quota_known
    until = _parse_dt(meta.get("quotaUntil"))
    if until is not None:
        return until <= now
    refresh = _parse_dt(meta.get("refresh"))
    if refresh is not None:
        return refresh <= now
    return True


def _probe_key(provider: str, pcfg: dict[str, Any], key: str, model: str,
               meta: Optional[dict[str, Any]] = None,
               force_chat: bool = False) -> dict[str, Any]:
    """Classify a key with the cheapest provider-appropriate probe.

    OpenRouter reports everything from ``GET /key``. For other providers the
    key is first validated with ``GET /models``; a chat request (the only way
    to learn quota) is spent only when the recorded verdict is unknown, stale,
    or due to be re-checked — or when ``force_chat`` is set. A recorded live
    usage reading (its named reset trusted past the freshness window) answers
    the quota question for free, so it is preferred over spending a chat
    request.
    """
    if provider == "openrouter":
        result = _probe_openrouter(pcfg, key)
        result["checkedVia"] = "key"
        return result

    seen = _bf()._probe_models(pcfg, key)
    seen["checkedVia"] = "models"
    if seen["status"] != "active":
        return seen
    # ``GET /models`` just proved the key authenticates, but it cannot report
    # allowance. Prefer the recorded usage verdict — trusting a named reset past
    # its freshness window — so a dry key is not re-probed and ``check`` agrees
    # with rotation on the key's state.
    live = _bf()._usage_reading(provider, key, allow_reset=True)
    if live is not None:
        return _bf()._usage_verdict(live, seen)
    if force_chat or _quota_probe_needed(meta, quota_known=False):
        chat = _bf()._probe_chat(provider, pcfg, key, model)
        chat["checkedVia"] = "chat"
        return chat

    # The key authenticates and the recorded quota verdict is still fresh.
    # Reuse it rather than spending a chat request.
    seen["chatSkipped"] = True
    seen["status"] = str(meta.get("status") or "active")
    seen["httpStatus"] = 200
    for field in ("quotaUntil", "gate"):
        if meta.get(field):
            seen[field] = meta[field]
    return seen


def check_keys(provider: Optional[str] = None,
               model: Optional[str] = None,
               force_chat: bool = False) -> dict[str, Any]:
    """Probe a provider's keys and refresh its ``keysgeneral`` metadata.

    Each key is classified ``active`` / ``quota_exhausted`` / ``expired``.
    Entries gain ``lastChecked``, ``status``, ``httpStatus`` and (when known)
    ``quotaUntil``; ``expired`` becomes true only for a genuinely rejected
    key. ``refresh`` is stored as an ISO-8601 next occurrence (a ``fri-1208``
    shorthand or an already-ISO value is rolled forward), and the obsolete
    ``refreshRaw`` copy is removed. OpenRouter keys are checked via
    ``GET /api/v1/key`` so ``quotaUntil`` is the real reset (next UTC midnight
    for the free daily counter, or the budget's ``resets_at``).

    Other providers are validated with ``GET /models``; a chat probe (which is
    the only way to learn quota) is spent only for keys whose recorded verdict
    is unknown, stale, or due for re-checking, or when ``force_chat`` is set.
    ``GET /models`` cannot report allowance, so a fresh live usage reading is
    preferred over spending that chat request, and a fresh ``active`` on its
    own no longer counts as a quota verdict.
    """
    providers = _bf()._providers()
    if provider:
        names = [provider]
    else:
        names = [n for n in providers
                 if isinstance(providers.get(n), dict)
                 and providers[n].get("keysgeneral")]
    report: dict[str, Any] = {}
    for name in names:
        pcfg = providers.get(name)
        if not isinstance(pcfg, dict):
            report[name] = {"error": "unknown provider"}
            continue
        probe_model = model or pcfg.get("model") or _CHECK_MODEL.get(name, "")
        if not probe_model and name != "openrouter":
            report[name] = {"error": "no probe model; pass --model"}
            continue
        now = _now_iso()

        cfg = _bf()._read_json(_bf().secrets_path())
        entry = cfg.get("providers", {}).get(name)
        meta = entry.get("keysgeneral") if isinstance(entry, dict) else None
        meta = meta if isinstance(meta, list) else []
        for item in meta:
            if not isinstance(item, dict):
                continue
            raw = item.get("refresh")
            item.pop("refreshRaw", None)
            iso = _normalize_refresh(raw)
            if iso:
                item["refresh"] = iso
        by_key = {str(item.get("apiKey") or item.get("key") or ""): item
                  for item in meta if isinstance(item, dict)}

        results: list[tuple[str, dict[str, Any]]] = []
        for key in _bf()._provider_keys(name, pcfg):
            res = _bf()._probe_key(name, pcfg, key, probe_model,
                             meta=by_key.get(key), force_chat=force_chat)
            res["lastSeen"] = now
            if res.get("checkedVia") in ("chat", "key"):
                res["lastChecked"] = now
            res["keyEnd"] = key[-6:]
            results.append((key, res))

        if isinstance(entry, dict):
            if isinstance(meta, list):
                for key, res in results:
                    item = by_key.get(key)
                    if item is None:
                        continue
                    item["lastSeen"] = res["lastSeen"]
                    if res.get("chatSkipped"):
                        # /models validated existence; the quota verdict is a
                        # fresh cached value, so leave lastChecked/status as-is.
                        continue
                    if res["status"] in ("unknown", "error") and str(
                            item.get("status") or "") in (
                                "active", "quota_exhausted", "expired"):
                        # An inconclusive probe (a network blip) must not erase a
                        # definitive verdict recorded earlier.
                        continue
                    if res.get("lastChecked"):
                        item["lastChecked"] = res["lastChecked"]
                    item["status"] = res["status"]
                    if res.get("httpStatus") is not None:
                        item["httpStatus"] = res["httpStatus"]
                    item["expired"] = res["status"] == "expired"
                    if res.get("quotaUntil"):
                        item["quotaUntil"] = res["quotaUntil"]
                    else:
                        item.pop("quotaUntil", None)
                    if res.get("gate"):
                        item["gate"] = res["gate"]
                    else:
                        item.pop("gate", None)
                    for field in ("freeRemaining", "freeLimit", "freeUsed"):
                        if res.get(field) is not None:
                            item[field] = res[field]
                        else:
                            item.pop(field, None)
                _bf()._write_json(_bf().secrets_path(), cfg, private=True)
        report[name] = {"model": probe_model, "lastChecked": now,
                        "keys": results}
    return report


def _probe_chat(provider: str, pcfg: dict[str, Any], key: str, model: str,
                timeout: float = 45.0) -> dict[str, Any]:
    """One minimal chat call to classify a key.

    ``active`` (200), ``quota_exhausted`` (402/429 — valid key, no free
    allowance) or ``expired`` (401/403 — key rejected).
    """
    base = str(pcfg.get("baseUrl") or "").rstrip("/")
    if not base or not model:
        return {"status": "unknown", "httpStatus": None,
                "error": "no baseUrl or probe model"}
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
    }).encode()
    request = urllib.request.Request(
        f"{base}/chat/completions", data=payload, method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(64)
            return {"status": "active", "httpStatus": response.status}
    except urllib.error.HTTPError as exc:
        text = exc.read(600).decode("utf-8", "replace")
        if exc.code in (401, 403):
            status = "expired"
        elif exc.code in (402, 429):
            status = "quota_exhausted"
        else:
            status = "error"
        result: dict[str, Any] = {"status": status, "httpStatus": exc.code,
                                  "error": text[:240]}
        reset = re.search(r"comes back on ([^.]+)\.", text)
        if reset:
            until = _parse_dt(reset.group(1))
            if until is not None:
                result["quotaUntil"] = until.astimezone().isoformat(
                    timespec="seconds")
        return result
    except Exception as exc:  # noqa: BLE001 - a probe never raises
        return {"status": "error", "httpStatus": None,
                "error": f"{type(exc).__name__}: {exc}"[:240]}


# ---------------------------------------------------------------------------
# Manual rotation
# ---------------------------------------------------------------------------
def _key_is_currently_blocked(meta: Optional[dict[str, Any]]) -> bool:
    """Whether cached metadata says a key is still inside a quota window."""
    if not isinstance(meta, dict):
        return False
    if str(meta.get("status") or "") != "quota_exhausted":
        return False
    now = datetime.now(timezone.utc)
    until = _parse_dt(meta.get("quotaUntil"))
    if until is not None:
        return until > now
    refresh = _parse_dt(meta.get("refresh"))
    checked = _parse_dt(meta.get("lastChecked"))
    if refresh is None or checked is None:
        return False
    if (now - checked).total_seconds() > _QUOTA_STALE_S:
        return False
    return refresh > now


def rotate_keys(provider: str, *, brain: Optional[str] = None,
                key: Optional[str] = None, advance: bool = False,
                probe: bool = True, dry_run: bool = False,
                model: Optional[str] = None) -> dict[str, Any]:
    """Manually rotate a provider's key pool and persist the new lead.

    By default the pool is walked in order and the first currently-usable key
    is promoted. Cached quota metadata is reused, so a fresh ``active`` key or
    an exhausted key still inside its window costs no chat request; only an
    unknown/stale key is probed. ``advance`` promotes the key after the current
    lead, and ``key`` pins an exact key (full value, last six characters, or
    the ``keysgeneral`` email). The promoted key becomes ``apiKey`` /
    ``apiKeys[0]`` and any cooldowns for it are cleared.
    """
    providers = _bf()._providers()
    pcfg = providers.get(provider)
    if not isinstance(pcfg, dict):
        raise ValueError(f"unknown provider {provider!r}")
    pool = _bf()._provider_keys(provider, pcfg)
    if not pool:
        raise ValueError(f"no keys known for provider {provider!r}")
    meta = _bf()._keysgeneral_meta(provider)

    def resolve(selector: str) -> str:
        sel = str(selector).strip()
        matches = [k for k in pool if k == sel or k.endswith(sel)]
        if not matches:
            needle = sel.lower()
            matches = [k for k, m in meta.items()
                       if str((m or {}).get("email") or "").lower() == needle
                       and k in pool]
        if len(matches) != 1:
            raise ValueError(
                f"key {selector!r} matched {len(matches)} keys in {provider}")
        return matches[0]

    probe_model = model or pcfg.get("model") or _CHECK_MODEL.get(provider, "")
    checks: list[tuple[str, dict[str, Any]]] = []
    chosen: Optional[str] = None

    if key:
        chosen = resolve(key)
        reordered = [chosen] + [k for k in pool if k != chosen]
    elif advance:
        reordered = pool[1:] + pool[:1]
        chosen = reordered[0]
    else:
        usable = False
        for candidate in pool:
            if not probe:
                if _key_is_currently_blocked(meta.get(candidate)):
                    checks.append((candidate, {"status": "quota_exhausted",
                                               "cached": True}))
                    continue
                chosen = candidate
                usable = True
                checks.append((candidate, {"status": "cached",
                                           "cached": True}))
                break
            if not probe_model:
                raise ValueError(
                    f"no probe model for {provider}; pass --model or --no-probe")
            res = _bf()._probe_key(provider, pcfg, candidate, probe_model,
                             meta=meta.get(candidate))
            checks.append((candidate, res))
            if res.get("status") == "active":
                chosen = candidate
                usable = True
                break
        if chosen is None:
            chosen = pool[0]
            checks.append((pool[0], {"status": "none-usable",
                                     "error": "no key probed active; "
                                              "keeping current lead"}))
        if usable:
            reordered = [chosen] + [k for k in pool if k != chosen]
        else:
            reordered = pool

    changed: dict[str, Any] = {}
    affected: list[str] = []
    if not dry_run:
        if provider == "opencode":
            cand = next((c for c in _bf().chain("code")
                         if c.provider == provider and c.api_key == chosen), None)
            if cand is not None:
                changed = _bf().persist_active("code", cand)
        else:
            changed = {"secrets": str(_bf()._merge_secrets(
                provider, reordered, primary=chosen,
                base_url=str(pcfg.get("baseUrl") or "")))}
        targets = [brain] if brain else list(_bf().BRAIN_NAMES)
        for name in targets:
            try:
                candidates = _bf().chain(name)
            except Exception:  # noqa: BLE001
                continue
            hit = False
            for cand in candidates:
                if cand.provider == provider and cand.api_key == chosen:
                    _bf().report_success(name, cand)
                    hit = True
            if hit:
                affected.append(name)

    return {
        "provider": provider,
        "chosen": chosen,
        "chosenEnd": chosen[-6:],
        "order": reordered,
        "orderEnds": [k[-6:] for k in reordered],
        "checks": checks,
        "brains": affected,
        "changed": changed,
        "dryRun": dry_run,
    }


# ---------------------------------------------------------------------------
# Writing config (used by `freeda brain`)
# ---------------------------------------------------------------------------
def save_chain(brain: str, entries: list[dict[str, Any]]) -> Path:
    """Replace ``brain``'s _bf().chain in ``~/.freeda/config.json``.

    The other brains are materialised from the effective file block first, so
    setting one brain never shadows a _bf().chain that only the repo file defines.
    """
    if brain not in _bf().BRAIN_NAMES:
        raise ValueError(f"unknown brain {brain!r}; choose from {_bf().BRAIN_NAMES}")
    cfg = _bf()._read_json(_bf()._user_config())
    brains = _bf()._file_brains()
    entry = dict(brains.get(brain) or {})
    entry["chain"] = entries
    brains[brain] = entry
    cfg["brains"] = brains
    _bf()._write_json(_bf()._user_config(), cfg)
    return _bf()._user_config()


def set_head(brain: str, provider: str, model: Optional[str] = None,
             api_key: Optional[str] = None, base_url: Optional[str] = None) -> Path:
    """Set (or replace) a brain's primary candidate, keeping the rest."""
    head: dict[str, Any] = {"provider": provider}
    if model:
        head["model"] = model
    if api_key:
        head["apiKey"] = api_key
    if base_url:
        head["baseUrl"] = base_url
    existing = [c for c in _bf()._file_brains().get(brain, {}).get("chain", [])
                if isinstance(c, dict)]
    rest = [c for c in existing if str(c.get("provider")) != provider]
    return save_chain(brain, [head, *rest])


def remove_provider(brain: str, provider: str) -> Path:
    """Drop a provider from a brain's _bf().chain."""
    existing = [c for c in _bf()._file_brains().get(brain, {}).get("chain", [])
                if isinstance(c, dict) and str(c.get("provider")) != provider]
    return save_chain(brain, existing)


def set_provider_keys(provider: str, keys: list[str]) -> Path:
    """Write a provider's key pool into the git-ignored secrets file."""
    keys = [k.strip() for k in keys if k and k.strip()]
    if not provider:
        raise ValueError("a provider name is required")
    if not keys:
        raise ValueError("at least one key is required")
    path = _bf().secrets_path()
    cfg = _bf()._read_json(path)
    providers = cfg.setdefault("providers", {})
    entry = providers.get(provider)
    if not isinstance(entry, dict):
        entry = {}
        providers[provider] = entry
    entry["apiKeys"] = keys
    entry["apiKey"] = keys[0]
    _bf()._write_json(path, cfg, private=True)
    return path

