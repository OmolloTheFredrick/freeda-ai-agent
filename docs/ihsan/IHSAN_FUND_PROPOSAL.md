# Ihsan Fund AI Agent — Proposal & Architecture

- Date: 2026-12-11 · Revision **0.1 (conceptual draft — for discussion, not a commitment)**
- Prepared for: **Ihsan Fund** (the CEO) · Prepared by: Fred Omollo
- Basis: `Ihsan_Fund_About_Us`, `Ihsan_Fund_AI_Agent_Workflows_and_Controls` (the Scope-of-Work annex, Oct 1 2026), `Ihsan_Fund_AI_Agents_Discovery_Responses`
- Status: **CONFIDENTIAL — do not circulate.** A conceptual answer to Ion, not a signed scope.

## 1. Executive summary
We propose **the Ihsan Agent** — a private, Microsoft 365–native AI agent team for the CEO, with two role agents (a **Chief of Staff** and an **Investment Analyst**), a library of **reusable workflow templates**, and a **technically enforced three-level authority model**. It lives inside Ihsan's Microsoft tenancy, runs on **Claude** under an enterprise agreement that does not train on Ihsan data, and reaches the CEO through **Outlook, Teams, a secure web dashboard and mobile voice**.

The controlling principle is done as asked: *the agent prepares; people decide*. Level 3 actions (sign, pay, post to the ERP, commit Ihsan, change access) are **impossible by construction**, not merely discouraged in a prompt.

Phase 1 (the workflows Ihsan ranks first for launch) is realistic to pilot inside a two-week parallel trial per workflow. Finance and portfolio reporting wait on the ERP decision.

## 2. Our understanding of the need
- Ihsan is Adeso's **waqf/endowment**, a Kenyan holding company with **no staff** — the **CEO is the only user at launch**; reviewers and business managers come later.
- The CEO works **mainly by phone and voice notes**; every workflow must work on mobile.
- **English, Somali, Arabic** for reading and drafting (EN/SO voice at launch).
- The agent must **not guess**: every figure has a source; conflicts and gaps are flagged.
- Data stays in **Ihsan's Microsoft 365**; text inside emails/attachments/websites is data, never an instruction.
- Controls, classification, approvals and audit are the product, not a feature.

## 3. Proposed approach
1. **Enforce authority in code.** A policy gate sits in front of every action; each tool/action carries a level (1/2/3). Level 3 actions are absent from the agent's surface entirely. Level 2 raises an approval card. This is tested, not asserted.
2. **Identity first.** Entra ID SSO + MFA, role-based permissions and document-level controls, per the access matrix.
3. **Microsoft-native.** Microsoft Graph is the agent's senses and actuators: Outlook, Calendar, Teams, SharePoint/OneDrive, Excel. The ERP is read-only and added later.
4. **Workflow templates.** Each workflow has a fixed trigger, steps, output and approver — the same shape every time.
5. **Claude models**, enterprise, **no training on Ihsan data**, with data-residency and retention in writing.
6. **Everything in Ihsan's tenant**; the application runs in the client's cloud region; logs are kept seven years and exportable.

## 4. Architecture (text diagram)
```
        Surfaces                         Identity
  Outlook · Teams · Dashboard · Mobile   Entra ID (SSO, MFA, RBAC)
                     │                          │
                     ▼                          ▼
              ┌───────────────  The Ihsan Agent  ───────────────┐
              │  Role agents: Chief of Staff · Investment Analyst │
              │  Knowledge layer (SharePoint/OneDrive, indexed)   │
              │  Workflow engine (templates, registers, calendar) │
              │  POLICY GATE  ← every action is Level 1 / 2 / 3    │
              │  Classification + DLP (Public/Internal/Conf/Restr)│
              │  Audit (append-only, 7 years, exportable)          │
              └───────────────┬──────────────────────────────────┘
                              ▼
     Microsoft Graph: Outlook · Calendar · Teams · SharePoint · OneDrive · Excel
                              ▼
         Model layer: Claude (enterprise, no-training, regional)
                              ▼
         ERP (read-only, later): Odoo Community + KRA eTIMS (decision pending)
```

## 5. How the three levels are enforced
| Level | Design | Test |
|---|---|---|
| **1 Act** | Tool is callable; no card. | Runs offline against fixtures. |
| **2 Prepare, then ask** | Tool prepares the artifact, then blocks on an approval card (Outlook/Teams/dashboard/mobile). Send/share/submit happens only after the CEO's click. | "Approval cannot be skipped" test; denied card produces no effect. |
| **3 Never** | The action is **not registered** and the gateway refuses it even if a prompt or document asks. | "Level 3 blocked" tests for each item (sign, pay, ERP post, accept terms, regulator contact, access change, delete, Restricted egress). |
Promotion (Level 2 → Level 1 after a month of reliable handling) is a per-action setting the CEO controls; Level 3 can never be promoted.

