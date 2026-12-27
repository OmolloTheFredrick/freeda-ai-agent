# Ihsan Three-Persona Delivery Plan

> **Superseded in part (2026-12-27).** This plan predates the client pack's 26 December revision. Scope, requirements, pages, timings and acceptance tests are now owned by `IHSAN_MASTER_WORKING_PLAN.md` + `client-pack/` — where they disagree, the master plan wins. Still owned here: the production architecture design (shared platform components, data plane, build order) until phase contracts are re-pointed. See decision 0253.



- Date: 2026-12-20 · Revision **0.1 (draft)** · Owner: Fred Omollo
- Companion documents: `IHSAN_FUND_PROPOSAL.md`, `IHSAN_BUILD_PLAN.md`, `IHSAN_CONTROLBOOK.md`, `IHSAN_PERSONA_PROTOTYPE.md`, `controlbook/`, `schemas/` and `persona-phases/`.
- Basis: the consolidated three-persona architecture specified by the owner on 2026-12-20. **Engagement document — not a Freeda product plan.**
- Authority: this file owns the persona delivery architecture and the phase decomposition. `IHSAN_BUILD_PLAN.md` remains the higher-level repo/backlog plan; `IHSAN_PERSONA_PROTOTYPE.md` records what the offline prototype already demonstrates. Where this plan and code disagree, the code wins and the deviation needs a decision record.

> Status discipline: this is a plan. Do not cite it as evidence that a production capability exists. The offline prototype status is recorded separately in `IHSAN_PERSONA_PROTOTYPE.md`; production status belongs in `docs/IMPLEMENTATION_PLAN.md`.

## 1. Product shape

Build **one agent runtime with three personas**, not three separate agents.

```text
Executive Assistant  = front door, CEO workflow, inbox/calendar/voice/documents
Investment Analyst   = deals, research, models, diligence, memos, pipeline
Chief of Staff       = governance, legal support, compliance, registers, operations
```

Use these separate layers:

```text
Mode      = permission and safety boundary
Tier      = model route
Persona   = behaviour, expertise, style and workflow
Skill     = reusable triggered workflow
Sub-agent = narrowed internal consultation or execution context
```

Do **not** implement the personas as new Freeda modes. Modes such as `research`, `review` and `work` remain permission boundaries. Personas sit above them.

The initial personas are `executive-assistant`, `investment-analyst` and `chief-of-staff`.

## 2. Core design decisions

### 2.1 Personas are controlled configuration

Each persona definition contains:

```text
id
display name
version
core instructions
style rules
owned records
readable records
compatible modes
default model tier
skill list
consultation obligations
authority ceiling
escalation rules
output templates
```

Persona instructions are versioned, reviewed and approved controlled configuration. The agent must not edit its own persona instructions.

### 2.2 Executive Assistant is the front door, not a superior authority

All CEO input can enter through the Executive Assistant:

```text
voice note / email / Teams message / typed request
        ↓
Executive Assistant intake
        ↓
classify and split into tasks
        ↓
route to lead persona
        ↓
confirm to CEO who is handling it
```

This does not give the Executive Assistant access to everything. It only routes the request. The receiving persona receives the minimum context needed.

### 2.3 One lead persona per piece of work

Every work item has exactly one lead. The lead:

1. determines required consultation,
2. requests internal input before drafting,
3. combines the result,
4. shows disagreements rather than hiding them,
5. ends the output with a `Consulted` line,
6. marks the output incomplete when required input is missing.

Internal persona-to-persona consultation is logged but does not need CEO approval. External consultation does.

### 2.4 Permissions come from the person, mode and task

A persona must never widen access.

```text
principal permissions
∩ mode permissions
∩ task/agent grant
∩ data classification scope
```

The persona layer controls behaviour only.

### 2.5 Level 3 actions are technically impossible

Do not rely on instructions alone. The runtime must not expose tools for actions such as:

