# 0078: Give the prompt box its own window

- Date: 2026-11-27
- Status: accepted (multi-window launcher is the default; `FREEDA_MINI_SPLIT=0` opts out)
- Source: owner report — the launcher was still jerky, and smoothness returned only
  when the prompt box was opened and closed; the owner proposed giving the box its
  own layer so it stops conflicting with the fan and the orb.
- Phase: 5 orbs, "smoother fan" (`docs/LIVE_TURNS_AND_CHAT_FOLDS.md`); follows
  decisions 0070 (frame change), 0075 (two-window split) and 0076 (fan marker).

## Question

After 0075 the orb sits in a window that never resizes, but the launcher still
jerked and the owner found that toggling the prompt box briefly restored
smoothness. What else moves, and does the prompt box need a window of its own?

## Finding

- The live launcher (pid 15435, started by `freeda wake mini`, `wake-20261127-150634.log`)
  printed `launcher orb only`, not `two-window launcher`: `FREEDA_MINI_SPLIT` was
  unset, so the single window — orb, fan and prompt box in one resizable frame —
  was still what the owner saw (`freeda.py` `_mini_split_enabled`).
- Even with the split on, the fan and the prompt box shared one "surface" window:
  `_want_surface()` returned `panel_open or radial_open` and `_place_surface()`
  resized that window for either. `#panel` carried a 150 px right margin
  (`mini_orb.py`) to stay clear of the orb and the fan in the same document.
- Toggling the box changed the rect, so `_place_single`/`_place_surface` took a
  real frame change instead of hitting the `rect == _last_place` early return —
  which is why the box toggle appeared to fix a stale frame.
- The fan and the box overlap when shown together: the fan markers reach
  ~181 px left of the orb centre while the card's right edge is 84 px left of it,
  and a webview does not pass clicks through transparent pixels. Two windows at
  the same screen point would swallow each other's clicks.

## Consequence

- The launcher now runs as three windows: a fixed 131 px orb window (0075), an
  app-fan window that paints only `#radial-track`/`#radial-apps`, and a
  prompt-box window that paints only `#panel` (card + quick input).
  `mini_orb.py` gains `panelwin`, `attach_panel`, `_place_panel`,
  `on_panel_loaded` and a `panel` page role; `freeda.py` creates
  `mini_panel_window` and `mini_panel_geometry()`.
- Because the two windows would overlap, the fan and the box are mutually
  exclusive in the multi-window launcher: opening one retracts the other
  (`refresh_panel`, `set_radial`). The single-window path keeps today's "both can
  be up" behaviour.
- The link line from the card to the orb is not drawn in the box window (there is
  no orb in it); it remains in the single-window launcher.
- The default flips in a second commit, as the flag rule requires; until then
  `FREEDA_MINI_SPLIT=1` opts in. After the flip, `FREEDA_MINI_SPLIT=0` opts out.
- Tests: `tests/test_mini_orb_split.py` is rewritten for the three windows —
  role separation, per-window routing, the orb never resizing, both extra
  windows hidden at rest, the flag-off single window, and mutual exclusivity.
- A review of the flag-off path caught a regression before the flip: `set_radial`
  routed its JS through `_js_surface`, which is a no-op unless split, so with
  `FREEDA_MINI_SPLIT=0` the fan would never open or close. It now goes through a
  new `_js_fan` (the fan window when split, the one window otherwise).

## Verification

- `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` → **885 passed** before the
  change, **890 passed** after. Commits: `9d0074e` (three windows, flag off),
  `33541d2` (default flip), `d7bfed9` (keep `setRadial` on the flag-off path).
- Live (2026-11-27): the launcher was restarted (`freeda exit`, then
  `.venv/bin/freeda wake mini`). `~/.freeda/logs/wake-20261127-163505.log` shows
  `[layout] three-window launcher (FREEDA_MINI_SPLIT)` (pid 22905) with no
  traceback after it, so the multi-window path runs. The on-screen look of the
  three windows is the owner's check.
- UNKNOWN: the first relaunch through the `freeda` on `PATH` (pipx, Python 3.13)
  died at `import pyttsx3`; the repo `.venv` launcher (Python 3.12) has the
  dependency. Not a change from this work.