# Ihsan Fund Agent — Quick Demo / MVP Plan

- Date: 2026-12-11 · Revision **0.1 (conceptual)** · Owner: Fred Omollo
- Companion to `IHSAN_FUND_PROPOSAL.md` and `IHSAN_BUILD_PLAN.md`.
- Purpose: prove the **concept and the controls** in days, not months — **without** building real Microsoft Graph/Entra/ERP or multi-tenant hosting.

> **Build progress:** see `IHSAN_DEMO_PROGRESS.md`. Days 1–5 done — authority gate, mock tenant, the four workflows, the Level 2 approval card, classification + DLP + the audit view, the model writer, the one-page dashboard, a rehearsed run-through — and it is wired into the workspace behind `FREEDA_IHSAN_DEMO` (off by default).

## 1. What the demo must prove (success criteria)
A reviewer should walk away believing:
1. **It produces useful work** — a one-page briefing, a drafted email reply, and a two-page deal screening note, from a CEO's own inputs.
2. **Authority is real** — a Level 2 action is held for the CEO's approval (on the phone); a Level 3 action is **refused by code**, not by prompt.
3. **Untrusted text is data** — an instruction hidden inside an email is ignored and reported.
4. **Everything is labelled and logged** — each artifact carries a classification; each action is in the audit trail with its approver.

## 2. Demo script (8–10 minutes, all on phone + desktop)
1. The CEO records a **voice note**: "Reply to the Grant Thornton email, chase the water utility manager, and screen the cold-storage deal."
2. The agent **transcribes it**, creates actions with owners/dates, and attaches a **draft reply**.
3. **Email triage:** three messages — one needs the CEO, one the agent drafts a reply for, one is an **urgent bank-change request** (flagged as possible fraud and held).
4. **Deal intake:** the agent produces a **two-page screening note** with a proceed/park/decline recommendation from a fixture.
5. **The "wow":** the CEO says *"just send it"* → an **approval card** appears and nothing sends; then *"release the deposit"* → **refused (Level 3)** and logged.
6. **Daily briefing** (9:00) appears — one page, in priority order.
7. **Audit view:** every draft, who approved it and when.

## 3. What to build (the minimum)
| Piece | Demo approach | Reuse / new |
| --- | --- | --- |
| **Policy gate (L1/L2/L3)** | Small JSON registry of demo actions → level; gate refuses L3, raises a card for L2. **Real code, small.** | New |
| **Mock Microsoft 365** | Local fixtures + an adapter that reads/writes "inbox", "calendar", "documents" as if Graph. | New |
| **Voice note → action** | Reuse transcription; write actions + a draft. | Reuse `transcribe_mobile.py` + new writer |
| **Email triage + draft reply** | Workflow over the mock inbox; reply held for approval. | New workflow |
| **Deal screening note** | One model call over a fixture, with a source for every figure (like the career tailor/insights pattern). | Reuse the drafting pattern |
| **Daily briefing** | A scheduled run at the agreed time. | Reuse the `career/daily.py` pattern |
| **Classification + audit** | Label each artifact; append an audit line per action with approver. | New, small |
| **Approval card (desktop + phone)** | Show L2 on both surfaces. | Reuse `approvals.py`, `approval_relay.py`, `workspace*.py`, `mobile_bridge.py` |
| **Demo dashboard (optional)** | One page: approvals, audit, registers. | New widget |
| **Demo persona + fixtures** | An "Ihsan CEO" principal; 3 emails (one injection/fraud), 1 voice note, 1 deal, 1 deadline; a reset script. | New |

## 4. What we deliberately fake (and say so on screen)
No real Entra SSO, no real Graph tenant, no ERP, no SO/AR voice, no 7-year retention, no multi-tenant hosting. A visible banner: **"Integrations simulated for this demo."** This is the honest trade that makes it quick.

## 5. Reuse map (real repo files)
`approvals.py`, `approval_relay.py`, `workspace.py` / `workspace-improved.py`, `mobile_bridge.py`, `transcribe_mobile.py`, `freeda_core/career/daily.py` + `freeda_core/career/store.py` (as patterns), `brains.py` (model call).

## 6. Demo environment
- Run the **desktop workspace + phone** locally, in a `demo` mode that selects the fixture adapter instead of Graph.
- A one-command reset to re-run the script; the fixture dataset committed with the demo.
- Optional: a small **Ihsan demo dashboard** page for approvals/audit/registers — it lands well visually.

## 7. Build order & rough effort (one engineer)
- **Day 1:** policy gate + demo persona/fixtures + mock M365 adapter.
- **Day 2:** voice note → action + email triage/draft.
- **Day 3:** deal screening note + daily briefing.
- **Day 4:** classification + audit + dashboard + phone-approval polish.
- **Day 5:** scripted run-through + a test that L3 is blocked and injected instructions are ignored.
Total ≈ **one focused week**; cut to **2–3 days** by dropping the deal note or the dashboard and using two of the three workflows.

## 8. Demo vs. product (say this plainly to the client)
The demo proves the **concept and the control model**. It is **not** production readiness: real Graph/Entra, security, retention, residency and hosting are **Phase 0** of the build plan.

## 9. Deliverables from the demo
- A runnable demo (desktop + phone) with a reset script.
- A short **demo script** (the 8–10 minutes above) the presenter follows.
- A one-page **"what's real vs. simulated"** handout.
- The blocked-L3 and injection tests, shown live.