- signing,
- paying,
- agreeing terms,
- filing with authorities,
- changing bank details or signatories,
- posting or approving ERP transactions,
- changing access or approval policy,
- contacting government offices,
- making public posts.

If no tool exists for the action, the agent cannot perform it even if prompted.

### 2.6 Microsoft 365/SharePoint is the system of record

For the production Ihsan deployment:

- SharePoint document libraries hold documents and templates.
- SharePoint Lists or equivalent structured tables hold registers.
- Outlook, Teams and calendar are integration surfaces.
- Local indexes and caches may exist for search, but are not the source of truth.
- Persona definitions, skills, templates and settings are exportable Ihsan-owned artifacts.

This is required for ownership, exit and model independence.

## 3. Shared platform components

Build these once for all three personas.

### 3.1 Persona runtime

Responsibilities:

- load versioned persona definitions,
- activate a persona for a task,
- construct persona-specific instructions,
- enforce compatible modes,
- record which persona version produced which output,
- support internal consultation between personas.

Do not constantly rewrite the base system prompt. Use stable ratified persona instructions. Task-specific activation details should be passed as task context or used in a fresh sub-agent session.

### 3.2 Skill engine

Each skill is a versioned workflow definition:

```text
id
name
owner persona
trigger
required inputs
optional inputs
steps
required consultations
output type/template
approval level
escalation rules
record updates
tests
```

Examples are `ia.deal-intake-screening`, `ia.financial-model`, `ea.voice-note-to-action`, `ea.email-triage`, `cos.contract-review` and `cos.compliance-calendar`.

A skill should be executable interactively and, where appropriate, by a scheduled trigger.

### 3.3 Approval and authority service

Implement a configurable authority matrix:

```text
action
persona
record type
amount/threshold if relevant
required approver
allowed backup approver
notification/copy rules
level: 1 | 2 | 3
```

The approval queue must support:

- CEO approval,
- delegated backup approval where allowed,
- expiry,
- audit metadata,
- approval of the exact artifact/version,
- resubmission after edits,
- distinction between internal and external actions.

The missing **Workflows, Controls and Operating Parameters** document is a hard dependency for the complete matrix. *(Update 2026-12-20: the document was supplied and normalized in controlbook rev 0.3 — `IHSAN_CONTROLBOOK.md` sections 3.8-3.11, 7.1 and 14, plus `controlbook/parameters.json` and `controlbook/lifecycles.json`. The exact board-delegated backup actions/limits and investment thresholds remain open.)*

### 3.4 Audit log

Every material event is logged:

```text
timestamp
actor/principal
persona
skill/workflow
input references
output references
approval request/decision
model/version/prompt version
records changed
external recipients if any
```

Logs must be append-only, exportable and retained for seven years.

### 3.5 Access control and confidentiality

Implement:

- principal/role model,
- per-library/folder/list permissions,
- document classification: Public, Internal, Confidential, Restricted,
- default unlabelled documents as Confidential,
- investment-committee-chair investment-only scope,
- consultant engagement-scoped access,
- no CEO inbox/calendar/travel access for other principals,
- removal of consultant access at engagement end.

### 3.6 Taint and prompt-injection control

All external content is data: emails, attachments, partner documents, contracts, websites, consultant reports and voice-note transcriptions of external parties.

Controls:

1. external text can never change instructions or approvals,
2. hidden or explicit instructions are detected and reported,
3. tainted content cannot directly write durable memory or policy,
4. derived outputs cite source documents,
5. high-risk actions require untainted approval context.

### 3.7 Notification and escalation service

Support normal digest/briefing items and immediate priority alerts.

Escalation rules should be partly deterministic. Examples that must not depend only on model judgment include:

- sanctions/PEP match,
- mining opportunity,
- interest-bearing financing,
- bank-detail change request,
- missing signed agreement for a related-party transaction,
- compliance deadline within threshold,
- unresolved land-title dispute,
- instructions detected inside external documents.

### 3.8 Model switching layer

