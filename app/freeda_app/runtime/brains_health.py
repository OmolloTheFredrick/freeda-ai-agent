"""Health, cooldowns and rotation ordering for the brain registry.

Extracted from ``brains`` — error classification, candidate state, the
current/next-available rotation logic and _bf().health reporting."""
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
    """The brains facade, lazily — constants, _bf().Candidate and sibling-leaf names
    resolve through it."""
    import sys
    return sys.modules.get("freeda_app.runtime.brains") or __import__("freeda_app.runtime.brains", fromlist=["x"])

# ---------------------------------------------------------------------------
# Health / rotation
# ---------------------------------------------------------------------------
def classify_error(error: Any) -> str:
    """Bucket an error for a rotation decision (mirrors pyclaw's classifier)."""
    if getattr(error, "provider_retryable", None) is False:
        return "local_backend"
    text = str(error or "").lower()

    def has(*words: str) -> bool:
        return any(w in text for w in words)

    if has("revoked", "expired", "disabled", "permanent") and has(
            "401", "403", "key", "account", "unauthorized"):
        return "auth_permanent"
    if has("401", "403", "unauthorized", "invalid api key", "authentication",
           "forbidden", "api key"):
        return "auth_error"
    if has("rate_limit", "rate limit", "too many requests", "429", "quota",
           "throttl", "cooling down", "model_cooldown", "insufficient",
           "credit", "balance", "token limit", "limit reached", "402",
           "exceeded"):
        return "rate_limit"
    # Local runner failures. These arrive without a provider status, so before
    # this check they fell through to "unknown" and ``should_rotate`` promoted
    # the next key — burning the whole pool on a broken stream or a non-zero
    # ``opencode`` exit. Checked after auth/rate limit so a real 401/429 inside
    # the runner's stderr still wins.
    if has("separator is not found", "chunk exceed the limit",
           "chunk is longer than limit", "limitovertunerror",
           "opencode failed", "opencode exited with code",
           "'opencode' cli not found"):
        return "local_backend"
    if has("context_length", "context length", "maximum context", "too long"):
        return "context_overflow"
    if has("500", "502", "503", "504", "server error", "internal error",
           "overloaded", "unavailable"):
        return "server_error"
    if has("timed out", "timeout"):
        return "timeout"
    return "unknown"


#: Text that names an *account-level* free-tier cap rather than a per-key 429.
#: Rotating to another key cannot help: the whole account shares the allowance.
_ACCOUNT_CAP_MARKERS = (
    "free-models-per-day",
    "free models per day",
    "free_daily_limit",
    "free-daily-limit",
    "daily free usage limit",
    "free tier daily limit",
    "add 10 credits to unlock",
    "add credits to unlock",
)


def account_cap_reached(error: Any) -> bool:
    """Whether an error names an account-level free-tier cap.

    A per-key 429 is worth rotating past; an account cap is not, because every
    key on that account is dry at the same moment. OpenRouter's free daily
    counter is the case this exists for: it answers ``free-models-per-day`` plus
    a link to add credits, and walking the key pool just burns one timeout per
    key for a limit no key can lift.
    """
    text = str(error or "").lower()
    return any(marker in text for marker in _ACCOUNT_CAP_MARKERS)


def tokenharbor_deepseek_free_quota_error(cand: _bf().Candidate, error: Any) -> bool:
    """Recognize a free-allowance rejection for the designated DeepSeek route."""
    if (cand.provider != "tokenharbor" or
            cand.model != _bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL):
        return False
    text = str(error or "").lower()
    if account_cap_reached(text):
        return True
    free_markers = ("free allowance", "free quota", "free model", "quota",
                    "free-model", "free tier", "x-th-free-used-pct")
    exhausted_markers = ("exhaust", "used up", "limit", "100%", "quota")
    return (any(marker in text for marker in free_markers) and
            any(marker in text for marker in exhausted_markers))


_MAX_RESET_WAIT_S = 8 * 24 * 3600.0


