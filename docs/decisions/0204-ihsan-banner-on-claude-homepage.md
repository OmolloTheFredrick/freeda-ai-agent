# 0204: The Ihsan demo banner follows the Claude homepage

- Date: 2026-12-16
- Status: superseded by 0208 (the demo banner was removed on 2026-12-16)
- Source: merging `feat/workspace-home-improvements` into `feat/ihsan-demo`
  (commit `10c786e`), which regressed one test.

## Question

When `workspace_home_claude.html` becomes the default Home, does the Ihsan demo
banner still render?

## Finding

- `WorkspaceApi.home_html` injects the banner by replacing the literal marker
  `<!--FREEDA_IHSAN_DEMO-->` with `_ihsan_demo_banner()` (`workspace.py`,
  `page.replace("<!--FREEDA_IHSAN_DEMO-->", _ihsan_demo_banner(), 1)`).
- The marker existed only in `workspace_home.html` (lines 281–282). The default
  page is `workspace_home_claude.html` via `_HOME_PAGE_FILE`, and that file had
  no marker, so `home_html()` never inserted the banner in demo mode.
- Evidence: after the merge, `tests/test_workspace_improved.py::test_home_html_shows_the_demo_banner_only_in_demo_mode`
  failed (`'ihsanDemoBanner' not in ...`); the suite was 1700 passed / 6 failed
  instead of the 5 pre-existing failures.

## Consequence

- Add the `<!--FREEDA_IHSAN_DEMO-->` marker at the top of `<body>` in
  `workspace_home_claude.html`, matching the old page's placement; the injection
  replaces it with `""` when `FREEDA_IHSAN_DEMO` is off, so normal Home is
  unchanged.
- Evidence: suite returns to **1701 passed / 5 failed** (the same five), commit
  `b4534f6`.
- Highest decision was 0203.