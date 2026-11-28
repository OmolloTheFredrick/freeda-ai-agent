# 0100: The launcher fan carries the IDE and GitHub, spread on a wider arc

- Date: 2026-11-28
- Status: confirmed
- Source: owner request — "Can the Ide and github apps be added to the apps in
  the mini launcher. Add more spacing and spread in between the apps."

## Question

The mini launcher's orb fans out one marker per app. The IDE (`ide.py`) and the
GitHub app (`github.py`) were registered standalone apps (`apps.APPS`) but had
no marker. Which registry carries a marker, and how should the fan lay out now
that the set is larger?

## Finding

- The fan's markers are the `RADIAL_APPS` array in `mini_orb.PAGE`
  (`mini_orb.py`); a click runs `runApp(id)` → `Api.run_app` → the host's
  `on_app`, wired to `freeda.open_mini_app`.
- `open_mini_app` only starts an app named in `freeda.MINI_APP_SCRIPTS`; both
  `ide.py` and `github.py` have a `main()` and were already files beside
  `freeda.py`, so they fit the same launch shape as terminal and the players.
- `apps.APPS` and `freeda.MINI_APP_SCRIPTS` share ids, and
  `tests/test_app_tool.py::test_shared_apps_match_the_fan_registry` keeps them
  in step, so adding a marker means adding the app to both registries.
- The arc ran `-170°` to `-78°` at `radius = orb * 1.40`
  (`mini_orb.renderRadialApps`). With ten markers the neighbour gap would fall
  to about 33 px — the marker diameter — so the fan would read as a clump.

## Consequence

- `ide` and `github` are added to `freeda.MINI_APP_SCRIPTS`, to `apps.APPS`
  (so the `app` tool can open them too), and to `RADIAL_APPS` with their own
  hue, glow and glyph.
- The fan is spread on a wider arc at a longer radius: `-174°` to `-86°`
  (88° span) at `radius = orb * 2.05`. That keeps the neighbour gap near 46 px,
  a little wider than the eight-marker fan it replaces, and stays inside the
  380 px fan window's upper-left quadrant.
- Tests: `tests/test_mini_orb_fan.py` pins that the IDE and GitHub markers are
  present, that the live markers equal the shared apps plus Ask and the orb (no
  dead button), and that the arc and radius keep a clear neighbour gap.
- The window size (`MINI_RADIAL_SIZE`, 380) and the resting orb are unchanged.
