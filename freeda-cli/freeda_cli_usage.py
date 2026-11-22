"""Per-key usage / limit readings for ``freeda brain``.

* openrouter  — ``GET /key``: free-model daily requests and credit spend.
* tokenharbor — no usage endpoint; a 1-token request on the never-billed
  ``:free`` route returns ``x-th-free-used-pct`` / ``x-th-free-resets``
  (the rolling 7-day free allowance).
* local servers (127.0.0.1 / localhost) — no limit.

Readings are cached for ``TTL`` seconds in ``~/.freeda/brain-usage-cache.json``
(keyed by a key hash, never the key) so repeated runs don't spend allowance.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

TTL = 300.0
CACHE = Path.home() / ".freeda" / "brain-usage-cache.json"
_TH_PROBE_MODEL = "deepseek-v4.1-flash:free"


def _ident(provider: str, key: str) -> str:
    return f"{provider}:{hashlib.sha1(key.encode('utf-8')).hexdigest()[:10]}"


def _is_local(base_url: str) -> bool:
    return any(h in (base_url or "") for h in ("127.0.0.1", "localhost", "0.0.0.0"))


def _span(left: float) -> str:
    if left >= 86400:
        return f"{int(left // 86400)}d{int(left % 86400 // 3600)}h"
    if left >= 3600:
        return f"{int(left // 3600)}h{int(left % 3600 // 60):02d}m"
    return f"{max(1, int(left // 60))}m"


def _until(epoch: float) -> str:
    left = epoch - time.time()
    return "now" if left <= 0 else _span(left)


def _epoch(value: Any) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _openrouter(base_url: str, key: str) -> dict[str, Any]:
    base = (base_url or "https://openrouter.ai/api/v1").rstrip("/")
    req = urllib.request.Request(f"{base}/key", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = (json.loads(resp.read(65536)) or {}).get("data") or {}
    except urllib.error.HTTPError as exc:
        return {"error": f"HTTP {exc.code}"}
    except Exception as exc:  # noqa: BLE001
        return {"error": type(exc).__name__}
    free = data.get("free_model_daily_requests") or {}
    out: dict[str, Any] = {"free_used": free.get("used"), "free_limit": free.get("limit"),
                           "usd_used": data.get("usage"), "usd_limit": data.get("limit"),
                           "usd_remaining": data.get("limit_remaining")}
    # Also record a normalized percentage and reset (the free counter returns at
    # 00:00 UTC) so the rotation filter reads one shape for every provider and
    # does not have to know OpenRouter's field names.
    used, limit = free.get("used"), free.get("limit")
    if isinstance(limit, (int, float)) and limit > 0 and isinstance(used, (int, float)):
        out["used_pct"] = 100.0 * used / limit
        out["resets"] = (datetime.now(timezone.utc) + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0).timestamp()
    return out


def _tokenharbor(base_url: str, key: str) -> dict[str, Any]:
    body = json.dumps({"model": _TH_PROBE_MODEL, "max_tokens": 1,
                       "messages": [{"role": "user", "content": "."}]}).encode()
    req = urllib.request.Request(f"{base_url.rstrip('/')}/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            headers, status, text = resp.headers, resp.status, ""
            resp.read(256)
    except urllib.error.HTTPError as exc:
        headers, status = exc.headers, exc.code
        text = exc.read(1000).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return {"error": type(exc).__name__}
    pct = headers.get("x-th-free-used-pct") if headers else None
    out: dict[str, Any] = {"plan": headers.get("x-th-plan") if headers else None,
                           "resets": _epoch(headers.get("x-th-free-resets")) if headers else 0.0}
    if pct is not None:
        try:
            out["used_pct"] = float(pct)
        except ValueError:
            pass
    try:
        err = (json.loads(text) or {}).get("error") or {} if text else {}
    except ValueError:
        err = {}
    code = str(err.get("code") or "")
    if status == 429:
        out["used_pct"] = max(out.get("used_pct") or 0, 100.0)
        when = re.search(r"comes back on (\d{1,2} \w{3} \d{4}) at (\d{1,2}:\d{2}) UTC",
                         str(err.get("message") or ""))
        if when and not out["resets"]:
            try:
                out["resets"] = datetime.strptime(" ".join(when.groups()), "%d %b %Y %H:%M") \
                    .replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                pass
    elif code == "free_models_disabled":
        out["error"] = "free route off: confirm data sharing in dashboard"
    elif status >= 400 and "used_pct" not in out:
        out["error"] = code or f"HTTP {status}"
    return out


def _read_cache() -> dict[str, Any]:
    try:
        data = json.loads(CACHE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def fetch_all(cands: list[Any], refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Usage readings for brain candidates, keyed by ``provider:keyhash``."""
    cache = _read_cache()
    now = time.time()
    out: dict[str, dict[str, Any]] = {}
    todo: dict[str, tuple[Any, Any]] = {}
    for cand in cands:
        ident = _ident(cand.provider, cand.api_key)
        if ident in out or ident in todo:
            continue
        if _is_local(cand.base_url):
            out[ident] = {"local": True}
            continue
        fn = {"openrouter": _openrouter, "tokenharbor": _tokenharbor}.get(cand.provider)
        if fn is None:
            continue
        hit = cache.get(ident)
        if not refresh and isinstance(hit, dict) and now - float(hit.get("at") or 0) < TTL:
            out[ident] = hit
        else:
            todo[ident] = (fn, cand)
    if todo:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {i: pool.submit(fn, c.base_url, c.api_key) for i, (fn, c) in todo.items()}
            for ident, fut in futures.items():
                try:
                    reading = fut.result()
                except Exception as exc:  # noqa: BLE001
                    reading = {"error": type(exc).__name__}
                reading["at"] = now
                out[ident] = reading
                cache[ident] = reading
        try:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(cache))
        except OSError:
            pass
    return out


