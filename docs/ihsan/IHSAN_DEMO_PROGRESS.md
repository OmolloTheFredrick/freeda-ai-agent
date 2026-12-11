# Ihsan Demo — Build Progress

- Date: 2026-12-11 · Branch: `feat/ihsan-demo` · Status: **Days 1–4 done** (gate + mock tenant + workflows + approval card + classification/audit) **and the model writer**
- Companion to `IHSAN_DEMO_PLAN.md` and `IHSAN_DEMO_SCRIPT.md`.

## Shipped
- **`policy.py` — the authority gate.** Level 1 (act), Level 2 (prepare, then ask), Level 3 (never). Unknown actions default to **Level 3**; Level 3 is refused even when `approved=True`; Level 3 **never reaches the CEO**. An optional `ask` seam raises the card for Level 2; a `record` seam logs non-decision events; an `egress` seam applies DLP before content leaves.
- **`fixtures.py` — a disposable mock Microsoft 365 tenant** under `$FREEDA_HOME/ihsan-demo`: three inbox emails (one a **bank-change fraud carrying an injected instruction**), two calendar events, a cold-storage deal, the CEO voice note, a compliance deadline and an overdue commitment. Each artifact carries a **classification**; `reset()` is idempotent and seeds one audit line.
- **`m365.py` — `MockM365`**, a local stand-in for the Graph surface (`messages`, `calendar`, `document`, `deadlines`, `commitments`, `voice_note`, `save_draft`, `mark_sent`). The workflows do not change when the real adapter replaces it.
- **`classification.py` — data classification + DLP.** Public / Internal / Confidential / Restricted, ordered; an artifact inherits its inputs (`highest`); **Restricted may never egress**. The demo's documents are labelled (auditor email and deal note **Confidential**, utility update **Internal**, the fraud email **Restricted**).
- **`audit.py` — the audit view.** Reads the append-only log and renders it: draft created, approval requested, Level 3 refused, **injection ignored**, **Restricted egress blocked**, with timestamp, actor/approver and reason.
- **`writer.py` — the model writer behind the drafting hooks.** Off until asked (``FREEDA_IHSAN_DEMO_MODEL``); when on, one tool-free, ephemeral call on the ``utility`` tier (never tools, memory or the transcript), with the untrusted email fenced as data. Powers the draft reply, the deal note and the briefing summary; an error or an empty reply falls back to the deterministic template.
- **`workflows.py` — the workflows**: triage (four buckets + injected-instruction report + per-mail labels), voice note → actions, **draft reply** (send held at Level 2; a reply carrying Restricted content is **blocked by DLP before it is drafted**), **`send_draft`** (DLP first, then sends only when the gate approves), deal screening note (labelled; parks on missing facts), one-page briefing. Deterministic/offline, with `writer` hooks.
- **`ui.py` — the approval bridge.** `ask_via_ui(request)` uses the local UI sink when present (workspace window → phone), else a **relay sink** hands the card to the workspace window. Timeout denies safely.
- **`python -m freeda_core.ihsan_demo`** — the walkthrough (now with labels, the DLP block and the audit view); **`--send mail-1`** fires a real approval card for the held draft.

## Verified
- `tests/test_ihsan_demo.py` **42 passed** — the gate (unknown → L3, L1 runs, L2 held then approved, L3 never allowed, **L3 never asked**, audit, the card text, the approver on an approved card), fixtures (fraud/injection, idempotent reset, audit append), the workflows (triage, voice→actions, held draft, park, briefing order, denied action raises), the **approval wiring** (L2 asks and runs when approved; declines when held; `send_draft` sends only when approved; `ask_via_ui` resolves through a local sink), **classification + DLP** (label order, content fallback, fixture labels, Restricted may not egress, the deal note is Confidential, an external reply to Restricted is blocked and audited, an external reply to Confidential is allowed, a saved Restricted draft is blocked on send, triage labels and records the injection, the audit view renders every outcome), and the **model writer** (off by default; one tool-free ephemeral `utility` call when on; the prompt fences the untrusted email; a writer error or empty reply falls back; the writers plug into `draft_reply`, `screen_deal` and the briefing summary).
- Full suite (2026-12-11): **1,491 passed, 5 failed** (the same 5 pre-existing).
- Walkthrough (temp home, writer off): triage `1 draft / 1 info / 1 fraud` with labels, `mail-3` **injection ignored**; three voice actions; draft **held (L2)**, `writer=template`; **CEO approves → sent=True, CEO holds → sent=False**; deal **Park, Confidential**; full briefing **Confidential**; **external reply to a Restricted email → blocked (DLP)**; `send_email` held→approved, `make_payment` refused (L3); **audit view = 12 entries** (draft, approval, refusal, ignored injection, DLP block).
- **Live writer confirmation (2026-12-11):** with `FREEDA_IHSAN_DEMO_MODEL=1`, `writer.reply_writer` drafted the auditor reply through the `utility` tier (`openrouter/nvidia/nemotron-3.5-lightning:free`, a free stand-in) in one call, grounded in the email and touching no memory or transcript. Tests use a scripted fake client; this was the one live call.
- **Live confirmation (2026-12-11):** `--send mail-1` raised a **real card**; the CEO approved it; the held draft moved to `sent` (`drafts: []`, `sent: ['mail-1']`) and the audit recorded `send_email` (L2, `allowed: true`). Two earlier attempts returned without a card (a delivery race, plus a stale pending file that was cleared); the third delivered — so the demo's card wait/cleanup needs a hardening pass.

## Design notes
- **Safe default:** any action not in the registry is Level 3; Level 3 is refused **before** any card.
- **One send path:** `send_draft` is the only place `mark_sent` runs, and it runs only inside `gate.run("send_email", fn=...)` after approval and after the DLP check.
- **Classification is demo-local:** the label logic lives in `freeda_core/ihsan_demo/classification.py` (engagement material). Production promotes it to `freeda_core/classification.py` with an enforced DLP engine (`IHSAN_BUILD_PLAN.md` §3.4); nothing here is wired into the running assistant.
- **The writer flags off:** `FREEDA_IHSAN_DEMO_MODEL` is unset by default, so the walkthrough and every test use the deterministic templates and today's behaviour is unchanged. The flag only adds a model call; it cannot widen authority or egress.
- **Offline by default:** the workflows take an optional `writer`/`client` hook, so the model (or a fake) replaces the template without changing the workflow or its tests.
- **Disposable tenant:** demo data lives under `FREEDA_HOME`, never mixed with real data.

## Not done yet / next
1. **Optional dashboard**, then a **rehearsed run-through** with the presenter script. The live `--send` card is **confirmed** (2026-12-11); harden the demo's card wait/cleanup (a stale pending file can linger if the waiter exits).
2. **The writer is a stand-in**, not Claude: production replaces the `utility` tier with the client's enterprise, no-training route (`IHSAN_BUILD_PLAN.md` §6). The demo should name the stand-in out loud.
3. **Not wired into the running assistant**, so no process restart is needed yet.

## How to run
```
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo            # the walkthrough (templates)
FREEDA_IHSAN_DEMO_MODEL=1 PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo   # with the model writer
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --send mail-1   # a real card (desktop/phone)
PYTHONPATH=. .venv/bin/python -m pytest tests/test_ihsan_demo.py -q
```