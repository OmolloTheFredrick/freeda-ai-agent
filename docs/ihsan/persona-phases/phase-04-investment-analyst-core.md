# Phase 4 — Investment Analyst core

- Parent plan: `../IHSAN_PERSONA_DELIVERY_PLAN.md`
- Status: offline representative implementation only.

## Build

1. Sector playbooks.
2. Market research workflow.
3. Financial model engine.
4. Stress tests/risk ratings.
5. Partner plan/claims review.
6. Due diligence tracker.
7. Memo and review pack.
8. Weekly pipeline report.
9. Deal tracking.

## Acceptance tests

- Fisheries model finds partner/independent cost gaps.
- Real-estate model includes contingency, sales/leasing plan and rental fallback.
- Capacity options are compared side by side.
- Planted arithmetic/unit/cost errors are found.
- Interest-bearing financing is flagged.
- Mining is declined.
- Unknown figures are not invented.
- Land-title dispute escalates immediately.
- Empty board thresholds produce the correct response.
- Stale deals appear in weekly reporting.

## Offline prototype evidence

The offline implementation includes deterministic sector-model structures, partner/independent scenarios, discount-rate outputs, deterministic finance/mining/board-threshold checks and cross-owner risk delegation. It is not a real `.xlsx` renderer or live Excel service.
