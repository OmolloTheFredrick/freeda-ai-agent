"""`freeda copilot` — the GitHub Copilot account, model and limits code mode uses.

Reads ``gh api /copilot_internal/user`` with the ``gh`` CLI's login (the same
endpoint editors use for the quota meter), so no extra token is needed.

Every successful read (``freeda copilot`` and ``freeda brain``) appends a premium
usage reading to ``~/.freeda/copilot-usage.jsonl`` (skipped when unchanged), since
GitHub exposes only the current cycle; ``freeda copilot`` summarises it per cycle.

A compact cache ``~/.freeda/copilot-quota.json`` stores the latest reset epoch
so callers (e.g. the brain health display) can always know when the cycle resets
without parsing the log.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from freeda_cli_brain import _load_module


QUOTA_CACHE = Path.home() / ".freeda" / "copilot-quota.json"


def _write_cache(data: dict[str, Any]) -> None:
    """Atomically write the quota cache."""
    try:
        QUOTA_CACHE.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=QUOTA_CACHE.parent, prefix=f".{QUOTA_CACHE.name}.")
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, QUOTA_CACHE)
    except OSError:
        pass


def _read_cache() -> dict[str, Any]:
    try:
        return json.loads(QUOTA_CACHE.read_text())
    except (OSError, ValueError):
        return {}


def fetch(timeout: float = 6.0) -> tuple[Optional[dict[str, Any]], str]:
    """(copilot user info, error)."""
    gh = shutil.which("gh")
    if not gh:
        return None, "gh CLI not found (brew install gh, then gh auth login)"
    try:
        proc = subprocess.run([gh, "api", "/copilot_internal/user"], capture_output=True,
                              text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        return None, lines[-1] if lines else "gh api failed"
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return None, "unexpected response from gh api"
    if not isinstance(data, dict):
        return None, "unexpected response from gh api"
    record(data)
    return data, ""


USAGE_LOG = Path.home() / ".freeda" / "copilot-usage.jsonl"


def _reading(info: dict[str, Any]) -> dict[str, Any]:
    q = (info.get("quota_snapshots") or {}).get("premium_interactions") or {}
    return {"reset": info.get("quota_reset_date"), "credits_used": q.get("credits_used"),
            "entitlement": q.get("entitlement"), "remaining": q.get("remaining"),
            "unlimited": q.get("unlimited"), "plan": info.get("copilot_plan")}


def history() -> list[dict[str, Any]]:
    try:
        lines = USAGE_LOG.read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def record(info: dict[str, Any]) -> None:
    """Record a reading: refresh the cache always, append the log when changed."""
    reading = _reading(info)
    if reading["credits_used"] is None and reading["entitlement"] is None:
        return
    # Refresh the compact quota cache on every read so login/plan/reset stay
    # current even when the log line itself is unchanged (the usual case).
    reset = info.get("quota_reset_date")
    if reset:
        try:
            resets_at = time.mktime(time.strptime(reset, "%Y-%m-%d"))
        except (ValueError, OSError):
            resets_at = 0.0
        _write_cache({"login": info.get("login"), "reset_date": reset,
                      "resets_at": resets_at, "plan": info.get("copilot_plan"),
                      "at": time.time()})
    rows = history()
    if rows and {k: rows[-1].get(k) for k in reading} == reading:
        return
    try:
        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with USAGE_LOG.open("a") as fh:
            fh.write(json.dumps({"ts": int(time.time()), **reading}) + "\n")
    except OSError:
        pass


def cycles(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One summary per billing cycle (keyed by reset date), oldest first."""
    by: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row.get("reset") or "?")
        c = by.setdefault(key, {"reset": key, "first": row.get("ts"), "readings": 0})
        c["last"] = row.get("ts")
        c["readings"] += 1
        c["credits_used"] = max(c.get("credits_used") or 0, row.get("credits_used") or 0)
        c["entitlement"], c["unlimited"] = row.get("entitlement"), row.get("unlimited")
    return list(by.values())


def _day(ts: Any) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if isinstance(ts, (int, float)) else "?"


def reset_epoch() -> float:
    """Epoch when the current Copilot quota window resets, or 0.0 if unknown."""
    cache = _read_cache()
    try:
        resets_at = float(cache.get("resets_at") or 0)
    except (TypeError, ValueError):
        return 0.0
    return resets_at if resets_at > time.time() else 0.0


def account_label(info: Optional[dict[str, Any]]) -> str:
    if not info:
        return ""
    return " · ".join(str(x) for x in (info.get("login"), info.get("copilot_plan")) if x)


def cached_account() -> str:
    """``login · plan`` from the quota cache, '' when unknown.

    Lets the display name the account even when the live ``gh`` read is slow or
    unavailable.
    """
    c = _read_cache()
    return " · ".join(str(c[k]) for k in ("login", "plan") if c.get(k))


def _quota_line(q: dict[str, Any]) -> str:
    if q.get("unlimited"):
        text = "unlimited"
    else:
        ent, rem = q.get("entitlement") or 0, q.get("remaining") or 0
        text = f"{rem}/{ent} left ({float(q.get('percent_remaining') or 0):.0f}%)"
    if q.get("credits_used"):
        text += f" · {q['credits_used']} credits used"
    if q.get("overage_count"):
        text += f" · {q['overage_count']} overage"
    if q.get("overage_permitted"):
        text += " · overage allowed"
    return text


def cmd_copilot(args: argparse.Namespace) -> int:
    info, error = fetch()
    cb = _load_module("code_backend")
    try:
        cfg = cb.settings() if cb is not None else {}
        active = cb.backend() == "copilot" if cb is not None else False
    except Exception:  # noqa: BLE001
        cfg, active = {}, False
    if args.json:
        print(json.dumps(info or {"error": error}, indent=2))
        return 0 if info else 1
    print("🐙 Freeda Copilot")
    print("─" * 48)
    model = str(cfg.get("copilot_model") or "auto")
    print(f"  model     {model}" + ("   ← active code agent" if active else ""))
    if not info:
        print(f"  ✗ {error}")
        return 1
    print(f"  account   {info.get('login', '?')} · {info.get('copilot_plan', '?')}"
          f"  ({info.get('access_type_sku', '')})")
    if info.get("quota_reset_date"):
        print(f"  resets    {info['quota_reset_date']}")
    snaps = info.get("quota_snapshots") or {}
    if snaps:
        print("\n  limits")
        width = max(len(k) for k in snaps)
        for name in ("premium_interactions", "chat", "completions", *sorted(snaps)):
            q = snaps.pop(name, None)
            if isinstance(q, dict):
                print(f"    {name.ljust(width)}   {_quota_line(q)}")
    past = cycles(history())
    if past:
        print("\n  history   (premium credits per cycle, from local readings)")
        for c in past[-6:]:
            cap = "unlimited" if c.get("unlimited") else f"cap {c.get('entitlement')}"
            print(f"    resets {c['reset']}   {c['credits_used']} credits · {cap}"
                  f"   ({c['readings']} reading(s) {_day(c['first'])} → {_day(c['last'])})")
    print(f"\n  log:      {USAGE_LOG}")
    print("  model:    pick it in the workspace's code-backend popover")
    print("  raw:      freeda copilot --json")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda copilot")
    parser.add_argument("--json", action="store_true")
    raise SystemExit(cmd_copilot(parser.parse_args()))
