# 0227: Launcher orb — minimize, first-click passthrough, dismiss-first click

- Date: 2026-12-17
- Status: accepted
- Source: the external agent's work in `~/Downloads/claude-workspace-home-modal-improv`,
  ported at the owner's request

## Question
The big orb's only control was Close, and the first click on a non-key window only focused
it, so acting took two clicks and there was no way to tuck the orb away without quitting.
How should the launcher behave?

## Finding
- pywebview's `WKWebView` subclass does not implement `acceptsFirstMouse:`, so macOS spends
  the first click making the window key. `mini_orb.enable_first_mouse` patches the WebKit
  host for the "Freeda" and "Freeda Launcher*" windows only.
- The orb page had a single close button; the state dots and layer buttons were always
  visible (dev controls showing in normal use).
- The launcher stacked the big orb to the front on every layout change, so hiding it would
  be undone on the next stack pass.

## Consequence
- `mini_orb`: a `_minimized` set and `set_minimized` (stacking skips a minimized widget),
  `hide_panel` / `dismiss` / `orb_click` (dismiss-first: box, then fan), and
  `enable_first_mouse` (called once at startup).
- `orb_widget.py`: Minimize (**M**) and Close as icon buttons; the state dots and layer
  buttons are hidden by default (press **T** for dev controls); a click on empty stage
  closes the fan; `is-mobile` hides Minimize. The local `orb_widget_gemini.py` gets the
  same page, but it is gitignored (`.gitignore:43`) so it is updated, not committed.
- `freeda.py::_minimize_orb`: with the launcher running (`full`/`dashboard`) the big orb
  is hidden and the launcher stays (the fan's Freeda marker restores it); with no
  launcher (`freeda wake`) it minimizes to the Dock. Wired through `assistant.minimize`.
- Home HTML fix: `spec.links` is a **function**, so `spec.links.length` was always `0` and
  the "Linked" section never rendered; it now calls `spec.links()` once and checks the
  result.