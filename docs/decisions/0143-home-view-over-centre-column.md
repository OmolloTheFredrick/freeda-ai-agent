# 0143: Home is an in-workspace view over the centre column

- Date: 2026-12-04
- Status: accepted
- Source: owner request — Home should replace the centre-column content with
  `workspace_home.html` as a new view inside the workspace, not open a window.

## Question

How should the Home nav item display the static `workspace_home.html`?

## Finding

- The live desktop workspace is `workspace-improved.py`, which builds its page
  from `workspace_improvements.html` (`workspace-improved.py:76,3207`).
- The centre column is `<main class="flex-1 min-w-0 flex flex-col relative">`
  (`workspace_improvements.html:871`); the session header, `#chatScroll` and the
  composer (`#composerInput`) all live inside it. The left sidebar
  (`#leftSidebar`) and right sidebar (`#rightSidebar`) are siblings.
- The page loads Tailwind 3.4.17 (`workspace_improvements.html:10`), so utility
  classes such as `nav-pill-active` work.
- `ImprovedApi` subclasses `WorkspaceApi` (`workspace-improved.py:3338`), so a
  bridge method added to `WorkspaceApi` is inherited by the live window.
- `_BRIDGE_JS` exposes `bridgeCall` on `window`, so the page's inline script can
  call it (`workspace-improved.py:305`).
- `workspace_home.html` has **no `<textarea>` and no chat prompt input** (its
  `<input>` elements are task/reminder checkboxes), so it is display-only as-is.
  It loads Tailwind and fonts from CDNs.

## Consequence

- A **Home** button sits above Chats/Projects in the sidebar; clicking it calls
  `showHome()`.
- `showHome()` lazily loads the page once via `bridgeCall('home_html')` into
  `<iframe id="homeFrame">` (set with `srcdoc`) and shows `#homeView`, an
  absolutely-positioned overlay **inside `<main>`** that covers the centre
  column (header, chat, composer). It is a new view in the workspace, not a
  separate OS window.
- Any other nav item (`Chats`, `Projects`, `Files`) calls `hideHome()`, returning
  the normal centre column. A delegated click listener does this for every
  `.nav-btn` except the Home button.
- `WorkspaceApi.home_html()` (`workspace.py`) returns `_home_page()` (reads
  `workspace_home.html` once, with a fallback message if missing). The Home view
  is display-only: no prompt box and no `js_api`.
- Tests: two added in `tests/test_workspace_improved.py` (nav/overlay wiring and
  the page has no textarea). Note this supersedes the reverted window approach
  (commit `bdf14b2`, reverted by `9f0246e`).