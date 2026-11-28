# 0096: the IDE's Freeda panel reopens after it is closed

- Date: 2026-11-28
- Status: confirmed
- Source: owner — "For the IDE, why is the chat panel open even though I've
  closed?"

## Question
The Freeda chat panel in the IDE is closed with the Freeda toggle (or `L`), yet
it is open again the next time the IDE loads. Is the toggle broken, or is the
closed state not remembered?

## Finding
- The toggle is not broken: it adds/removes `body.nop`, and `body.nop #body`
  collapses the last grid column to `--pw:0px` (`ide.py:600`). Within one page
  life it hides correctly.
- The state is not saved. `toggleGit` persists `ide.git`, but the Freeda toggle
  (`ide.py:1131`, the `L` branch of `act`) only toggled the class.
- The existing store cannot persist anyway: `pywebview` loads `html=` content
  with a null origin (`loadHTMLString_baseURL_` with an empty URL,
  `cocoa.py:888`). A probe of the real page returned
  `localStorage: ERR:SecurityError`, `origin: null`, so `lsGet`/`lsSet`
  (`ide.py:1029`) fall back to the in-memory `__ls` and forget everything on
  reload.
- So every load (workspace reopen, IDE reopen, or process restart) starts with
  no `nop` class, i.e. the panel open.

## Decision
Save the view state beside the other Freeda state instead of in the browser:
`ide.Api.ui_get` / `ui_set` (`ide.py:558`/`567`) persist a small dict to
`~/.freeda/ide_ui.json`. The page's `setFreeda` toggle writes `freeda` (`ide.py:1128`),
and `load()` reads it back and applies it at boot (`ide.py:1261`). The embedded
page reaches these through `FreedaIDEHost` -> `ide_call`, so both names are
added to `WorkspaceApi._IDE_METHODS` (`workspace.py:7336`).

## Consequence
- Closing the Freeda panel now survives the page reloading and the process
  restarting. The toggle button's `on` state follows too.
- `~/.freeda/ide_ui.json` is a new, small state file; it contains no project
  data, only the panel flag (and room for more).
- Suite **996 -> 1000 passed** (2026-11-28). A live probe against the real page
  confirmed a saved `freeda=0` restores the closed panel, and toggling it open
  writes `freeda=1`.