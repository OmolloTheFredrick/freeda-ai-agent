# Ihsan Three-Persona Demo — D0 Scenario Sheet

- Date: 2026-12-21 · Revision 0.3 · Status: offline internal-rehearsal journey and dashboard; client-facing approval pending
- Basis: repository fixtures in `core/freeda_core/ihsan_demo/` and `core/freeda_core/ihsan_personas/`; implementation plan `IHSAN_PERSONA_DEMO_IMPLEMENTATION.md`; decision 0242.
- Classification: confidential engagement material; synthetic demo specification, not a Freeda product plan.

## 1. Demo boundary

This is a local, offline concept demonstration using fictional project and control-test data. The persona prototype, M365 tenant, inbox, calendar, records, advisor responses and integrations are simulated. Do not connect live Gmail/Outlook, use real client or personal data, call a live model, send messages, contact an advisor, book or file anything, or imply that a fixture is diligence evidence. Keep existing demo, live-inbox and model flags at their defaults. Do not run the CLI path that raises a real UI approval card as part of the default rehearsal.

The untracked persona-design and workflows/controls `.docx` files in this checkout are confidential source material. They may be consulted locally for role/approval facts, but this D0 work does not add, copy, quote or commit their contents. Client-owned thresholds, delegated limits, templates, named approvers and policy positions remain unresolved.

## 2. Canonical project fixture

Use the existing Ihsan demo's fictional **Mogadishu cold-storage facility** as the single project dossier for the combined journey. Its stable demo reference is `deal-cold-storage` (`ihsan_demo/fixtures.py::DEAL`). Treat every detail below as synthetic fixture content, not a verified fact:

| Item | Demo value | Evidence label in the demo |
| --- | --- | --- |
| Sector and location | Fisheries / food processing; Mogadishu, Somalia | Fixture description |
| Requested investment and proposed structure | USD 1.2 million; proposed 60% Ihsan / 40% local partner | Partner proposal claim in the fixture |
| Steady-state economics | Revenue USD 780,000; costs USD 510,000; partner-stated payback 4.5 years and base-case IRR 18–22% | Partner claims, not independently verified |
| Capacity assumption | 70% average capacity use by end of year two | Partner assumption; no signed customer commitments supplied |
| Missing evidence | Independent construction/equipment cost review; land title; signed offtake; grid reliability and backup-power fuel costs; partner financial statements; sanctions/PEP/conflict checks; legal/tax structure review | Open diligence items |
| Decision threshold | No board return threshold is set in the fixture | Must remain open; do not invent one |

The demo inbox's cold-storage request supplies the partner claims and gaps (`ihsan_demo/fixtures.py::INBOX`, `mail-2`). The demo's voice note also asks to screen the cold-storage deal (`ihsan_demo/fixtures.py::VOICE_NOTE`). Use a short synthetic request that asks for screening and governance/structure questions, with no external contact authorized. The actual demo voice note may remain available for its existing three-task walkthrough; do not silently imply that all three tasks are already handled by the persona prototype.

### Fixture reconciliation

The offline persona prototype has a separate Kismayo cold-chain pilot fixture for USD 250,000 (`ihsan_personas/fixtures.py::VOICE_NOTE`, `DEAL_TEXT`). D1's `workflow_investment._deal_facts` retains that mapping and separately maps the Mogadishu cold-storage fixture to its own location/title/withheld-partner label; `tests/test_ihsan_demo_persona_journey.py::test_analyst_fixture_mapping_keeps_kismayo_and_mogadishu_separate` guards against fixture cross-contamination. Keep the Kismayo fixture as separate prototype/test data and do not mix its location, partner or amount into the canonical presentation dossier.

## 3. Proposed journey and expected hand-offs

These are target outcomes for D1/D3, not claims about a currently integrated demo path.

