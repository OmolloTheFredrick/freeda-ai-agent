# 0207: The Ihsan demo renders in Home widgets, not only the dashboard file

- Date: 2026-12-16
- Status: confirmed
- Source: the owner asked to wire the Home "Ihsan Assistant" section widgets to
  the demo data and insights instead of relying on the external dashboard HTML.

## Question

How does the demo put its data and insights on the Home page without changing the
Home when the demo is off, and without blocking the UI thread on live mail?

## Finding

- `workspace_home_claude.html` already had an **Ihsan Fund** section
  (`data-widget="ihsan-fund"`, `data-subview="ihsan"`) but it was a **static mock**
  (hardcoded counts, "refreshed 9:49 A.M. EAT", hardcoded deal/commitments/activity).
- `freeda_core/ihsan_demo/dashboard.py` `collect(tenant)` already gathers approvals,
  registers and audit; `workflows.triage`/`briefing`/`screen_deal` are deterministic
  and offline. `AuthorityGate()` has no audit sink by default, so rendering does not
  append to the audit log.
- `WorkspaceApi.home_html()` runs on the UI thread and the repo deliberately keeps
  Gmail off it (`workspace.py` keeps a 120 s inbox cache; "the UI thread never calls
  Gmail"). `LiveInbox` reads mail synchronously.

## Consequence

- New `freeda_core/ihsan_demo/home.py` `render(tenant=None)` builds the section body as
  native widgets from the tenant + workflows: priority counts, daily briefing, deal
  card, commitments/deadlines, risk watch, data-label counts and recent audit activity.
  Every value is HTML-escaped (live subjects are untrusted).
- `workspace_home_claude.html` carries `<!--IHSAN_FUND_BODY_START-->` /
  `<!--IHSAN_FUND_BODY_END-->` around the static body and `<!--IHSAN_REFRESH-->` in the
  header. `workspace.py` `_ihsan_fund_body()` swaps the region for `home.render()` only
  when `FREEDA_IHSAN_DEMO` is on; **with the flag off the markers are removed and the
  static design is untouched** (regression-tested).
- `home.render()` caches its body per demo root for 120 s so a live inbox read happens
  at most once per window, not on every Home refresh; `fixtures.reset()` clears it.
  Rendering stays read-only.
- Evidence: `tests/test_ihsan_home.py` **5 passed** (widgets present; flag-off static
  unchanged; flag-on demo data + live timestamp; untrusted subject escaped; render
  does not write the audit log); full suite **1,713 passed / 5 pre-existing failed**.
- The external `--dashboard` HTML is kept as a fallback; Home is now the presentation
  surface. **UNKNOWN:** the first render after the 120 s cache expires may wait on a
  live mail read on the UI thread; not measured.
- Highest decision was 0206.