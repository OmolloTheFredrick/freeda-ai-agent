"""Codex account rotation skips an account recorded at 100% usage.

``freeda codex check`` writes a usage reading per alias. Before this, only an
explicit cooldown kept an alias out of rotation, so an account at 100% that had
no cooldown written for it could still be picked. The reading now blocks it for
the window it names, and a passed reset never blocks.

Run with the project venv:  .venv/bin/python test_codex_accounts.py
Points the state file at a throwaway path so it never touches the live store.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import json
import tempfile
import time
from pathlib import Path

from freeda_app.runtime import codex_accounts as ca

TMP = Path(tempfile.mkdtemp(prefix="freeda-codex-acc-"))
STATE = TMP / "codex-accounts-state.json"
ca._state_path = lambda: STATE
ca.chain = lambda: ["alpha", "beta", "gamma"]

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


def write_state(**blocks: object) -> None:
    STATE.write_text(json.dumps(blocks))


NOW = time.time()

print("=== a recorded 100% account is skipped even with no cooldown ===")
write_state(usage={"alpha": {"used_pct": 100.0, "resets_at": NOW + 3600, "at": NOW}},
            cooldowns={})
check("the spent account is not picked", ca.pick() == "beta", ca.pick())
check("it is blocked until its reset", ca.blocked_until("alpha") == NOW + 3600,
      ca.blocked_until("alpha"))
check("a free account is usable", ca.blocked_until("beta") == 0.0,
      ca.blocked_until("beta"))

print()
print("=== a partly used account is still usable ===")
write_state(usage={"beta": {"used_pct": 71.0, "resets_at": NOW + 3600, "at": NOW}},
            cooldowns={})
check("71% does not block", ca.pick() == "alpha", ca.pick())

print()
print("=== a passed reset never blocks ===")
write_state(usage={"alpha": {"used_pct": 100.0, "resets_at": NOW - 60, "at": NOW - 7200}},
            cooldowns={})
check("the old window rolled over", ca.pick() == "alpha", ca.pick())
check("and it is not reported blocked", ca.blocked_until("alpha") == 0.0,
      ca.blocked_until("alpha"))

print()
print("=== a cooldown still blocks, and next_ready names the soonest ===")
write_state(usage={"alpha": {"used_pct": 100.0, "resets_at": NOW + 7200, "at": NOW}},
            cooldowns={"alpha": {"until": NOW + 7200, "reason": "quota"},
                       "beta": {"until": NOW + 600, "reason": "quota"}})
check("every blocked account is skipped", ca.pick() == "gamma", ca.pick())
who, until = ca.next_ready()
check("the soonest recovery is named", who == "beta" and until == NOW + 600,
      (who, until))

print()
print("FAILURES:", FAILURES or "none")
raise SystemExit(1 if FAILURES else 0)
