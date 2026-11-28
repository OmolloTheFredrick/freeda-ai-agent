# 0095: the standalone IDE and GitHub windows hang on close too

- Date: 2026-11-28
- Status: confirmed
- Source: owner — "make the close buttons on the standalone git and ide actually
  close the windows. They are hanging on close like the orb issue we fixed
  yesterday"

## Question
Do `ide.py` and `github.py` hang when their ✕ closes the window, and is the
cause the same one fixed for the large orb in decision 0089?

## Finding
- Yes, same cause. Both pages call `api.close()` through pywebview's `js_api`
  bridge (`ide.py:1108` `closeIDE`, `github.py:567` `$('cl').onclick`), and both
  handlers destroyed the window inside that call: `ide.Api.close`
  (`ide.py:557`) ran `close_terminals` / `chat_stop` then `win.destroy()`, and
  `github.Api.close` (`github.py:296`) ran `win.destroy()`.
- A `js_api` call runs on a worker thread and returns through the main run
  loop; destroying the window first stops that loop, so the non-daemon worker
  never returns and the process stays alive with the window gone.
- Verified with an off-screen pywebview probe that drives the real page's
  `window.pywebview.api.close()`: the old synchronous handlers left the process
  alive 12 s after the window closed (watchdog exit 3); the deferred handlers
  exited 0.

## Decision
Defer the destroy to a short `threading.Timer` in both apps, exactly as
`_close_all_soon` does for the orb (`freeda.py:1765`): `github.Api.close` hands
`win.destroy` to the timer, and `ide.Api.close` hands a closure that first runs
the existing terminal/chat cleanup and then destroys. A regression test
(`tests/test_app_close.py`) asserts neither destroys synchronously and that the
scheduled callback does.

## Consequence
- The ✕ closes both standalone windows cleanly. In embedded mode the IDE page
  never calls this handler — it calls the workspace's `closeIDE()` — so the
  overlay is unchanged.
- Suite **994 -> 996 passed** (2026-11-28).
- The README's troubleshooting note no longer lists the IDE and GitHub as
  UI-only prototypes.