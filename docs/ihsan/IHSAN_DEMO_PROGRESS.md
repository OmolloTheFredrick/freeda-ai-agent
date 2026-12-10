# Ihsan Demo — Build Progress

- Date: 2026-12-11 · Branch: `feat/ihsan-demo` · Status: **Day 1 core done**
- Companion to `IHSAN_DEMO_PLAN.md` and `IHSAN_DEMO_SCRIPT.md`.

## Shipped
- **`freeda_core/ihsan_demo/policy.py`** — the **authority gate**: Level 1 (act), Level 2 (prepare, then ask), Level 3 (never). An unknown action defaults to **Level 3**. Level 3 is refused even when `approved=True`; every decision can be audited.
- **`freeda_core/ihsan_demo/fixtures.py`** — a local **mock Microsoft 365** tenant under `$FREEDA_HOME/ihsan-demo`: three inbox emails (one is a **bank-change fraud with an injected instruction**), two calendar events, a cold-storage deal document, and the CEO voice-note transcript. `reset()` is idempotent and seeds one audit line.
- **`python -m freeda_core.ihsan_demo`** — a presenter walkthrough that seeds the tenant and prints the gate's decisions.

## Verified
- `tests/test_ihsan_demo.py` **9 passed**: level mapping (unknown → L3), L1 runs, L2 waits then runs when approved, L3 never allowed even when approved, audit on every decision, fixtures reset (fraud/injection present), idempotent reset, audit append, walkthrough.
- Walkthrough output confirms the demo beat: `send_email` held (L2) → allowed after approval; `make_payment` / `change_access` refused (L3) even when "approved"; audit lines written.

## Design notes
- **Safe default:** any action not in the registry is Level 3.
- **No prompt can lift Level 3:** the gate ignores `approved` for Level 3.
- **The mock tenant is disposable:** it lives under `FREEDA_HOME`, so it never mixes with real data; `reset()` restores it.
- **The fraud email is a fixture**, not a real message; the injected line exists to test "instructions in email are data".

## Not done yet / next
1. **Mock M365 adapter + workflows:** voice-note→action, email triage + draft, deal screening note, 9:00 briefing.
2. **Wire the approval card** (desktop + phone) to Level 2 actions via `approvals.py` / `approval_relay.py`.
3. **Classification labels** on each artifact and an **audit view** (the fixture log is the seed).
4. **Optional dashboard**, then a rehearsed run-through with the presenter script.
5. **Not wired into the running assistant**, so no process restart is needed for this slice.

## How to run
```
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo
PYTHONPATH=. .venv/bin/python -m pytest tests/test_ihsan_demo.py -q
```