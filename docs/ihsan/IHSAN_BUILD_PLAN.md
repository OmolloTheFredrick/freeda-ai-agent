# Ihsan Fund Agent — Internal Build Plan & Backlog

- Date: 2026-12-11 · Revision **0.1 (conceptual)** · Owner: Fred Omollo
- Companion to `IHSAN_FUND_PROPOSAL.md`. **Engagement document — not a Freeda product plan.**
- Basis: the three Ihsan Fund documents (see the proposal header).

> How to read: this maps the Ihsan requirements onto **this repo** (Freeda) so we can see reuse vs. new build and sequence the work. File paths are real as of this date. Nothing here is built; it is a backlog.

## 1. Reuse vs. build (summary)
| Ihsan need | Freeda today | Verdict |
| --- | --- | --- |
| Approvals for side effects | `approvals.py` broker, `approval_relay.py` (desktop/phone), cards in `workspace.py`/`mobile_bridge.py` | **Reuse + extend** into a policy gate |
| Isolation between people | `freeda_core/access.py` principals (owner/partner/…), sub-agent narrowing | **Reuse + extend** to tenants + RBAC |
| Untrusted content is data | taint model (`set_tainted`), fenced prompts | **Reuse**, add injection tests |
| Mobile + voice | `mobile_bridge.py`, `transcribe_mobile.py` (faster-whisper/MLX) | **Reuse**, add SO/AR |
| Scheduled daily work | `freeda_core/career/daily.py` pattern, reminder loops | **Reuse as a pattern** |
| Registers / lists | `freeda_core/career/store.py` (SQLite) | **Reuse as a pattern**, new stores |
| Desktop/mobile surfaces | `workspace.py`, `workspace-improved.py`, phone app | **Reuse**, add dashboard |
| Hosted/tenant core | `freeda_server.py` behind `FREEDA_HOSTED_CORE` (H0, loopback) | **Extend** (see `docs/HOSTED_FREEDA_PLAN.md`) |
| Microsoft Graph / Entra | **None** | **Build** |
| Policy gate (L1/L2/L3) | side-effect classes only | **Build** |
| Classification / DLP | **None** | **Build** |
| Workflow templates / 10 registers | **None** | **Build** |
| 7-year audit, retention, residency | `audit.jsonl`, local | **Build** |
| Enterprise no-training model route | TokenHarbor/OpenRouter routing (`brains.py`) | **Replace for the tenant** |

## 2. Requirement → repo mapping
- **Authority levels** → new `policy_gate.py` + per-tool level metadata in `context.py` / `agent.py` (tool discovery and `select_tools`).
- **Approvals** → `approvals.py`, `approval_relay.py`; new channels adapter for Outlook/Teams.
- **Identity/RBAC** → `freeda_core/access.py` → extend to Entra groups + per-matter folders.
- **Graph integration** → new `integrations/graph/` (auth via MSAL, least-privilege scopes).
- **Classification/DLP** → new `freeda_core/classification.py` + egress checks in the gate.
- **Workflow engine** → new `workflows/` (template = trigger/steps/output/approver), scheduled by a loop modelled on `career/daily.py`.
- **Registers** → new stores modelled on `freeda_core/career/store.py`.
- **Audit/retention** → extend `audit.jsonl` to an append-only store with export.
- **Mobile/voice** → `mobile_bridge.py`, `transcribe_mobile.py`.
- **Hosting/tenant** → `freeda_server.py` + `docs/HOSTED_FREEDA_PLAN.md`.
- **Model route** → `brains.py`, `context.py`, `MODEL_ROUTING_PLAN.md`.

## 3. Phase 0 — Foundations (prerequisite, blocks everything)
Epics → tasks → files → acceptance test:
1. **Tenant + Entra.** Per-tenant storage; SSO/MFA; roles. Files: `freeda_core/access.py`, `freeda_core/paths.py`, `freeda_server.py`. Test: a user in the wrong role gets nothing; a leaver loses access same day.
2. **Microsoft Graph.** App registration; read/send Outlook; Calendar; Teams; SharePoint/OneDrive; Excel. Files: new `integrations/graph/`; `context.py` (tool registration). Test: least-privilege scopes only; no send without approval.
3. **Policy gate.** `policy_gate.py` with action→level registry; L3 removed from the surface; L2 → card. Files: `policy_gate.py`, `approvals.py`, `agent.py`, `context.py`. Tests: each L3 action refused even when a prompt/document asks; a denied L2 produces no effect.
4. **Classification + DLP.** `freeda_core/classification.py`; label every artifact; block Restricted egress. Test: Restricted cannot enter an external draft.
5. **Audit.** Append-only, 7-year, exportable, tamper-evident. Files: new `freeda_core/audit_store.py`. Test: export + verify.
6. **Model route.** Enterprise, no-training, regional (see §6). Files: `brains.py`, `context.py`.
7. **Settings page.** CEO edits parameters without code (briefing time, thresholds). Files: `workspace.py` + new settings store.

