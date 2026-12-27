# 0255 — The wave-2/4 systems of record: 14 registers added

- Date: 2026-12-27
- Phase/track: Ihsan engagement, controlbook reconciliation
- Status: confirmed

## Question

Decision 0254 left open: which systems of record do the wave-2/4 surfaces
(board packs, capital raising, impact, payments, payroll, people, procurement,
declarations of interest, sharia reviews, meetings, invitations,
communications, brand, governance library) write to? Inventing ids inside
skill entries was rejected; the registers need controlled design.

## Finding

The spec answers more of this than expected. Workflows §14's ownership table
explicitly includes **declarations of interest** (Chief of Staff, including
gifts and hospitality the CEO receives) — it was simply missing from the
controlbook. The remaining surfaces follow the spec's ownership logic:
payments/payroll/people/procurement to the Chief of Staff, capital raising and
impact to the Investment Analyst, meetings/invitations/communications/brand to
the Executive Assistant, board packs and the governance library to the Chief
of Staff.

Design choices worth recording:

1. **Reader sets follow the visibility matrix.** Payroll has the narrowest
   reader set of any register (personal files are Restricted; managers see
   only their own staff). Payments includes the two chairs because signatories
   must see what they release — but the CEO's own claims never appear in her
   approvals.
2. **The declarations-of-interest visibility contradiction is encoded as an
   open question on the register itself**, defaulting to the stricter reading
   (chief-of-staff and ceo only) until the CEO decides. The register notes the
   automatic exclusion rule: a declared interest removes the member from
   discussions on that deal.
3. **The scoped-access invariant applies**: every register with readers
   outside the three personas and the CEO now carries the controlled
   not-standing-access language in its access notes, satisfying the existing
   test that enforces this rule.
4. **The readers enum in register.schema.json was extended** with board-chair,
   board-member, company-secretary and sharia-panel. The schema predated the
   granular roles in users.json; these roles exist in the client pack and are
   needed for portal visibility. This is a controlled-schema widening, recorded
   here.
5. Versions: the original 23 registers stay 0.2.0; the 14 new ones are 0.3.0.
   Mixed versions are now the expected state and the test says so.

## Consequence

- `registers.json` now has 37 entries; every skill's `record_updates` resolves
  and the open questions invented-id-free. The 14 skills updated in 0254 now
  point at real controlled registers.
- Verification 2026-12-27: 238/238 ihsan tests pass; all 37 registers validate
  against the extended schema with zero errors.
- Remaining open control: register-level retention stays unspecified (the
  seven-year rule covers action/audit logs only) — a client input.