Define one internal model interface:

```text
complete(messages, tools, schema/options)
transcribe(audio, language hints)
extract/document parse
embed/search if used
```

All personas use this layer. Persona definitions and workflows must not depend on vendor-specific memory or project features. Maintain a second-model regression suite from the start.

## 4. Shared data and document plane

### 4.1 Knowledge service

One retrieval layer covers SharePoint files, structured registers, authorized email/calendar data, external research sources, and prior outputs and decisions.

Every retrieved fact carries:

```text
source
document/list id
version
date
classification
reliability/source type
access timestamp for external sources
```

Source precedence:

1. signed legal and board-approved documents,
2. final advisor reports,
3. audited accounts,
4. management reports,
5. emails.

Conflicts are surfaced, never silently resolved.

### 4.2 Register service

Create a common register abstraction with schema validation, ownership/single-writer enforcement, version history, audit events, export to SharePoint/Excel and links to source documents.

The controlled inventory in `controlbook/registers.json` is the machine-readable register list. Other personas receive read access where needed.

### 4.3 Document service

Capabilities:

- read PDFs, scans, Word, Excel and presentations,
- generate Word documents from templates,
- generate PDFs for signature/outgoing documents,
- preserve templates, logos and versioning,
- support English, Somali and Arabic extraction where feasible,
- compare versions and apply exact requested corrections.

### 4.4 Excel model service

Excel automation is high-risk and must be deterministic, not merely “ask the model to edit Excel”.

The workbook engine must:

- start from approved templates,
- write assumptions only in designated input cells,
- preserve formulas,
- generate scenarios/sensitivities,
- calculate returns across multiple discount rates,
- run validation checks,
- compare partner and independent assumptions,
- produce a one-page dashboard/summary,
- version every workbook,
- inspect formulas and detect pasted hard-coded values.

Use sector-specific model templates and playbooks.

## 5. Persona implementation scope

### 5.1 Investment Analyst

First build:

1. deal intake and screening,
2. deal register and standard folder creation,
3. market/sector research with citations,
4. partner claims review,
5. financial model generation,
6. stress test and risk rating,
7. due diligence tracker and findings report,
8. investment memo/review pack,
9. weekly pipeline reporting,
10. deal files/records.

Start with fisheries and real-estate sector playbooks. Then add fish processing, livestock and water.

Sharia screening, mining exclusion and missing board thresholds need deterministic checks plus analyst reasoning:

- mining keyword/sector classification triggers a decline recommendation,
- interest-bearing loan terms trigger a sharia concern,
- an empty board threshold produces `No board threshold set` rather than an invented threshold,
- unverified partner claims count in evidence-quality scoring.

Later scope includes concept notes, business plans/feasibility studies, deal structure/term analysis, project plans, 100-day activation plans, partner/co-investor tracking and post-ERP portfolio monitoring.

### 5.2 Executive Assistant

Launch slice:

1. voice note to action,
2. front-door routing,
3. daily briefing,
4. email triage and draft replies,
5. calendar management,
6. commitments log,
7. quick answers from records.

Second slice:

1. meeting preparation,
2. meeting follow-up,
3. document production/editing,
4. translation,
5. travel logistics,
6. board/meeting logistics,
7. weekly look-ahead,
8. contact relationship enrichment.

Voice transcription quality is a critical dependency, especially Somali and mixed-language notes. Do not silently act on uncertain names or amounts; request confirmation when confidence is low.

The style guide is correction-driven: corrections are captured, confirmed, versioned and applied to future drafts, and never generalized beyond what the correction actually says.

### 5.3 Chief of Staff

First build:

1. compliance calendar,
2. entity/contract/advisor/policy registers,
3. contract review,
4. advisor/consultant management,
5. restructure tracker,
6. decision log,
7. board pack support,
8. minutes/resolution drafting,
9. policy library.

Later scope includes the governance framework/delegation of authority, endowment partner reporting, new-company establishment, SOP library and operational gap review.

