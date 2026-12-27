"""Usage tracking, persistence and import for the brain registry.

Extracted from ``brains`` — token budgets, writing the active candidate
back to config, importing key pools and the usage-quota probing internals."""
from __future__ import annotations

import hashlib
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
    """The brains facade, lazily — constants, _bf().Candidate and sibling-leaf names
    resolve through it."""
    import sys
    return sys.modules.get("freeda_app.runtime.brains") or __import__("freeda_app.runtime.brains", fromlist=["x"])

# ---------------------------------------------------------------------------
# Usage / token-limit detection
# ---------------------------------------------------------------------------
def daily_budget(provider: str) -> int:
    pcfg = _bf()._providers().get(provider)
    if not isinstance(pcfg, dict):
        return 0
    raw = pcfg.get("dailyTokenBudget") or pcfg.get("daily_token_budget")
    try:
        return int(raw) if raw else 0
    except (TypeError, ValueError):
        return 0


def _today_tokens(provider: str, model: str) -> int:
    """Today's recorded tokens for a provider/model, from usage.jsonl."""
    path = _bf()._usage_path()
    if not path.is_file():
        return 0
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    total = 0
    probe = f"/{provider}/"
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return 0
    for line in lines[-2000:]:
        try:
            rec = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        if float(rec.get("timestamp", 0) or 0) < midnight:
            continue
        rec_prov = str(rec.get("provider") or "").lower()
        rec_model = str(rec.get("model") or "").lower()
        if provider.lower() in rec_prov or model.lower() in rec_model or probe in rec_model:
            total += int(rec.get("total_tokens", 0) or 0)
    return total


def limit_reached(cand: _bf().Candidate) -> bool:
    """Whether a candidate's provider has used its configured daily budget."""
    budget = daily_budget(cand.provider)
    if budget <= 0:
        return False
    return _today_tokens(cand.provider, cand.model) >= budget


# ---------------------------------------------------------------------------
# Persisting the active candidate ("update the json config values")
# ---------------------------------------------------------------------------
def _merge_secrets(provider: str, keys: list[str], *, primary: str = "",
                   base_url: str = "", extra: Optional[dict[str, Any]] = None) -> Path:
    """Upsert a provider's key pool into the git-ignored secrets file.

    The preferred key (``primary``) leads; existing keys are preserved so
    rotation never drops one. Other fields are only filled when missing.
    """
    path = _bf().secrets_path()
    cfg = _bf()._read_json(path)
    providers = cfg.setdefault("providers", {})
    entry = providers.get(provider)
    if not isinstance(entry, dict):
        entry = {}
        providers[provider] = entry
    pool = [str(k) for k in (entry.get("apiKeys") or []) if k]
    lead = str(primary or (keys[0] if keys else "")).strip()
    ordered: list[str] = []
    for k in ([lead] if lead else []) + [str(x) for x in keys] + pool:
        k = str(k).strip()
        if k and k not in ordered:
            ordered.append(k)
    if ordered:
        entry["apiKeys"] = ordered
        entry["apiKey"] = ordered[0]
    if base_url:
        entry.setdefault("baseUrl", base_url)
    for k, v in (extra or {}).items():
        if k not in ("apiKey", "apiKeys", "baseUrl"):
            entry.setdefault(k, v)
    _bf()._write_json(path, cfg, private=True)
    return path


def _write_opencode(cand: _bf().Candidate) -> tuple[Path, str, bool]:
    """Point ``opencode.json`` at ``cand``'s key and model; skip a no-op write.

    Returns the path, the ``provider/model`` id, and whether the file changed.
    """
    path = _bf()._opencode_path()
    cfg = _bf()._read_json(path)
    provs = cfg.setdefault("provider", {})
    entry = provs.setdefault(cand.provider, {})
    if not isinstance(entry, dict):
        entry = {}
        provs[cand.provider] = entry
    opts = entry.setdefault("options", {})
    if not isinstance(opts, dict):
        opts = {}
        entry["options"] = opts
    model = cand.model if cand.model.startswith(f"{cand.provider}/") \
        else f"{cand.provider}/{cand.model}"
    stale = (bool(cand.api_key) and opts.get("apiKey") != cand.api_key) \
        or cfg.get("model") != model
    if stale:
        if cand.api_key:
            opts["apiKey"] = cand.api_key
        cfg["model"] = model
        _bf()._write_json(path, cfg)
    return path, model, stale


