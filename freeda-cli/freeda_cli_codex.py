"""`freeda codex` — manage the Codex accounts Freeda's code mode rotates through.

    freeda codex                      # show the rotation chain and cooldowns
    freeda codex chain a b c          # set the chain (codex-accounts aliases)
    freeda codex chain --off          # disable rotation (use ~/.codex as is)
    freeda codex chain --all          # append every saved alias not yet in the chain
    freeda codex rotate [alias]       # move the head to the end, or promote alias
    freeda codex reset [alias]        # clear cooldowns
    freeda codex check [alias]        # probe quota (refreshes tokens, sets cooldowns)
"""
from __future__ import annotations

import argparse
import sys
import time
from typing import Any

from freeda_cli_brain import _load_module


def _when(epoch: float) -> str:
    return time.strftime("%a %d %b %H:%M", time.localtime(epoch))


def _show(ca: Any) -> None:
    configured = ca.configured_chain()
    print("🔁 Freeda Codex accounts")
    print("─" * 48)
    if not configured:
        print("  rotation off — Codex uses ~/.codex as is")
    missing = [a for a in configured if a not in ca.aliases()]
    current = ca.desktop_alias()
    head = ca.pick()
    for row in ca.summary():
        alias = row["alias"]
        mark = "●" if alias == head else "○"
        bits = []
        if row["desktop"]:
            bits.append("desktop login (~/.codex)")
        if row["cooling_until"]:
            bits.append(f"{row['reason']} until {_when(row['cooling_until'])}")
        print(f"  {mark} {alias}" + (f"   {' · '.join(bits)}" if bits else ""))
    for alias in missing:
        print(f"  ✗ {alias}   not found in {ca.switch_root()}")
    others = [a for a in ca.aliases() if a not in configured]
    if others:
        print(f"\n  not in chain: {', '.join(others)}")
    print(f"\n  desktop: {current or '—'}   homes: {ca.homes_root()}")
    print("  set with: freeda codex chain <alias> [alias ...]")
    print("  check:    freeda codex check [alias]")
    print("  rotate:   freeda codex rotate [alias]   reset: freeda codex reset [alias]")


def cmd_codex(args: argparse.Namespace) -> int:
    ca = _load_module("codex_accounts")
    if ca is None:
        print("✗ codex_accounts.py not found (run from the freeda-ai checkout).", file=sys.stderr)
        return 1
    action, rest = args.action, list(args.rest or [])
    if action == "show":
        _show(ca)
        return 0
    if action == "chain":
        if args.off:
            ca.set_chain([])
            print("✓ Codex account rotation off")
            return 0
        if getattr(args, "all", False):
            current = ca.chain()
            added = [a for a in ca.aliases() if a not in current]
            names = ca.set_chain(current + added)
            print(f"✓ Codex chain: {' → '.join(names)}")
            print(f"  added: {', '.join(added)}" if added else "  every saved alias was already in the chain")
            return 0
        if not rest:
            print("✗ give aliases, e.g. `freeda codex chain frostykenya fredomollo-acc`", file=sys.stderr)
            print(f"  available: {', '.join(ca.aliases()) or '—'}", file=sys.stderr)
            return 2
        try:
            names = ca.set_chain([n for part in rest for n in part.split(",") if n])
        except ValueError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ Codex chain: {' → '.join(names)}")
        return 0
    if action == "rotate":
        names = ca.configured_chain()
        if not names:
            print("✗ rotation is off; set a chain first", file=sys.stderr)
            return 2
        if rest:
            if rest[0] not in names:
                print(f"✗ {rest[0]} is not in the chain", file=sys.stderr)
                return 2
            names = [rest[0]] + [n for n in names if n != rest[0]]
        else:
            names = names[1:] + names[:1]
        ca.set_chain(names)
        print(f"✓ Codex chain: {' → '.join(names)}  (takes effect on the next turn)")
        return 0
    if action == "reset":
        ca.clear(rest[0] if rest else "")
        print(f"✓ cleared cooldown{'' if rest else 's'}{' for ' + rest[0] if rest else ''}")
        return 0
    if action == "check":
        agent = _load_module("codex_agent")
        binary = agent.binary() if agent else ""
        if not binary:
            print("✗ Codex CLI not found (set FREEDA_CODEX_PATH)", file=sys.stderr)
            return 1
        targets = rest or ca.chain() or ca.aliases()
        failed = 0
        for alias in targets:
            if alias not in ca.aliases():
                print(f"  ✗ {alias}: unknown alias")
                failed += 1
                continue
            res = ca.probe(alias, binary)
            if res["error"]:
                failed += 1
                print(f"  ✗ {alias}: {res['error']}")
                continue
            limits = (res["limits"] or {}).get("rateLimits") or {}
            used = (limits.get("primary") or {}).get("usedPercent")
            state = f"out of quota until {_when(res['resets_at'])}" if res["resets_at"] else "ok"
            print(f"  {'⛔' if res['resets_at'] else '✓'} {alias}  {res['email']}  {res['plan']}  "
                  f"used {used if used is not None else '?'}%  {state}")
        return 1 if failed and failed == len(targets) else 0
    print(f"✗ unknown action '{action}' (show, chain, rotate, reset, check)", file=sys.stderr)
    return 2
