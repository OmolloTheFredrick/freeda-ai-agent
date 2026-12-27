# 0232: Ihsan persona controlbook normalization

- Date: 2026-12-20
- Status: confirmed
- Source: Ihsan persona-controlbook implementation task

## Question

How should the three complete Ihsan persona designs be normalized into implementation inputs without turning personas into permission boundaries, collapsing distinct approval routes, or inventing missing client controls?

## Finding

- Freeda already separates modes from model tiers in `freeda.modes.json`: the top-level `models` list contains slots such as `base`, `main`, `deep`, `fast` and `utility` (lines 7-17), while the top-level `modes` object contains permission/tool profiles such as `chat`, `work`, `research`, `review` and `voice` (line 18 onward).
- The existing Ihsan demo already models the three-level authority shape in code: unknown actions default to Level 3/deny, Level 2 is held for approval, and Level 3 is refused even when an instruction claims approval (`freeda_core/ihsan_demo/policy.py` lines 1-8 and `DEFAULT_LEVELS` lines 27-58).
- The complete persona designs contain **53 skills**: 14 Executive Assistant (`EA-1` through `EA-14`), 17 Investment Analyst (`IA-1` through `IA-17`) and 22 Chief of Staff (`CoS-1` through `CoS-22`). Their source ordering and names are now enforced by `tests/test_ihsan_controlbook.py`.
- The three designs contain the same consultation matrix. It is therefore not UNKNOWN: it is normalized in `IHSAN_CONTROLBOOK.md` §5 and encoded per skill in `controlbook/skills.json`.
- Approval cannot be represented as one generic CEO approval. Examples encoded in the inventory include CEO then Adeso CFO for models; sharia lead, CEO, CFO, investment-committee chair, committee and board for investment memos; chair and secretary for minutes; auditor involvement for related-party/grant work; and business manager plus CEO for SOPs. The skill schema therefore has an ordered `approval_chain` as well as a primary `approval_owner`.
- The backup-approver rule is partly specified: the investment-committee chair may approve only board-delegated Level 2 investment actions while the CEO is unavailable, with same-day reporting to the CEO. The exact delegated actions and limits remain UNKNOWN until the delegation of authority is agreed.
- Several control inputs remain absent or blank: the complete authority matrix and stage requirements in the missing controls document, board thresholds, approved parameters, templates, priority contacts, briefing-time conflict resolution, entity/jurisdiction obligations, travel preferences, research-source budget and ERP selection. These are recorded as open questions rather than filled in.
- The existing proposal lists asset and insurance among the group registers (`docs/ihsan/IHSAN_FUND_PROPOSAL.md`, §8), so `asset-register` and `insurance-register` are included in the controlled-record inventory even though their detailed field ownership remains open.

## Consequence

- Personas are versioned behavioural configuration, not new modes. Effective permission remains `principal ∩ mode ∩ task/agent grant ∩ classification`; a persona can never widen it.
- `docs/ihsan/IHSAN_CONTROLBOOK.md` is the human-readable normalized draft. It is not approved operating policy.
- `docs/ihsan/controlbook/personas.json`, `skills.json` and `registers.json` are the machine-readable inventory: 3 personas, 53 skills and 23 controlled records.
- `docs/ihsan/schemas/persona.schema.json`, `skill.schema.json` and `register.schema.json` define the initial implementation-input schemas. They are inventory/configuration schemas, not yet an executable runtime format.
- Build waves follow the source phases and are grouped as `wave-1-launch` (18), `wave-2-core` (22), `wave-3-erp` (10) and `wave-4-full-ops` (3). They are a review baseline, not a ratified delivery plan.
- Where a single approval owner or ordered chain would overstate the source (for example no standalone approval, quarterly review rather than approval, or separate valuation/exit routes), the inventory uses `none` or `output-dependent` and preserves the nuance in notes instead of inventing a chain.
- Until the missing controls material is supplied, Level 2 actions without a defined approval route wait for the CEO, and no backup approval is assumed.