def sync_opencode(cand: _bf().Candidate) -> bool:
    """Make ``opencode.json`` run ``cand`` before a code-brain attempt.

    ``opencode run`` takes the model from ``--model`` but the key from
    ``opencode.json``, so the key must be written before each attempt for the
    label Freeda shows to match the key OpenCode uses. Unlike
    :func:`persist_active` it leaves ``FREEDA_OPENCODE_MODEL`` alone, so the
    _bf().chain (not a pinned env var) keeps deciding the next model.
    """
    return _write_opencode(cand)[2]


def persist_active(brain: str, cand: _bf().Candidate) -> dict[str, Any]:
    """Write the newly-active candidate back to the secrets / opencode config.

    base and think read their keys from ``freeda.secrets.json``, so the winner
    (and its key order) is recorded there. The code brain runs through OpenCode,
    so its active provider key and model go into ``opencode.json`` instead.
    """
    changed: dict[str, Any] = {}
    if brain == "code" or cand.provider == "opencode":
        path, model, _ = _write_opencode(cand)
        os.environ["FREEDA_OPENCODE_MODEL"] = model
        changed = {"opencode": str(path), "model": model}
    else:
        path = _merge_secrets(cand.provider, [cand.api_key],
                              primary=cand.api_key, base_url=cand.base_url)
        changed = {"secrets": str(path), "apiKey": cand.api_key[:12] + "..."}
    return changed


# ---------------------------------------------------------------------------
# Importing OpenCode's key pools ("free opencode.json")
# ---------------------------------------------------------------------------
def import_opencode() -> dict[str, Any]:
    """Move OpenCode's ``ApiKeys`` pools into pyclaw.json and strip them.

    OpenCode only needs one active key per provider; Freeda owns the pool.
    """
    path = _bf()._opencode_path()
    cfg = _bf()._read_json(path)
    provs = cfg.get("provider", {})
    imported: dict[str, list[str]] = {}
    stripped = False
    if isinstance(provs, dict):
        for name, entry in provs.items():
            opts = entry.get("options") if isinstance(entry, dict) else None
            if not isinstance(opts, dict):
                continue
            pool = _bf()._opencode_key_pool(opts.get("ApiKeys"))
            if not pool:
                continue
            imported[name] = pool
            opts.pop("ApiKeys", None)
            opts["apiKey"] = pool[0]
            stripped = True

    if imported:
        for name, keys in imported.items():
            _merge_secrets(name, keys, primary=keys[0])

    if stripped:
        _bf()._write_json(path, cfg)

    return {
        "opencode": str(path),
        "secrets": str(_bf().secrets_path()),
        "imported": {name: len(keys) for name, keys in imported.items()},
    }


def import_pyclaw() -> dict[str, Any]:
    """Copy pyclaw.json's provider keys into the git-ignored secrets file."""
    imported: dict[str, int] = {}
    for name, pcfg in _bf()._pyclaw_providers().items():
        if not isinstance(pcfg, dict):
            continue
        primary = str(pcfg.get("apiKey") or "").strip()
        keys: list[str] = []
        for k in [primary, *(pcfg.get("apiKeys") or [])]:
            k = str(k).strip()
            if k and k not in keys:
                keys.append(k)
        if not keys:
            continue
        extra = {k: v for k, v in pcfg.items()
                 if k in ("dailyTokenBudget", "daily_token_budget", "model")}
        _merge_secrets(name, keys, primary=primary,
                       base_url=str(pcfg.get("baseUrl") or ""), extra=extra)
        imported[name] = len(keys)
    return {"secrets": str(_bf().secrets_path()), "imported": imported}


def provider_keys(provider: str) -> list[str]:
    """The key pool Freeda knows for a provider (secrets + pyclaw + opencode + env)."""
    pcfg = _bf()._providers().get(provider)
    return _bf()._provider_keys(provider, pcfg if isinstance(pcfg, dict) else {})


