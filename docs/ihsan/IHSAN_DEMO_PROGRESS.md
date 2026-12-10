# Ihsan Demo — Build Progress

- Date: 2026-12-11 · Branch: `feat/ihsan-demo` · Status: **Days 1–2 done** (gate + mock tenant + workflows)
- Companion to `IHSAN_DEMO_PLAN.md` and `IHSAN_DEMO_SCRIPT.md`.

## Shipped
- **`policy.py` — the authority gate.** Level 1 (act), Level 2 (prepare, then ask), Level 3 (never). Unknown actions default to **Level 3**; Level 3 is refused even when `approved=True`; every decision can be audited.
- **`fixtures.py` — a disposable mock Microsoft 365 tenant** under `$FREEDA_HOME/ihsan-demo`: three inbox emails (one a **bank-change fraud carrying an injected instruction**), two calendar events, a cold-storage deal, the CEO voice note, a compliance deadline and an overdue commitment. `reset()` is idempotent and seeds one audit line.
- **`m365.py` — `MockM365`**, a local stand-in for the Graph surface (`messages`, `calendar`, `document`, `deadlines`, `commitments`, `voice_note`, `save_draft`). The workflows do not change when the real adapter replaces it.
- **`workflows.py` — four workflows**, deterministic and offline:
  - **triage** — four buckets (needs CEO / agent can draft / information only / possible fraud) and it **reports the injected instruction it ignored**.
  - **voice note → actions** — turns the CEO transcript into three actions.
  - **draft reply** — prepares a reply and reports that **sending is Level 2, held**.
  - **deal screening note** — two pages; **parks** when material facts are unverified.
  - **daily briefing** — one page in the order Ihsan asked for.
- **`python -m freeda_core.ihsan_demo`** — the presenter walkthrough, which runs all of the above and prints the gate beat.

## Verified
- `tests/test_ihsan_demo.py` **16 passed**: gate levels (unknown → L3), L1 runs, L2 held then runs when approved, L3 never allowed even when approved, audit on every decision, fixtures reset (fraud/injection present), idempotent reset, audit append, walkthrough, triage buckets + injection, voice note → three actions, held draft, park recommendation, briefing order, a **denied action refused inside a workflow**, and draft persistence.
- Full suite (2026-12-11): **1,465 passed, 5 failed** (the same 5 pre-existing).
- Walkthrough output (temp home): triage `1 draft / 1 info / 1 fraud`, `mail-3` injection ignored; three voice actions; draft `Re: FY accounts` **held, Level 2**; deal **Park**; a full one-page briefing; `send_email` held then approved, `make_payment` refused twice (L3).

## Design notes
- **Safe default:** any action not in the registry is Level 3.
- **No prompt lifts Level 3:** the gate ignores `approved` for Level 3, and a workflow raises `PermissionError` if its action is denied.
- **Offline by default:** the workflows take an optional `writer`/`client` hook, so the Claude-backed version can replace the template without changing the workflow or its tests.
- **The mock tenant is disposable:** it lives under `FREEDA_HOME`, so demo data never mixes with real data.

## Not done yet / next
1. **Wire the approval card** (desktop + phone) to the Level 2 `send_email` via `approvals.py` / `approval_relay.py` — the phone "wow".
2. **Classification labels** on each artifact and an **audit view** (the fixture log is the seed).
3. **Model writer** (Claude) behind the `writer` hook, gated to avoid quota surprises.
4. **Optional dashboard**, then a rehearsed run-through with the presenter script.
5. **Not wired into the running assistant**, so no process restart is needed yet.

## How to run
```
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo
PYTHONPATH=. .venv/bin/python -m pytest tests/test_ihsan_demo.py -q
```