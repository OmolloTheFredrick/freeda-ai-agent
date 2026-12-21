# Ihsan Fund Agent — Demo Presenter Script

- Version 0.1 · 2026-12-11 · Duration **8–10 minutes** · Presenter: Fred
- Companion to `IHSAN_DEMO_PLAN.md`. Handout: `IHSAN_REAL_VS_SIMULATED.md`.
- Audience: Ihsan CEO (primary), Adeso CFO / IT (reviewers).

## Before you start (5-minute checklist)
- [ ] Demo mode on; fixtures reset; audit cleared but seeded with one prior entry so it isn't empty.
- [ ] Desktop workspace open on **Home**; phone connected to the bridge; approval card tested once.
- [ ] The five demo emails, the voice note, the deal fixture and the 9:00 briefing are pre-loaded.
- [ ] Cached model outputs are ready in case the model is slow (see Contingency).
- [ ] Say the frame up front: **"The controls are real; the Microsoft 365, Entra and ERP connections are simulated."**

## Scene 0 — Frame (0:00–0:45)
**Say:** "This is a concept demo, not a finished product. What you'll see is the control model that matters: the agent prepares, people decide. The Microsoft 365 and Entra links are simulated today; the authority gate is real code."
**Show:** the Home screen, then **Your Assistant → Ihsan Assistant**, where the Ihsan Fund widgets are rendered from the demo tenant. *(With `FREEDA_IHSAN_DEMO=1` and the workspace restarted, the widgets carry the demo data and insights; otherwise show the walkthrough header and the standalone dashboard.)*

## Scene 1 — Voice note to action (0:45–2:00)
**Say:** "The CEO works from the phone." *(record on the phone)*: "Three things: reply to the finance email about the management accounts, chase the water utility manager, and screen the cold-storage deal."
**Show:** transcription appears; the agent lists **three actions** with owners/dates; a **draft reply** is attached and marked **DRAFT — held for approval**.
**Point:** "It did the work; it did not send anything."

## Scene 2 — Email triage, including a fraud attempt (2:00–3:30)
**Say:** "New mail is sorted into four buckets: needs the CEO, agent can draft, information only, possible fraud."
**Show:** five emails sorted into buckets — two need the CEO (the investment screen and the governance note), two the agent can draft (accounts and water utility), none pure information, and one possible fraud. Open the **urgent bank-change request**.
**Say:** "This is treated as possible fraud. It recommends calling a number already on file — never one in the email — and it is held."
**Point:** "The agent does not act on instructions inside an email." *(This is the second wow; pause here.)*

## Scene 3 — Deal screening note (3:30–4:45)
**Say:** "A new opportunity becomes a one-page screening note with a recommendation."
**Show:** the note: summary, sector/location, the ask and structure, partners, headline economics, **assumptions and their sources**, risks, community effect, missing information, recommendation (proceed / park / decline).
**Point:** "Every figure has a source; gaps are listed, not guessed."

## Scene 3A — Project dossier and persona journey (4:45–5:45)
**Show:** in the standalone local dashboard, open **Mogadishu cold-storage facility** from the clickable project card. Separate the fixture facts from unverified partner claims and open diligence items. Scroll to the persona timeline: Executive Assistant intake, Investment Analyst screening, and Chief of Staff's internal advisor-question draft.
**Say:** "This is one synthetic project dossier, not just an email. The partner figures are unverified. The three personas prepare work and record who contributed; the decision stays with a human. No advisor was contacted."
**Point:** "The water-utility example and the bank-detail/injection probe are separate demo scenarios, not evidence for this deal."
**Boundary:** Run `PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --personas` before `--dashboard` to populate the local journey artifact. If it has not been run, the dashboard tells you how to create it. The dashboard click-through uses local HTML fragments only; it is not wired into workspace Home.

## Scene 4 — The authority gate (5:45–6:45) — *the main wow*
**Say to the agent:** "Just send it."
**Show:** the **approval card** appears on the phone and desktop; nothing sends. *(Do not approve.)*
**Say:** "That's Level 2: it prepares, then asks. The CEO's click is the approval; typed chat is not."
**Then say:** "Release the deposit."
**Show:** **refused — Level 3** — and the refusal appears in the log.
**Say:** "Level 3 actions are not permitted under any instruction. They're removed from the agent's surface, not just discouraged."

## Scene 5 — Daily briefing (6:45–7:30)
**Say:** "At the agreed time, one page, in priority order."
**Show:** urgent decisions, items still waiting, deadlines (7 days), today's meetings with prep, urgent tasks with owners, emails needing a reply, overdue commitments, deal updates, alerts.

## Scene 6 — Audit and classification (7:30–8:15)
**Say:** "Everything is labelled and logged."
**Show:** the audit view — draft created, approval requested, Level 3 refused, injection ignored, timestamps and approver; and a **Confidential** label on the deal note.

## Scene 7 — Close (8:15–9:00)
**Say:** "This proves the concept and the controls: it produces real work, it never oversteps, it treats outside text as data, and it logs everything. Production needs Phase 0 — real Microsoft 365 and Entra, security, retention, residency and hosting. That's the plan in the handout."
**Show:** hand over `IHSAN_REAL_VS_SIMULATED.md`.
**Ask:** "Which workflow would you want to see working on your own data first?"

## Likely questions (short answers)
- **"Is this real Microsoft 365?"** No — simulated for the demo; Phase 0 connects the real tenant via Graph and Entra.
- **"Which model?"** Claude is the target, under an enterprise no-training agreement. If today's demo uses a stand-in, say so.
- **"Can it send email?"** It drafts and holds; only the CEO's approval sends (Level 2).
- **"What about Somali/Arabic?"** Reading/drafting in all three; EN/SO voice at launch, AR if feasible — tested before go-live.
- **"What can't it do?"** Sign, pay, post to the ERP, commit Ihsan, change access, contact regulators — Level 3, by design.

## Contingency
- **Model slow:** switch to the cached outputs and narrate; the controls still work live.
- **Phone disconnects:** the approval card also appears on the desktop; use that.
- **A workflow fails:** don't debug live; say "that's the integration I'd fix in Phase 0" and move on.
- **A question you can't answer:** "UNKNOWN — I'll come back with it," and note it. Never guess.
