# 0065: Smooth the launcher app fan by reusing markers and retracting fast

- Date: 2026-11-26
- Status: accepted
- Source: plan Phase 5 "smoother fan" in `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`.

## Question

What does "smoother fan" mean for the launcher's radial app fan, and what is the
smallest change that removes the visible jank?

## Finding

- The fan is CSS/JS inside `mini_orb.PAGE`; the large orb (`orb_widget.py`) has
  no fan. Opening calls `set_radial` -> `setRadial(true)` and resizes the native
  window (`mini_geometry`), while the markers fly in from the orb centre with a
  staggered `.48s` spring.
- `renderRadialApps()` rebuilt every marker (`root.textContent = ''`), and the
  window resize fires a debounced (150 ms) re-render while the entrance is still
  playing, so the new buttons snapped onto the arc and the entrance restarted.
- Closing removed `fan-settled` first, so the markers retracted with the `.48s`
  staggered entrance curve while the native window shrank immediately; the outer
  markers were clipped and lingered.

## Consequence

- `renderRadialApps()` now reuses the existing buttons when the app set is
  unchanged and only refreshes `--dx`/`--dy`/flip and the arc, so a resize can no
  longer restart the entrance (`mini_orb.py`).
- `setRadial(false)` adds a `fan-closing` class (short `.2s`, no stagger) and
  removes `radial-open` on the next frame, so the retract matches the window
  shrink.
- The entrance stagger and spring are unchanged. Guard:
  `tests/test_mini_orb_fan.py`.
- Assumption: "smoother" meant the open/close motion, not the arc spacing or the
  markers' look. If the owner meant layout, that is separate work.

## Restart path (for this surface)

The visible fan is not drawn by the workspace: `workspace.py` imports `mini_orb`
only indirectly and never renders `mini_orb.PAGE`. The fan is served by the
standalone **"Freeda Mini"** launcher (`freeda.py --mini`), so the change is only
live after that process is relaunched — restarting the workspace and the bridge
does not reload it.

Relaunch it under the project venv (`.venv/bin/python freeda.py --mini`); on
startup `macos_app.Identity.adopt` re-execs into
`~/Library/Application Support/Freeda/Freeda Mini.app` and carries the venv
`site-packages` on `PYTHONPATH`.

`freeda wake mini` is **not** a usable relaunch path right now: the `freeda` CLI
runs from its own pipx venv (`~/.local/pipx/venvs/freeda-cli`) which does not
have `pyttsx3`, so `freeda.py` dies at `import pyttsx3` (line 47) before it can
adopt the bundle. Launching with the project venv avoids that. (The `freeda` CLI
and the app venv diverging is a separate issue; recorded here only as the reason
for the manual launch.)