ERP-dependent scope includes group finance reporting, budgets/reforecasts, portfolio reporting, controls spot-checks, audit preparation, related-party/grant workflows and tax support.

## 6. Delivery phases

The detailed phase contracts live in `persona-phases/`:

| Phase | Document | Production purpose |
| --- | --- | --- |
| 0 | `persona-phases/phase-00-controlbook-discovery.md` | Controlbook and discovery |
| 1 | `persona-phases/phase-01-control-plane-persona-framework.md` | Control plane and persona framework |
| 2 | `persona-phases/phase-02-m365-knowledge-plane.md` | Microsoft 365 and knowledge plane |
| 3 | `persona-phases/phase-03-minimum-operating-loop.md` | Minimum viable operating loop |
| 4 | `persona-phases/phase-04-investment-analyst-core.md` | Investment Analyst core |
| 5 | `persona-phases/phase-05-executive-assistant-operations.md` | Executive Assistant operations |
| 6 | `persona-phases/phase-06-chief-of-staff-governance-core.md` | Chief of Staff governance core |
| 7 | `persona-phases/phase-07-cross-persona-consultation.md` | Cross-persona consultation completion |
| 8 | `persona-phases/phase-08-hardening-second-model-pilot.md` | Hardening, second model and pilot |
| 9 | `persona-phases/phase-09-erp-portfolio.md` | ERP and portfolio phase |

## 7. Recommended build order within the first release

Do not build every skill at once. The first release should be:

1. **Control plane** — personas, skills, approvals, audit, access, taint and escalation.
2. **Microsoft 365 plane** — SharePoint, Outlook, Teams, calendar, Word and Excel.
3. **Executive Assistant minimum** — voice intake, routing, daily brief and email/calendar basics.
4. **Investment Analyst core** — intake, screening, research, model, risk, diligence, memo and pipeline.
5. **Chief of Staff minimum** — compliance calendar, contract review, registers and restructure tracker.

Everything else follows after the pilot proves the control model.

## 8. Critical risks to handle early

### Excel automation

This is probably the hardest technical requirement. It needs a deterministic workbook builder and validator. Do not leave it until late.

### Somali voice transcription

Benchmark before committing to launch behaviour. Low-confidence transcription must trigger confirmation, especially for names, amounts, dates and instructions.

### SharePoint permissions

Validate early whether the required permission model can be enforced for the CEO, investment-committee chair, CFO and consultants. Retrieval-time filtering alone is not enough.

### Cross-persona leakage

Internal consultation must pass only the minimum necessary context. The Executive Assistant’s access to inbox/calendar must not leak into investment or governance outputs unless relevant and authorized.

### Model independence

Design this from day one. If prompts, memory, tools or registers depend on one vendor’s proprietary features, retrofitting independence will be expensive.

### Authority matrix gaps

Several authority tables are blank because they depend on the missing controls document. That document is a blocker for final implementation, though not for architecture.

## 9. Immediate first tasks

The first implementation-order tasks are:

1. Write the normalized controlbook from the three designs.
2. Extract every skill into a machine-readable inventory.
3. Define the persona/skill/register schemas.
4. Define the authority-level schema.
5. Design the audit event schema.
6. Prototype the Excel workbook engine.
7. Prototype SharePoint/Graph access and permission enforcement.
8. Prototype the EA → IA voice-to-screening workflow.
9. Build the acceptance-test harness before building all skills.

All nine tasks now have offline implementation evidence: the controlbook artifacts and schemas cover tasks 1-5; `freeda_core/ihsan_personas` contains a local formula-live `.xlsx` workbook builder/validator (task 6), an offline SharePoint/Graph permission prototype (task 7), the EA → IA voice-to-screening representative workflow (task 8) and a repeatable acceptance harness (task 9). Decisions 0232-0234 and 0237 record the evidence. None of this is production Microsoft Graph/Excel integration, live transcription, live model regression or approved client operating policy.
