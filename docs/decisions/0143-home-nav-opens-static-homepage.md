# 0143: Home nav opens the static homepage in a display-only window

- Date: 2026-12-04
- Status: accepted
- Source: owner request — add a Home nav button above Chats/Projects, and wire
  `workspace_home.html` into a new window without the prompt input box.

## Question

How should the new Home nav item surface the static `workspace_home.html`,
given that the live desktop workspace is the improved preview?

## Finding

- The live desktop workspace is `workspace-improved.py` (running as "Freeda
  Workspace Improved.app"), which builds its page from `workspace_improvements.html`
  (`workspace-improved.py:76,3207`), not from `workspace.PAGE`.
- Its API `ImprovedApi` subclasses `WorkspaceApi` (`workspace-improved.py:3338`),
  so an opener added to `WorkspaceApi` is inherited by the live bridge.
- The page's inline handlers can call `bridgeCall` because `_BRIDGE_JS` exposes
  it on `window` (`workspace-improved.py:305`).
- pywebview permits `webview.create_window` while the GUI loop is running, and
  such a window is shown immediately (pywebview docs, checked via Context7 on
  2026-12-04).
- `workspace_home.html` is self-contained apart from Tailwind/fonts CDNs. It has
  **no `<textarea>` and no chat prompt input** — its `<input>` elements are task
  and reminder checkboxes — so displaying it as-is is already "without the
  prompt input box".

## Consequence

- `WorkspaceApi.open_home` (`workspace.py`) opens a **normal framed** window
  titled "Freeda Home" (`frameless=False`, so it keeps an OS close button; the
  page has no window chrome of its own). It loads `_home_page()` (reads
  `workspace_home.html` once, with a fallback message if missing), reuses the
  window when Home is clicked again, and clears the handle when it is closed.
- The Home button sits above Chats in `workspace_improvements.html` (the live
  page) and above the Chats/Projects tabs in `workspace.py`'s own left panel
  (parity for the base workspace).
- The Home window is display-only: no `js_api` is attached to it, and the page
  cannot send prompts.
- Tests: three added in `tests/test_workspace_improved.py` (button placement and
  wiring, the page has no textarea, and `open_home` creates once then reuses).