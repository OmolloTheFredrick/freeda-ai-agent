# 0144: The improved workspace opens on the Home view

- Date: 2026-12-04
- Status: accepted
- Source: owner request — "On start, the homeview view for the improved workspace
  should be displayed by default"

## Question

Should the improved workspace open on the chat thread or on the Home view?

## Finding

- The Home view is the `#homeView` overlay inside `<main>` (decision 0143),
  filled by `showHome()` through `bridgeCall('home_html')`.
- The page fires `pywebviewready` once the bridge is available
  (`workspace-improved.py:2439`), and also has a `load` handler
  (`workspace-improved.py:2445`). Either can trigger the first paint.

## Consequence

- On `pywebviewready` (with a `load` fallback and a short retry up to ~4 s),
  `bootHomeView()` calls `showHome()` once, guarded by
  `document.body.dataset.homeBooted`, so the workspace starts on Home with the
  chat one click away. Chats/Projects/Files hide it exactly as in decision 0143.
- If the bridge never arrives, the overlay stays hidden (`display:none`), so a
  static preview or a bridge-less render still shows the normal chat.
- Tests: the Home test in `tests/test_workspace_improved.py` also asserts the
  boot wiring (`bootHomeView`, the `pywebviewready` listener and the guard).