def label(cand: Any, readings: dict[str, dict[str, Any]]) -> str:
    """Short ``· usage`` suffix for a candidate row ('' when unknown)."""
    r = readings.get(_ident(cand.provider, cand.api_key))
    if not r:
        return ""
    if r.get("local"):
        return "  · local, no limit"
    if r.get("error"):
        return f"  · ✗ {r['error']}"
    parts = []
    if cand.provider == "openrouter":
        if r.get("free_limit"):
            parts.append(f"free {r.get('free_used') or 0}/{r['free_limit']} today")
        if r.get("usd_limit") is not None:
            parts.append(f"${float(r.get('usd_used') or 0):.2f}/${float(r['usd_limit']):.2f}")
        elif r.get("usd_used"):
            parts.append(f"${float(r['usd_used']):.4f} spent")
        if r.get("resets"):
            parts.append(f"resets in {_until(r['resets'])}")
    elif cand.provider == "tokenharbor":
        if r.get("used_pct") is not None:
            parts.append(f"free {r['used_pct']:.0f}% of 7-day used")
        if r.get("resets"):
            parts.append(f"resets in {_until(r['resets'])}")
    return ("  · " + " · ".join(parts)) if parts else ""


def codex_label(usage: dict[str, Any], cooling: bool = False) -> str:
    if not usage or usage.get("used_pct") is None:
        return "  · usage unknown (freeda codex check)"
    text = f"  · {usage['used_pct']:.0f}% used"
    if not cooling and usage.get("resets_at") and usage["resets_at"] > time.time():
        text += f" · resets in {_until(usage['resets_at'])}"
    age = time.time() - float(usage.get("at") or 0)
    if age > 3600:
        text += f" (as of {_span(age)} ago)"
    return text


def _copilot_reset_epoch(info: dict[str, Any]) -> float:
    """Epoch when Copilot's cycle resets: the live date, else the cached epoch.

    GitHub only exposes the cycle's reset *date*. When the live ``gh`` read
    failed or omitted it, fall back to ``copilot-quota.json`` so the display
    still names when the window turns over.
    """
    date = info.get("quota_reset_date")
    if date:
        try:
            return time.mktime(time.strptime(str(date), "%Y-%m-%d"))
        except (ValueError, OSError):
            pass
    try:
        from freeda_cli_copilot import reset_epoch
        return reset_epoch()
    except Exception:  # noqa: BLE001 - the display must never break
        return 0.0


def copilot_label(info: Optional[dict[str, Any]]) -> str:
    """`` · usage`` suffix for the Copilot account row.

    Credit figures come from the live snapshot; the reset is always named,
    falling back to the cached epoch when the live read is missing so a slow or
    failed ``gh`` call does not blank the row.
    """
    info = info or {}
    q = (info.get("quota_snapshots") or {}).get("premium_interactions") or {}
    parts: list[str] = []
    if q:
        if q.get("unlimited"):
            parts.append(f"{q.get('credits_used') or 0} credits used · no cap")
        else:
            parts.append(f"{q.get('remaining')}/{q.get('entitlement')} premium left")
    when = _copilot_reset_epoch(info)
    if when > time.time():
        parts.append(f"resets in {_until(when)}")
    elif info.get("quota_reset_date"):
        parts.append(f"resets {info['quota_reset_date']}")
    return ("  · " + " · ".join(parts)) if parts else ""