def reset_at_from_error(error: Any, now: Optional[float] = None) -> Optional[float]:
    """When a rate-limited key comes back, read from the provider's error text.

    Knows TokenHarbor's "comes back on 16 Nov 2026 at 00:00 UTC", OpenRouter's
    ``X-RateLimit-Reset`` (epoch ms or s, echoed in the error body), and
    generic "try again in 30s / 5 minutes" hints. None when absent or stale.
    """
    text = str(error or "")
    now = time.time() if now is None else now
    found: Optional[float] = None
    when = re.search(r"comes back on (\d{1,2} \w{3} \d{4}) at (\d{1,2}:\d{2}) UTC", text)
    if when:
        try:
            found = datetime.strptime(" ".join(when.groups()), "%d %b %Y %H:%M") \
                .replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            found = None
    if found is None:
        stamp = re.search(r"x-ratelimit-reset['\"]?\s*[:=]\s*['\"]?(\d{10,13})", text, re.I)
        if stamp:
            value = float(stamp.group(1))
            found = value / 1000.0 if value > 1e11 else value
    if found is None:
        wait = re.search(r"(?:try again|retry)\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*"
                         r"(s|sec|second|m|min|minute|h|hour)s?\b", text, re.I)
        if wait:
            unit = wait.group(2).lower()[0]
            found = now + float(wait.group(1)) * {"s": 1, "m": 60, "h": 3600}[unit]
    if found is None or found <= now:
        return None
    return min(found, now + _MAX_RESET_WAIT_S)


def should_rotate(category: str) -> bool:
    """Whether this category warrants trying the next candidate."""
    return category not in {"context_overflow", "local_backend"}


def _load_state() -> dict[str, Any]:
    brains = _bf()._read_json(_bf()._state_path()).get("brains", {})
    return brains if isinstance(brains, dict) else {}


def _save_state(brains: dict[str, Any]) -> None:
    cfg = _bf()._read_json(_bf()._state_path())
    cfg["brains"] = brains
    _bf()._write_json(_bf()._state_path(), cfg)


def _is_enabled(brain_state: dict[str, Any], cand_id: str, now: float) -> bool:
    health = brain_state.get(cand_id)
    if not isinstance(health, dict):
        return True
    return float(health.get("until", 0) or 0) <= now


def _quota_ok(cand: _bf().Candidate) -> bool:
    """Whether the candidate's key has quota left (metadata never blocks)."""
    try:
        return not _bf().quota_blocked(cand)
    except Exception:  # noqa: BLE001 - metadata never blocks a turn
        return True


def current(brain: str) -> Optional[_bf().Candidate]:
    """The active candidate: the first one neither cooling down nor dry.

    A key whose recorded quota window is still open is skipped so the model
    reported here is the one a turn should actually use. Falls open to the
    first enabled candidate when every key is dry, and to the _bf().chain head when
    all are cooling, so a turn still runs (and reports) instead of blocking.
    """
    candidates = _bf().chain(brain)
    if not candidates:
        return None
    brain_state = _bf()._load_state().get(brain, {})
    now = time.time()
    for cand in candidates:
        if _is_enabled(brain_state, cand.id, now) and _bf()._quota_ok(cand):
            return cand
    for cand in candidates:
        if _is_enabled(brain_state, cand.id, now):
            return cand
    return candidates[0]


def next_available(brain: str, exclude: Iterable[str] = ()) -> Optional[_bf().Candidate]:
    """The first enabled candidate not in ``exclude`` with quota left.

    Quota-blocked keys are skipped so a rotation never writes an exhausted key
    back as active. Returns None when every remaining key is dry; the caller
    keeps walking its own order and lets the provider decide.
    """
    skip = set(exclude)
    brain_state = _bf()._load_state().get(brain, {})
    now = time.time()
    for cand in _bf().chain(brain):
        if cand.id in skip:
            continue
        if _is_enabled(brain_state, cand.id, now) and _bf()._quota_ok(cand):
            return cand
    return None


def next_recovery(brain: str) -> tuple[str, float]:
    """The blocked candidate that recovers soonest: ``(label, epoch)``.

    Considers both the recorded quota window and a cooldown, so a turn that
    finds every key dry can name when it will have one again instead of
    guessing. ``("", 0.0)`` when nothing points at a future recovery.
    """
    soonest: tuple[str, float] = ("", 0.0)
    now = time.time()
    state = _bf()._load_state().get(brain, {})
    for cand in _bf().chain(brain):
        when = 0.0
        try:
            reading = _bf()._usage_reading(cand.provider, cand.api_key, allow_reset=True)
            if reading is not None and _bf()._usage_exhausted(reading, now):
                when = _bf()._usage_reset_at(reading, now)
        except Exception:  # noqa: BLE001 - a recovery hint never breaks a turn
            when = 0.0
        entry = state.get(cand.id) if isinstance(state, dict) else None
        if isinstance(entry, dict):
            when = max(when, float(entry.get("until", 0) or 0))
        if when > now and (not soonest[1] or when < soonest[1]):
            soonest = (cand.label, when)
    return soonest