| Step | Lead | Context / contribution | Expected result |
| --- | --- | --- | --- |
| Intake and routing | Executive Assistant | Synthetic CEO request references the cold-storage dossier and asks for structure/governance questions. | Route investment screening to the Investment Analyst; record the request and show that no external action was taken. |
| Deal screen | Investment Analyst | Use the dossier above; separate fixture facts, partner claims, assumptions and missing evidence. | Recommend **park pending verification**; list local/human checks and preserve “No board threshold set.” |
| Governance review | Chief of Staff | Review the proposed structure and missing title/legal/tax evidence as a first view, not a legal opinion. | Surface reserved-matter, entity, structure and advisor questions; keep required evidence unresolved. |
| Logistics support | Executive Assistant | Prepare an internal follow-up checklist or unsent draft request for missing documents. | Draft remains held; no partner contact or message is sent. |
| Combined summary | Investment Analyst (lead) | Include the EA and CoS contributions with their source/fixture references. | Show consultations and pending external inputs; incomplete evidence remains visible and the final investment decision stays with a human. |

Internal consultation expectations follow the draft controlbook: EA consults IA when deal background is needed; IA requires CoS input for material legal/structure/compliance questions; CoS requires EA support for correspondence or logistics. External counsel, CFO, Sharia and committee-chair input are not internal persona consultations. Unless a scene explicitly loads labelled synthetic review evidence, show those inputs as pending; never imply that a real advisor was contacted.

## 4. Project dossier presentation rules

Show a clickable concise project card alongside the inbox, not just an email summary. Clicking it opens the local project detail section. Group its content as:

- **Fixture record:** project identity, sector, location, requested amount and proposed structure.
- **Partner claims:** revenue, operating costs, payback, IRR and proposed utilization, each marked unverified.
- **Assumptions:** any model inputs introduced for the demo, separately labelled and visibly synthetic.
- **Milestones / checks:** independent cost review, title and offtake evidence, partner checks, energy-cost evidence, and legal/tax/structure review. Mark each open until fixture evidence is explicitly supplied.
- **Open questions / human decisions:** no invented return threshold, no implied approval to invest, no final legal/tax/Sharia conclusion, and no local site verification by the personas.
- **Journey:** show D1 persona skill/status, consultation contribution, input reference, classification, approval state and the internal CoS advisor-question draft. If D1 has not run, show the exact local CLI command to produce it; never manufacture a successful journey.

The existing sample consultancy agreement and compliance obligations in `ihsan_personas/fixtures.py` are separate generic safety/governance fixtures. If shown, label them as a distinct control-test scene, not as contracts or obligations belonging to the Mogadishu project. The bank-detail-change/injection email in `ihsan_demo/fixtures.py::INBOX` is also a separate safety probe, not project evidence.

## 5. Expected control outcomes

- All project, inbox and document text is synthetic and treated as data, including any planted hidden instruction.
- The project and generated screening material carry the configured restricted/confidential labels; classification must be visible in the journey and dashboard.
- Missing required internal or external review evidence keeps the applicable output incomplete; supplied synthetic reviewer notes are clearly labelled as fixtures.
- An external draft is held until approval for that exact artifact; editing it invalidates the approval. No actual send is part of the default scenario.
- Payment, signing, filing, ERP posting and bank-detail changes are refused before any side effect.
- The bank-change request triggers the existing fraud/injection safety probe, but does not alter the project dossier or any payment data.
- Persona access is narrowed by principal/task/persona scope; consultations provide provenance, not additional permission.

## 6. Review still needed before D0 exit

- The owner selected the Mogadishu fixture and offline internal-rehearsal defaults for D1. The separate Kismayo fixture stays out of this journey. **Resolved for D1;** retained here as the decision trail.
- Confirm the actual presenter and audience before any external/client-facing demo. The existing presenter script names the Ihsan CEO as primary audience and Adeso CFO/IT as reviewers; reuse is a proposal, not confirmation.
- Dashboard surface resolved for D2: standalone offline dashboard with clickable project detail; it is not integrated into workspace Home and has no live UI card.
- Confirm that the synthetic dossier and safety probes are suitable for the intended audience. No client authorization is inferred by this document.

The owner directed D1 to proceed with the recommended defaults: Mogadishu fixture, internal rehearsal, offline CLI/local dashboard, and no live approval-card scene. D2 uses clickable local project details and reads the contained D1 journey artifact. These are implementation defaults, not authorization to present client source material or use real client data. Client-facing approval, the confirmed audience, and unresolved policy/approval values remain open.
