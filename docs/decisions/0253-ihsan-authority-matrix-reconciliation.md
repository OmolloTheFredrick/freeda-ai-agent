# 0253 — Ihsan authority matrix reconciled against the client pack

- Question: does the controlbook authority matrix (rev 0.2, normalized 2026-12-20) match the client specification as revised through 26 December?
- Date: 2026-12-27
- Phase/track: Ihsan engagement, phase 0 (controlbook and discovery); master working plan task R1
- Status: confirmed

## Finding

The 0.2 matrix was normalized before the Build List's 26 December revision. Its open
questions still claimed the Workflows document was missing (it was supplied 2026-12-20 and
is now converted in `docs/ihsan/client-pack/workflows-and-controls.md`). Comparing against
`client-pack/developer-build-list.md` §13–16 and `workflows-and-controls.md` §4–6:

1. The three-level structure, the backup-approver structure and the per-persona level
   examples in rev 0.2 **match** the specification — no contradiction.
2. Missing level-3 actions now added: `access_bank_portal`, `schedule_payment`,
   `edit_erp_entries`, `delete_records`, `share_restricted_external`, `speak_for_ceo`,
   `final_legal_tax_sharia_opinion`, `change_security_settings`, `esign_document`.
3. Missing level-2 actions now added: `accept_or_decline_meeting`, `engage_consultant`,
   `post_reply_under_ceo_name`; `book_travel` gained its approver chain.
4. New top-level blocks encode what the matrix previously left in prose: `approval_routes`
   (all twelve routes from Workflows §5), `signatories` (three signatories, any two, the
   away rule, Adeso CFO excluded), `approval_ux_rules` (15-second undo, the 2+2-working-day
   chase rule, same-day reporting of chair approvals, see-before-you-approve, portal
   approval as sign-off, approve/sign/release as three distinct actions) and the level-2
   move rule (CEO only, after one month of reliability, never automatic).
5. The authority schema (`docs/ihsan/schemas/authority.schema.json`) was extended to admit
   these blocks; approver identifiers are kebab-case per the existing pattern.

Evidence: `docs/ihsan/controlbook/authority.json` rev 0.3.0 validates against the extended
schema (jsonschema, 2026-12-27); `pytest tests/test_ihsan_controlbook.py
tests/test_ihsan_personas_phases.py tests/test_ihsan_controlplane_upgrade.py
tests/test_ihsan_personas_controlplane.py` — 53 passed.

## Consequence

- Master working plan task R1 is partially done: the authority matrix is reconciled. What
  remains open in R1 is the BL §15 user-visibility matrix (who sees what) — that lives in
  the controlbook narrative/persona rows, not authority.json, and is a separate check.
- Genuinely open items stay open in `open_questions`: delegation amounts, backup-approver
  action list, travel-budget decision, fourth signatory, e-sign validity. These are client
  decisions, not developer choices.
- `FISH_AUDIO_TOKEN` note: test collection in a checkout without `.env` fails at import
  time; passing a placeholder variable is enough for offline tests. Unrelated to this work.