def exhausted_message(brain: str) -> str:
    """A turn-blocking message naming when the pool recovers, if it will."""
    label, when = next_recovery(brain)
    if label and when > time.time():
        return (f"Every {brain} key is out of quota or cooling down; {label} "
                f"is ready again "
                f"{time.strftime('%a %d %b %H:%M', time.localtime(when))}")
    return f"Every {brain} key is out of quota or cooling down"


def _rank_blocks(cands: list[_bf().Candidate]) -> list[_bf().Candidate]:
    """Keep the _bf().chain's provider/model order; healthiest key first in each block.

    ``order`` prefers a low-usage key over an unknown one, but only *within* a
    _bf().chain entry. A later entry is a fallback and must not jump ahead of an
    earlier one that still has a healthy key. Without this, adding a second
    provider (e.g. TokenHarbor behind OpenRouter) let its lower-usage keys
    preempt the primary, because the two providers' usage figures are not
    comparable: an OpenRouter ``free_used/50`` and a TokenHarbor 7-day plan
    percentage are different scales.
    """
    blocks: dict[tuple[str, str], list[_bf().Candidate]] = {}
    seq: list[tuple[str, str]] = []
    for cand in cands:
        key = (cand.provider, cand.model)
        if key not in blocks:
            blocks[key] = []
            seq.append(key)
        blocks[key].append(cand)
    out: list[_bf().Candidate] = []
    for key in seq:
        out.extend(sorted(blocks[key], key=_bf()._usage_rank))
    return out


def order(brain: str,
          candidates: Optional[Iterable[_bf().Candidate]] = None) -> list[_bf().Candidate]:
    """The _bf().chain in the order the next turn will try it.

    Cooling candidates are dropped, soonest to recover first when every one of
    them is cooling, then keys whose recorded quota window is still open are
    skipped. The surviving keys keep the _bf().chain's provider/model order, with the
    healthiest key first inside each entry (see :func:`_rank_blocks`). Falls open
    to the full _bf().chain rather than returning nothing, so a turn always has
    somewhere to go. ``local_qwen_client`` walks this same order, so the model
    reported as "next" is the one that actually runs.

    Pass ``candidates`` when the caller already has the _bf().chain, to skip a second
    read of the brain config.
    """
    chain_now = list(candidates) if candidates is not None else _bf().chain(brain)
    if not chain_now:
        return []
    try:
        snap = _bf().health(brain)
    except Exception:  # noqa: BLE001 - _bf().health metadata never blocks a turn
        snap = {}
    ordered = [c for c in chain_now
               if (snap.get(c.id) or {}).get("available", True)]
    if not ordered:
        ordered = sorted(
            chain_now,
            key=lambda c: (snap.get(c.id) or {}).get("cooldown_s", 0.0))
    live = [cand for cand in ordered if _bf()._quota_ok(cand)]
    if live:
        return _rank_blocks(live)
    return ordered


def upcoming(brain: str) -> Optional[_bf().Candidate]:
    """The candidate the next turn will try first, or None with no _bf().chain."""
    ordered = order(brain)
    return ordered[0] if ordered else None


def report_success(brain: str, cand: _bf().Candidate) -> None:
    """Clear a candidate's failure record after a good call."""
    brains = _bf()._load_state()
    brain_state = brains.get(brain)
    if isinstance(brain_state, dict) and cand.id in brain_state:
        brain_state.pop(cand.id, None)
        _save_state(brains)