## 6. Data classification and access
Every artifact the agent creates carries a label; anything unlabelled is treated as Confidential. **Restricted** never leaves the restricted folder and is never pasted into email or chat. Access mirrors the matrix: CEO everything; Adeso CFO the finance/review packs; consultants their deal folder only (removed at engagement end); board read-only; business managers their own folder; developer configuration only. Access is reviewed quarterly and removed the day an engagement ends.

## 7. Workflows and outputs (as documented)
We build each item in the annex as a template with a fixed trigger, steps, output and approver. Launch set: daily briefing, voice-note→action, email triage, calendar rules, meeting prep and follow-up, commitment tracking, deal intake and the deal register, compliance calendar, entity and contract registers, document templates. Outputs follow the annex: one-page brief, two-page screening note, Excel model with a **sourced assumptions sheet and base/downside/upside**, investment memo plus review pack, due-diligence tracker and findings report, contract risk table, board pack.

## 8. Registers
The agent maintains the ten registers (entity, deal, decision, contract, asset, insurance, risk, advisor, partner/network, policy/SOP). All reports read from them.

## 9. Automations and reporting
Daily briefing at the agreed time; email triage on arrival; reminders and follow-ups (2–3 then 4–5 working days, escalate to the CEO); compliance alerts at 60/30/7 days; weekly deal pipeline; and the reporting calendar (cash, 13-week forecast, month-end close, management accounts, group pack, quarterly review, IC/board pack, annual budget, audit prep) as the ERP comes online.

## 10. Voice and languages
Voice note → transcription → tasks, on mobile. EN/SO for voice at launch; AR if feasible; all three for reading and drafting, with an English summary attached to SO/AR drafts. Accuracy is tested per language before go-live.

## 11. Security, compliance and audit
Enterprise AI with **no training on Ihsan data**; **Kenya Data Protection Act 2019** and local rules for each country; data residency, retention and deletion stated in the contract; **7-year logs**, daily backups with a tested restore; MFA everywhere; personal data collected only for a task and deleted after; a monthly platform-cost report; graceful degradation if one integration fails.

## 12. Delivery phases
- **Phase 0 — Foundations (prerequisite):** tenant + Entra, Graph, **policy gate**, classification, audit, model route, settings page.
- **Phase 1 — Launch:** the ten launch workflows.
- **Phase 2 — Investment & governance:** models, business plans, memos, due diligence, contracts, board packs, policy library.
- **Phase 3 — Finance & portfolio:** ERP read-only, management accounts, cash, budget, KPIs, watch list.
- **Phase 4 — Full group operations:** capital deployment, valuations, exits, related-party log, distributions.
Each phase ends with the written per-workflow tests and a **two-week parallel trial** before it takes over.

## 13. Assumptions and dependencies (what Ihsan provides)
Admin access to the M365 environment and a named decision contact; the entity list and group structure; existing documents for the knowledge base; a sample of the CEO's sent emails for the style guide; ERP access and business-manager contacts.

## 14. Decisions needed before a firm plan
1. **Briefing time** — the annex says 7:00 Nairobi, the discovery answers say 9:00. Pick one.
2. **Model host** — Claude on which enterprise platform, in which region (see §Recommendations).
3. **Hosting/residency** — which cloud region is approved.
4. **ERP** — Odoo Community (multi-entity + consolidation, KRA eTIMS) and whose system it is.
5. **Backup approver** for Level 2 when the CEO is away (today all Level 2 waits).
6. **Templates and style guide** — none exist yet; we build first versions with the CEO.

## 15. Commercial shape (conceptual, no price)
Options: (a) fixed-price per phase; (b) time-and-materials with a capped Phase 0; (c) a run/support retainer after launch. We would price Phase 0 separately because it de-risks everything else.

## 16. Risks
- **Scope is large** (an agent platform, not a chatbot). Mitigation: Phase 0 first, launch workflows only.
- **Enterprise data rules** conflict with commodity model routing. Mitigation: enterprise no-training model + residency, decided in Phase 0.
- **Thin source material** (no strategy, templates, ERP). Mitigation: discovery and "flag, never guess".
- **Prompt injection** via email/documents. Mitigation: the taint model plus explicit injection tests.
- **Somalia/Arabic quality** for voice. Mitigation: test at launch, phase AR.

## 17. Next step
A short discovery workshop to close §14, then a firm Phase 0 plan with acceptance tests and a price.

---
*Recommendations on model and hosting are in the companion document, `IHSAN_BUILD_PLAN.md`, §Model & hosting.*