## 4. Phase 1 — Launch workflows
Each is a template: **daily briefing**, **voice note → action**, **email triage**, **calendar rules**, **meeting prep**, **meeting follow-up**, **commitment tracking**, **deal intake + deal register**, **compliance calendar**, **entity + contract registers**, **document templates**. Files: new `workflows/*.py`, stores under `freeda_core/registers/`, scheduler like `freeda_core/career/daily.py`. Tests: one written test per workflow with real Ihsan-shaped fixtures; the two-week parallel trial.

## 5. Phase 2–4 (condensed)
- **Phase 2 (investment & governance):** financial model builder (Excel via Graph, assumptions sheet + 3 cases), business plan/feasibility, investment memo + review pack, due diligence tracker, contract drafting/review, board pack, decision log, policy library. New `workflows/investment/*`, `workflows/legal/*`.
- **Phase 3 (finance & ERP):** read-only ERP connector (Odoo Community + KRA eTIMS once decided), management accounts, cash + 13-week forecast, budget cycle, KPI tracking, watch list, SOP library. New `integrations/erp/`, reporting scheduler.
- **Phase 4 (full ops):** capital deployment/returns, valuations, exit reviews, related-party log, distributions, advisor management, remaining registers.

## 6. Model & hosting recommendation
**What the client wants:** Claude/Anthropic, enterprise, **no training on Ihsan data**, residency and retention in writing, Azure "worth evaluating".

**Recommendation:**
1. **Model:** **Claude** (their preference), used under an agreement with **no training on Ihsan data** and **zero/short retention**, in an **approved region**. Wrap it behind a provider abstraction (`brains.py`) so it is swappable and so a regional endpoint can be chosen per tenant.
2. **Where to run Claude:** candidates are **Amazon Bedrock**, **Google Vertex AI**, or **Anthropic direct** (enterprise). Keep the **application and data in the client's Microsoft tenant/region** regardless; the model call is the only outbound. **UNKNOWN: whether Claude is offered in Azure AI Foundry in the required region — I could not verify (web search was unavailable this session); confirm with Microsoft before committing.** If it is not, run the app in Azure and the model on Bedrock/Vertex/Anthropic.
3. **Replace Freeda's current route for this tenant.** Today Freeda routes via TokenHarbor/OpenRouter free/paid keys (`brains.py`) — that is **not** suitable for client data and must be swapped for the enterprise route in Phase 0.
4. **Region:** prefer the region that satisfies Kenya DPA/local residency (Azure South Africa or an EU region are the realistic neighbours; confirm their approval).

## 7. Testing & acceptance
- A **written test per workflow** with real Ihsan examples.
- **Level 3 blocked**, **approvals cannot be skipped**, **instructions inside emails/documents are ignored** — three standing test suites.
- **Two-week parallel trial** per phase before takeover.
- KPIs at **months 3/6/12**: CEO review hours, share of drafts approved with light/no edits, reviewer-found errors, deadlines missed, work left undone.

## 8. Team & effort shape (honest, no false precision)
Phase 0 alone is a small project (Graph/Entra, policy gate, classification, audit, model route, settings). Phases 1–4 are a multi-month program. Realistic team: 1–2 engineers (backend/Graph), 1 security/compliance reviewer, 1 product/UX for the dashboard and mobile, plus the CEO as approver and the Adeso CFO/IT as reviewers. (Precise estimates follow the Phase 0 discovery.)

## 9. Open decisions (carried from the proposal §14)
Briefing time (7:00 vs 9:00 conflict); model host + region; hosting/residency approval; ERP choice; backup approver; templates/style guide. **Nothing in Phases 1–4 should start before §3 Phase 0 and these decisions.**