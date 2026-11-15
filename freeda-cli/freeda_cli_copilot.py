"""`freeda copilot` — the GitHub Copilot account, model and limits code mode uses.

Reads ``gh api /copilot_internal/user`` with the ``gh`` CLI's login (the same
endpoint editors use for the quota meter), so no extra token is needed.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from typing import Any, Optional

from freeda_cli_brain import _load_module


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
    return (data if isinstance(data, dict) else None), ""


def account_label(info: Optional[dict[str, Any]]) -> str:
    if not info:
        return ""
    return " · ".join(str(x) for x in (info.get("login"), info.get("copilot_plan")) if x)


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
    print("\n  model:    pick it in the workspace's code-backend popover")
    print("  raw:      freeda copilot --json")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda copilot")
    parser.add_argument("--json", action="store_true")
    raise SystemExit(cmd_copilot(parser.parse_args()))
