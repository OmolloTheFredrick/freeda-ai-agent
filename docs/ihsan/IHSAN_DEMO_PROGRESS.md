# Ihsan Demo — Build Progress

- Date: 2026-12-11 · Branch: `feat/ihsan-demo` · Status: **Days 1–3 done** (gate + mock tenant + workflows + approval card)
- Companion to `IHSAN_DEMO_PLAN.md` and `IHSAN_DEMO_SCRIPT.md`.

## Shipped
- **`policy.py` — the authority gate.** Level 1 (act), Level 2 (prepare, then ask), Level 3 (never). Unknown actions default to **Level 3**; Level 3 is refused even when `approved=True`; Level 3 **never reaches the CEO**. An optional `ask` seam raises the card for Level 2.
- **`fixtures.py` — a disposable mock Microsoft 365 tenant** under `$FREEDA_HOME/ihsan-demo`: three inbox emails (one a **bank-change fraud carrying an injected instruction**), two calendar events, a cold-storage deal, the CEO voice note, a compliance deadline and an overdue commitment. `reset()` is idempotent and seeds one audit line.
- **`m365.py` — `MockM365`**, a local stand-in for the Graph surface (`messages`, `calendar`, `document`, `deadlines`, `commitments`, `voice_note`, `save_draft`, `mark_sent`). The workflows do not change when the real adapter replaces it.
- **`workflows.py` — the workflows**: triage (four buckets + injected-instruction report), voice note → actions, **draft reply** (send held at Level 2), **`send_draft`** (sends only when the gate approves), deal screening note (parks on missing facts), one-page briefing. Deterministic/offline, with `writer` hooks.
- **`ui.py` — the approval bridge.** `ask_via_ui(request)` uses the local UI sink when present (workspace window → phone), else a **relay sink** hands the card to the workspace window. Timeout denies safely.
- **`python -m freeda_core.ihsan_demo`** — the walkthrough; **`--send mail-1`** fires a real approval card for the held draft.

## Verified
- `tests/test_ihsan_demo.py` **22 passed** — the gate (unknown → L3, L1 runs, L2 held then approved, L3 never allowed, **L3 never asked**, audit, the card text), fixtures (fraud/injection, idempotent reset, audit append), the workflows (triage, voice→actions, held draft, park, briefing order, denied action raises), and the **approval wiring** (L2 asks and runs when approved; declines when held; `send_draft` sends only when approved; `ask_via_ui` resolves through a local sink).
- Full suite (2026-12-11): **1,471 passed, 5 failed** (the same 5 pre-existing).
- Walkthrough (temp home): triage `1 draft / 1 info / 1 fraud`, `mail-3` **injection ignored**; three voice actions; draft **held (L2)**; **CEO approves → sent=True, CEO holds → sent=False**; deal **Park**; full briefing; `send_email` held→approved, `make_payment` refused (L3).
- **Live confirmation (2026-12-11):** `--send mail-1` raised a **real card**; the CEO approved it; the held draft moved to `sent` (`drafts: []`, `sent: ['mail-1']`) and the audit recorded `send_email` (L2, `allowed: true`). Two earlier attempts returned without a card (a delivery race, plus a stale pending file that was cleared); the third delivered — so the demo's card wait/cleanup needs a hardening pass.

## Design notes
- **Safe default:** any action not in the registry is Level 3; Level 3 is refused **before** any card.
- **One send path:** `send_draft` is the only place `mark_sent` runs, and it runs only inside `gate.run("send_email", fn=...)` after approval.
- **Offline by default:** the workflows take an optional `writer`/`client` hook, so the Claude version replaces the template without changing the workflow or its tests.
- **Disposable tenant:** demo data lives under `FREEDA_HOME`, never mixed with real data.

## Not done yet / next
1. **Classification labels** on each artifact and an **audit view** (the fixture log is the seed).
2. **Model writer** (Claude) behind the `writer` hook, quota-gated.
3. **Optional dashboard**, then a **rehearsed run-through** with the presenter script. The live `--send` card is **confirmed** (2026-12-11); harden the demo's card wait/cleanup (a stale pending file can linger if the waiter exits).
4. **Not wired into the running assistant**, so no process restart is needed yet.

## How to run
```
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo            # the walkthrough
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --send mail-1   # a real card (desktop/phone)
PYTHONPATH=. .venv/bin/python -m pytest tests/test_ihsan_demo.py -q
```