def report_failure(brain: str, cand: _bf().Candidate, category: str,
                   error: str = "") -> None:
    """Cool (or permanently disable) a candidate after a failed call."""
    brains = _bf()._load_state()
    brain_state = brains.setdefault(brain, {})
    health = brain_state.get(cand.id)
    health = dict(health) if isinstance(health, dict) else {}
    failures = int(health.get("failures", 0)) + 1
    base = _bf()._COOLDOWN_S.get(category, _bf()._COOLDOWN_S["unknown"])
    cooldown = min(base * (2 ** (failures - 1)), _bf()._MAX_COOLDOWN_S)
    if category == "auth_permanent":
        cooldown = _bf()._COOLDOWN_S["auth_permanent"]
    now = time.time()
    free_quota = (category == "rate_limit" and
                  tokenharbor_deepseek_free_quota_error(cand, error))
    safe_error = ("TokenHarbor DeepSeek free allowance exhausted"
                  if free_quota else
                  (f"TokenHarbor DeepSeek route failed ({category})"
                   if cand.provider == "tokenharbor" and cand.model in
                   (_bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL,
                    _bf().TOKENHARBOR_DEEPSEEK_PAID_MODEL)
                   else str(error)[:200]))
    record: dict[str, Any] = {
        "until": now + cooldown,
        "failures": failures,
        "category": category,
        "error": safe_error,
    }
    # A quota hit names its reset: sit the key out until then rather than
    # retrying it on a blind backoff (the same way Codex accounts cool down).
    resets = reset_at_from_error(error, now) if category == "rate_limit" else None
    if resets is not None:
        record["until"] = resets
        record["resets"] = resets
        # Also teach the usage pool, so the next rotation skips this key without
        # spending a request to rediscover what the 429 already told us.
        try:
            _bf()._record_usage_reset(cand, resets)
        except Exception:  # noqa: BLE001 - metadata never breaks a turn
            pass
    elif free_quota:
        # Some quota responses omit the reset timestamp. Persist the dry
        # reading briefly; refresh_usage will re-probe it after its normal TTL.
        try:
            _bf()._record_usage_reset(cand, 0.0)
        except Exception:  # noqa: BLE001 - metadata never breaks a turn
            pass
    brain_state[cand.id] = record
    _save_state(brains)


def reset_cooldowns(brain: Optional[str] = None) -> Path:
    """Clear cooldowns for one brain (or all) and return the state path."""
    if brain is None:
        _bf()._write_json(_bf()._state_path(), {})
        return _bf()._state_path()
    brains = _bf()._load_state()
    brains.pop(brain, None)
    _save_state(brains)
    return _bf()._state_path()


def prune_state(brain: Optional[str] = None) -> dict[str, list[str]]:
    """Drop failure state for candidates that are no longer in a _bf().chain.

    A stale entry (a leftover test, or a key removed from the pool) can never
    match a real candidate again. Pruning is deliberately conservative: a brain
    is only touched when its _bf().chain is *resolved* — non-empty with a key on every
    candidate. A brain whose _bf().chain is empty or missing keys (a transient secrets
    read, a keyless local server) is left untouched, so pruning can never wipe
    live cooldowns by mistake.

    Returns ``{brain: [removed candidate ids]}`` for what was dropped.
    """
    brains = _bf()._load_state()
    targets = [brain] if brain is not None else list(brains)
    removed: dict[str, list[str]] = {}
    changed = False
    for name in targets:
        block = brains.get(name)
        if not isinstance(block, dict):
            if name in brains:
                del brains[name]
                removed[name] = []
                changed = True
            continue
        if name not in _bf().BRAIN_NAMES:
            removed[name] = sorted(block)
            del brains[name]
            changed = True
            continue
        candidates = _bf().chain(name)
        if not candidates or not all(c.api_key for c in candidates):
            continue
        live = {c.id for c in candidates}
        stale = [cid for cid in block if cid not in live]
        if not stale:
            continue
        for cid in stale:
            block.pop(cid, None)
        removed[name] = stale
        changed = True
        if not block:
            del brains[name]
    if changed:
        _save_state(brains)
    return removed


def health(brain: str) -> dict[str, Any]:
    """A candidate-by-candidate _bf().health snapshot for display.

    Orphaned state (a candidate no longer in the _bf().chain) is pruned first, so a
    leftover entry can never linger forever.
    """
    try:
        prune_state(brain)
    except Exception:  # noqa: BLE001 - a snapshot must never fail
        pass
    brain_state = _bf()._load_state().get(brain, {})
    now = time.time()
    snap: dict[str, Any] = {}
    for cand in _bf().chain(brain):
        h = brain_state.get(cand.id)
        if isinstance(h, dict):
            until = float(h.get("until", 0) or 0)
            snap[cand.id] = {
                "label": cand.label,
                "available": until <= now,
                "cooldown_s": max(0.0, round(until - now)),
                "failures": int(h.get("failures", 0) or 0),
                "category": h.get("category", ""),
            }
        else:
            snap[cand.id] = {"label": cand.label, "available": True,
                             "cooldown_s": 0.0, "failures": 0, "category": ""}
    return snap