def _keysgeneral_meta(provider: str) -> dict[str, dict[str, Any]]:
    """Map each key in a provider's ``keysgeneral`` note to its metadata."""
    pcfg = _bf()._providers().get(provider)
    if not isinstance(pcfg, dict):
        return {}
    meta = pcfg.get("keysgeneral")
    if not isinstance(meta, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for item in meta:
        if not isinstance(item, dict):
            continue
        key = str(item.get("apiKey") or item.get("key") or "").strip()
        if key:
            out[key] = item
    return out


def quota_blocked(cand: _bf().Candidate) -> bool:
    """Whether a candidate's key is recorded as quota-exhausted and not reset.

    A 429 is not proof a key is still dead — a free allowance returns on its
    own — so block only while the recorded window is genuinely in the future.
    The provider's own ``quotaUntil`` is trusted first. Failing that, use
    ``refresh`` but only while ``lastChecked`` is recent, so stale metadata
    never wedges a recovered key out of rotation.

    A ``keysgeneral`` verdict is only as good as the probe behind it, and
    TokenHarbor's cheap ``GET /models`` probe succeeds at 100% used, so its
    keys are recorded ``active`` while dry. Consult the live usage reading as
    well; see :func:`_live_usage_blocked`.
    """
    return _recorded_quota_blocked(cand) or _live_usage_blocked(cand)


def _recorded_quota_blocked(cand: _bf().Candidate) -> bool:
    """Whether ``keysgeneral`` records the key dry inside an open window."""
    meta = _bf()._keysgeneral_meta(cand.provider).get(cand.api_key)
    if not meta or str(meta.get("status") or "") != "quota_exhausted":
        return False
    if (cand.provider == "tokenharbor" and not cand.model.endswith(":free") and
            str(meta.get("gate") or "") == "free_daily"):
        # The recorded status describes the shared free-model allowance. It is
        # not evidence that this account cannot call its paid model.
        return False
    now = datetime.now(timezone.utc)
    until = _bf()._parse_dt(meta.get("quotaUntil"))
    if until is not None:
        return until > now
    refresh = _bf()._parse_dt(meta.get("refresh"))
    if refresh is None:
        return False
    checked = _bf()._parse_dt(meta.get("lastChecked"))
    if checked is None or (now - checked).total_seconds() > _bf()._QUOTA_STALE_S:
        return False
    return refresh > now


def _usage_ident(provider: str, key: str) -> str:
    """``provider:keyhash`` — the id ``freeda brain`` usage readings use."""
    return f"{provider}:{hashlib.sha1(key.encode('utf-8')).hexdigest()[:10]}"


def _usage_used_pct(reading: dict[str, Any]) -> Optional[float]:
    """How much of a key's allowance a reading shows used, across shapes.

    TokenHarbor stores ``used_pct`` directly. OpenRouter stores its free daily
    counter as ``free_used`` / ``free_limit`` and a credit budget as
    ``usd_used`` / ``usd_limit``; both become a percentage here so one rotation
    filter understands every provider ``freeda brain`` reads. None when the
    reading carries no usable allowance.
    """
    try:
        return float(reading.get("used_pct"))
    except (TypeError, ValueError):
        pass
    for used_key, limit_key in (("free_used", "free_limit"),
                                ("usd_used", "usd_limit")):
        try:
            limit = float(reading.get(limit_key) or 0)
            if limit > 0:
                return 100.0 * float(reading.get(used_key) or 0) / limit
        except (TypeError, ValueError):
            continue
    return None


def _usage_reset_at(reading: dict[str, Any],
                    now: Optional[float] = None) -> float:
    """Epoch a reading's allowance returns, or 0.0 when it names none.

    Uses an explicit ``resets`` when present. OpenRouter's free-model counter
    resets at 00:00 UTC daily and the reading only carries the time it was
    taken (``at``), so the next UTC midnight after that is the reset. A reset
    in the past means the window rolled over and the key is usable again.
    """
    try:
        resets = float(reading.get("resets") or 0)
    except (TypeError, ValueError):
        resets = 0.0
    if resets > 0:
        return resets
    if not reading.get("free_limit"):
        return 0.0
    try:
        at = float(reading.get("at") or 0)
    except (TypeError, ValueError):
        return 0.0
    if at <= 0:
        return 0.0
    moment = datetime.fromtimestamp(at, timezone.utc)
    midnight = moment.replace(hour=0, minute=0, second=0,
                              microsecond=0) + timedelta(days=1)
    return midnight.timestamp()


def _usage_reading(provider: str, key: str,
                   *, allow_reset: bool = False) -> Optional[dict[str, Any]]:
    """The cached live usage reading for a key, or None.

    ``freeda brain`` usage readings spend one real request per key and cache
    the verdict in ``~/.freeda/brain-usage-cache.json``: TokenHarbor's
    ``x-th-free-used-pct`` / ``x-th-free-resets``, OpenRouter's ``GET /key``
    free-model counter. A TokenHarbor key's quota is only ever learned this way:
    :func:`check_keys` validates a key with ``GET /models``, which answers 200
    even at 100% used, so this reading (not that probe) tells a dry key from a
    live one.

    Only fresh readings are returned by default, so a recovered key is never
    wedged out. With ``allow_reset`` a stale reading is still returned while the
    reset it names is in the future: a dry key must stay out of rotation for its
    whole reset window (TokenHarbor's is days), not just ``_bf()._QUOTA_STALE_S``.
    """
    reading = _bf()._read_json(_bf()._usage_cache_path()).get(_usage_ident(provider, key))
    if not isinstance(reading, dict):
        return None
    try:
        at = float(reading.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    if at and time.time() - at <= _bf()._QUOTA_STALE_S:
        return reading
    if not allow_reset:
        return None
    return reading if _usage_reset_at(reading) > time.time() else None


def _usage_exhausted(reading: dict[str, Any],
                     now: Optional[float] = None,
                     threshold: float = 100.0) -> bool:
    """Whether a usage reading says the key's allowance is spent.

    Understands every shape ``freeda brain`` writes: TokenHarbor's ``used_pct``,
    OpenRouter's free daily counter (``free_used`` / ``free_limit``) and credit
    budget (``usd_used`` / ``usd_limit``). A named reset is authoritative;
    without one the reading itself is all we have, so trust it (it is re-read on
    the next usage run).
    """
    now = time.time() if now is None else now
    used_pct = _usage_used_pct(reading)
    if used_pct is None or used_pct < threshold:
        return False
    resets = _usage_reset_at(reading, now)
    return resets > now if resets else True


def _live_usage_blocked(cand: _bf().Candidate) -> bool:
    """Whether the cached live usage reading says this key is dry.

    A reading whose named reset is still ahead keeps blocking past the freshness
    window, so rotation does not retry a key it already knows is dry.
    """
    if cand.provider == "tokenharbor" and not cand.model.endswith(":free"):
        # TokenHarbor's free allowance does not gate a paid model. A paid-route
        # balance/budget gate is handled by recorded provider metadata/errors.
        return False
    reading = _bf()._usage_reading(cand.provider, cand.api_key, allow_reset=True)
    threshold = (_bf().TOKENHARBOR_FREE_SWITCH_PCT
                 if cand.provider == "tokenharbor" else 100.0)
    return reading is not None and _usage_exhausted(reading, threshold=threshold)


def _usage_rank(cand: _bf().Candidate) -> tuple[int, float]:
    """Sort key for a candidate with quota left: known-lowest first, unknown last.

    A recorded percentage orders keys by how much headroom they have, so the
    first attempt is the key most likely to answer. Readings that carry no
    percentage (an unlimited key) sort after every known one and keep their
    _bf().chain order (``sorted`` is stable).
    """
    reading = _bf()._usage_reading(cand.provider, cand.api_key)
    if reading is None:
        return (1, 0.0)
    used_pct = _usage_used_pct(reading)
    return (1, 0.0) if used_pct is None else (0, used_pct)


def _record_usage_reset(cand: _bf().Candidate, resets: float) -> None:
    """Remember a live quota block so the next rotation skips the key unprobed.

    A 429 that names its reset is the same fact ``freeda brain`` learns from a
    usage reading. Recording it means the pool teaches itself from a real
    failure, so a fresh ``freeda brain`` run is not needed before rotation skips
    a key it already knows is dry.
    """
    path = _bf()._usage_cache_path()
    cache = _bf()._read_json(path)
    ident = _usage_ident(cand.provider, cand.api_key)
    previous = cache.get(ident)
    reading = dict(previous) if isinstance(previous, dict) else {}
    reading.update({"used_pct": 100.0, "resets": float(resets), "at": time.time()})
    cache[ident] = reading
    try:
        _bf()._write_json(path, cache)
    except OSError:
        pass


#: Turn-time usage refresh: re-probe a key only when its reading is older than
#: this many seconds, so a burst of turns pays for one refresh, not one each.
_USAGE_REFRESH_S = 300.0
_TOKENHARBOR_NEAR_SWITCH_REFRESH_PCT = 95.0


def _usage_refresh_enabled() -> bool:
    """Whether a turn may refresh the usage cache (``FREEDA_USAGE_REFRESH=0`` off)."""
    value = str(os.environ.get("FREEDA_USAGE_REFRESH", "1")).strip().lower()
    return value not in {"0", "false", "no", "off"}


def _usage_probe_module() -> Any:
    """The CLI's usage reader (``freeda-cli/freeda_cli_usage.py``), or None.

    Loaded lazily and additively: a turn has the workspace root on ``sys.path``
    but not ``freeda-cli`` beside it, so that directory is added here rather
    than making ``brains`` depend on the CLI at import time.
    """
    import importlib
    import sys
    try:
        return importlib.import_module("freeda_cli_usage")
    except Exception:  # noqa: BLE001 - fall back to the sibling directory
        pass
    cli = Path(__file__).resolve().parent / "freeda-cli"
    if (cli / "freeda_cli_usage.py").is_file() and str(cli) not in sys.path:
        sys.path.insert(0, str(cli))
    try:
        return importlib.import_module("freeda_cli_usage")
    except Exception:  # noqa: BLE001 - a missing reader is not an error
        return None


def refresh_usage(cands: Iterable[_bf().Candidate],
                  *, max_age: float = _USAGE_REFRESH_S) -> int:
    """Re-probe stale usage readings so a turn starts from live figures.

    ``freeda brain`` is otherwise the only thing that writes the usage cache, so
    a turn can begin with a snapshot hours old. This spends the same cheap
    probes the CLI does -- one ``GET /key`` per OpenRouter key, one 1-token
    ``:free`` call per TokenHarbor key -- but only for keys whose reading is
    older than ``max_age``, and at most once per key, so consecutive turns reuse
    a single refresh.

    Best-effort by design: returns how many keys looked stale, and 0 when
    nothing needed refreshing or the reader is unavailable. A stale figure is
    better than a failed turn, so it never raises.
    """
    if not _bf()._usage_refresh_enabled():
        return 0
    now = time.time()
    cache = _bf()._read_json(_bf()._usage_cache_path())

    pool = list(cands)
    if any(c.provider == "tokenharbor" and c.model in
           (_bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL,
            _bf().TOKENHARBOR_DEEPSEEK_PAID_MODEL) for c in pool):
        pool.extend(_bf().tokenharbor_usage_candidates())
    unique: dict[str, _bf().Candidate] = {}
    for cand in pool:
        ident = _usage_ident(cand.provider, cand.api_key)
        if ident not in unique or cand.model == _bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL:
            unique[ident] = cand
    pool = list(unique.values())
    force: list[_bf().Candidate] = []
    stale: list[_bf().Candidate] = []
    for cand in pool:
        reading = cache.get(_usage_ident(cand.provider, cand.api_key))
        if (cand.provider == "tokenharbor" and
                cand.model == _bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL and
                isinstance(reading, dict) and
                (reading.get("error") or
                 (_usage_used_pct(reading) or 0.0) >=
                 _TOKENHARBOR_NEAR_SWITCH_REFRESH_PCT)):
            # Retry failed readings and re-read near the switch point even
            # inside the normal cache window, so a key can re-open promptly.
            force.append(cand)
            continue
        try:
            age = (now - float(reading.get("at") or 0)
                   if isinstance(reading, dict) else float("inf"))
        except (TypeError, ValueError):
            age = float("inf")
        if age > max_age:
            stale.append(cand)
    if not stale and not force:
        return 0
    reader = _bf()._usage_probe_module()
    if reader is None:
        return 0
    try:
        if force:
            reader.fetch_all(force, refresh=True)
        if stale:
            reader.fetch_all(stale, refresh=False)
    except Exception:  # noqa: BLE001 - a refresh never breaks a turn
        return 0
    return len(stale) + len(force)


def _iso_from_epoch(epoch: Any) -> str:
    """An epoch second as aware ISO-8601, or "" when unusable."""
    try:
        value = float(epoch or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")


def _usage_verdict(reading: dict[str, Any],
                   seen: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Turn a live usage reading into a ``keysgeneral`` verdict.

    Mirrors what :func:`_bf()._probe_chat` reports for the same key, so recording it
    keeps ``freeda check`` as honest as the usage command, without spending a
    second request to learn what the reading already says.
    """
    result = dict(seen or {})
    result["checkedVia"] = "usage"
    result["lastChecked"] = _bf()._now_iso()
    if result.get("httpStatus") is None:
        result["httpStatus"] = 200
    if _usage_exhausted(reading):
        result["status"] = "quota_exhausted"
        result["gate"] = "free_daily"
        result["error"] = "free allowance used up (live usage reading)"
        until = _iso_from_epoch(reading.get("resets"))
        if until:
            result["quotaUntil"] = until
    else:
        result["status"] = "active"
        result.pop("quotaUntil", None)
        result.pop("gate", None)
    return result



