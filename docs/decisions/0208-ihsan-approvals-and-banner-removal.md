# 0208: Wire the Ihsan Fund approvals card; remove the demo banner

- Date: 2026-12-16
- Status: confirmed
- Source: the owner asked to wire the hardcoded approvals too and to remove the
  demo banner.

## Question

How are the Approvals page's hardcoded "Ihsan Fund" count and card wired to the
demo, and what replaces the Home demo banner?

## Finding

- The Approvals page counted Ihsan Fund items as a literal: `countApprovals()` in
  `workspace_home_claude.html` returned `{…, ihsan: 0}` and, even though
  `window.__freedaApprovals` carries an `ihsan` key, it ignored it
  (`const a = …, p = …; return {…, ihsan: 0}`). The count card said `0` and the
  `#approvals-ihsan` card (`data-widget="ihsan-approvals"`) was a static mock
  ("No actions waiting…", "Reply to the auditor's FY accounts email — Approved").
- `workspace._approvals_counts()` returned `{"…", "ihsan": 0}` unconditionally.
- The demo banner lived in `wiring.banner_html` + a `<!--FREEDA_IHSAN_DEMO-->`
  marker in both Home pages, injected by `workspace._ihsan_demo_banner()`.

## Consequence

- `freeda_core/ihsan_demo/home.py` gains `approvals()` and `approvals_count()`.
  Both use `dashboard.collect()` (drafts, live cards, sent, audit) — **no inbox
  read**, so they are safe on the UI thread.
- `workspace_home_claude.html` wraps the approvals card body in
  `<!--IHSAN_APPROVALS_START/END-->`; `workspace._ihsan_approvals()` substitutes
  `home.approvals()` only when `FREEDA_IHSAN_DEMO` is on, and leaves the static
  card untouched when off. `_approvals_counts()` sets `ihsan` from
  `home.approvals_count()` (flag on), and the JS `countApprovals()` now reads
  `r.ihsan` (its summary names "Ihsan Fund item").
- The banner is removed: the marker is gone from `workspace_home_claude.html` and
  `workspace_home.html`, and `wiring.banner_html()`/`BANNER_ID` and
  `workspace._ihsan_demo_banner()` are deleted. `wiring.open_dashboard()` and the
  `--dashboard` CLI remain as the standalone fallback.
- Evidence: smoke with a temp `FREEDA_HOME` — flag off: no banner, the static
  approvals card is intact, all markers removed; flag on with a held draft: the
  draft appears in the approvals card and `__freedaApprovals.ihsan == 1`.
  `tests/test_ihsan_home.py` **7 passed**, `tests/test_ihsan_demo.py` passing,
  full suite **1,715 passed / 5 pre-existing failed**.
- Highest decision was 0207. This supersedes 0204 (the banner marker).