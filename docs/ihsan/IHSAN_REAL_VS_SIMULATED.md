# Ihsan Fund Agent — "Real vs Simulated" (one-page handout)

**A concept demo, not production.** The **control model is real code**; the Microsoft 365, Entra, ERP and hosting links are **simulated** so the concept can be shown quickly. This page is the honest boundary.

| Capability | In this demo | To make it production (Phase 0+) |
| --- | --- | --- |
| **Authority gate (L1/L2/L3)** | **Real** — Level 3 refused in code, Level 2 raises a card | Harden per-action, add tests for every L3 item |
| **Approvals** | **Real** — card on desktop **and phone**; nothing sends without the CEO | Add Outlook/Teams channels + secure dashboard |
| **Classification labels** | **Real** for the demo's documents (Public/Internal/Confidential/Restricted) | Enforce DLP; block Restricted egress |
| **Audit / log** | **Real** — append-only demo log (draft, approval, refusal, injection) | 7-year, tamper-evident, exportable |
| **Voice → action** | **Real** — English voice note transcribed into actions + drafts | EN/SO voice at launch; AR if feasible; accuracy tests |
| **Daily briefing / email triage / deal note** | **Real workflows** over fixtures | Run on the live tenant |
| **Identity & access** | **Simulated** — one demo persona, no login | Entra ID SSO, MFA, RBAC, per-matter folders |
| **Email (Outlook)** | **Simulated** — local inbox fixtures + adapter | Microsoft Graph: read, draft, send-after-approval |
| **Calendar** | **Simulated** — fixture events + tentative holds | Graph calendar rules (holds, buffers, time zones) |
| **Teams notifications** | **Simulated** — shown in-app | Teams app + approval cards |
| **SharePoint / OneDrive** | **Simulated** — local documents | Tenant library, versioning, permissions |
| **Excel models** | **Partial** — a simple sourced table | Graph/Excel workbook, assumptions sheet, 3 cases |
| **ERP** | **Not shown** | Read-only Odoo/ERP connector (after the ERP decision) |
| **Registers** | **Partial** — demo deal register | The ten registers, kept current |
| **Dashboard** | **Partial** — simple demo view | Secure dashboard: approvals, audit, registers |
| **Clickable project dossier / persona journey** | **Local prototype** — clickable synthetic project card opens a fixture detail and the D1 offline persona journey artifact; no real advisor contact, evidence validation, live data or workspace Home integration | Approved project records, permission-enforced project access, verified source links and production review workflow |
| **Model** | **Claude where available**, else a stand-in — say which | Claude, enterprise, **no training on Ihsan data**, regional |
| **Retention / backups** | **None** — local demo data | Retention/deletion terms, daily backups, tested restore |
| **Residency / hosting** | **Simulated** — local laptop | Approved cloud region inside the client's tenant |
| **Multi-tenant** | **Simulated** — single demo tenant | Per-client isolation |

## What this demo proves
- The **concept works**: a CEO can get useful drafts, a briefing and a screening note from their own inputs.
- The **controls are real**: Level 3 is refused in code, Level 2 waits for the CEO, outside text is treated as data, and everything is logged.
- It **fits the CEO's day**: phone-first, voice, one-page outputs.

## What it does not prove
- Production **security**, retention, residency or scale.
- **Real** Microsoft 365 / Entra / ERP behaviour.
- **Somali/Arabic voice accuracy** (tested before go-live).
- Financial-model fidelity or multi-entity accounting.

**Phase 0** — real tenant and identity, Graph, the hardened gate, classification, audit and the enterprise model route — is the step from **concept** to **production**. Nothing leaves Ihsan without the CEO; nothing signs, pays or commits, ever.
