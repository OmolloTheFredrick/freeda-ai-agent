# 0076: Give the fan a Freeda marker, and both orbs one Dock icon

- Date: 2026-11-27
- Status: accepted
- Source: owner request — "the mini orb and the orb sharing that same dock
  icon. Add an app icon in the fan out apps to launch the larger orb, show it
  if it's not in the foreground like the other apps. It should be the same
  Freeda face icon as the one in the docks."
- Phase: Phase 5 orbs

## Question

The launcher's fan has one marker per fan app. How does it get a marker for the
*big* orb — the standalone launcher or the dashboard orb — that wears the
launcher's own Dock face and behaves like every other marker (raise it when it
is up, start it when it is not)? And how do the two orbs stop the Dock showing
two Freeda tiles?

## Finding

- The fan markers are the `RADIAL_APPS` entries in the page (`mini_orb.py`,
  `_PAGE`); a click calls `runApp(id)` -> `Api.run_app` -> the host's
  `open_mini_app` (`freeda.py`). A new entry `{ id: 'orb', name: 'Freeda',
  ... face: true }` adds the marker and reuses that route.
- The big orb is `freeda.py` itself without `--mini`. `_orb_pids()`
  (`freeda.py`) walks the same process table the other markers use, skips
  `--mini` (this launcher) and its own pid, and counts any other `freeda.py`
  invocation — a bare orb, `--full` or `--dashboard` (those contain a big orb).
- `open_mini_app("orb")` (`freeda.py`) raises this process's own orb
  (`orb_window`, the dashboard) or a standalone one (`_raise_mini_app`), and
  starts `freeda.py` (`_start_mini_app("orb", "freeda.py")`) when neither is up.
  `mini_app_states()` publishes the marker's `open`/`front` from the same
  `_app_state` the other markers use.
- `_launcher_face_uri()` (`freeda.py`) reads the same file the Dock identity
  uses (`FREEDA_IDENTITY.icons`), downscales it (Pillow, 128 px) and hands the
  data URI to `mini_orb.configure_face`, so the marker's face and the Dock tile
  cannot drift. The marker falls back to a drawn orb glyph when there is no icon.
- One identity: `MINI_IDENTITY` becomes `FREEDA_IDENTITY`, adopted for both the
  `mini` and `orb` wake modes (`freeda.py:main`), so the Dock holds one Freeda
  tile with the Freeda face instead of the launcher face beside the big orb's
  Python rocket.
- Bug found while verifying: the page is a template and the host substitutes
  `__FREEDA_FACE__` everywhere (`mini_orb.py:2230`), which also rewrote the
  guard's own literal `'__FREEDA_FACE__'` (`mini_orb.py:1036`). With a face
  configured the guard became `window.FREEDA_FACE !== '<the face>'` — the icon
  compared with itself — so it always chose the drawn fallback and the face
  never showed. Seen live: the face probe read `window.FREEDA_FACE` at ~36 KB
  while the `const` it fed was empty. The guard now matches by shape
  (`/^data:image\//`), which the substitution cannot rewrite.
- **UNKNOWN:** the marker's pixels on the owner's screen. The page tests prove
  the substitution rewrite and the shape guard; they cannot prove the rendered
  image.

## Consequence

- The fan gains a Freeda marker that raises or starts the big orb like any other
  marker, wearing the launcher's Dock face cropped to the marker circle.
- Both orbs adopt one Dock identity, so the Dock holds a single Freeda tile.
- Not behind a flag: the marker is additive and the identity rename is cosmetic;
  the single/`mini` page is otherwise unchanged.
- Tests `tests/test_mini_orb_face_app.py`. The face guard is a shape test, with a
  regression (`test_an_injected_face_does_not_rewrite_the_guard_that_reads_it`)
  that fails on the pre-fix sentinel. Full suite 884 -> 885 on 2026-11-27.
- Acceptance is the owner's click.

## Verification

- `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` -> 885 passed on
  2026-11-27 (`d4b90f4` + the regression guard).
- `... -k test_an_injected_face_does_not_rewrite_the_guard_that_reads_it` ->
  fails on `cdaa6df`'s `mini_orb.py` with the self-comparison, passes on the fix.
- Commits: `cdaa6df` (marker + one identity), `d4b90f4` (shape guard).
- Live (2026-11-27, `FREEDA_MINI_SPLIT=1 .venv/bin/python freeda.py --mini`): the
  fan's Freeda marker showed the avatar face as a 30 px `<img>` from the 128 px
  icon, with no `__FREEDA_FACE__` left in the document. A posted click started a
  standalone orb (`[apps] opened orb (pid 13192)`); the next click raised it
  (`[apps] raising the big orb (pid 13192)`) with still one orb process. Both
  processes reported `Freeda` / `ai.freeda.mini` / `Freeda.app` through
  `NSRunningApplication`, so macOS groups them into one tile.
- The first click in the surface window is swallowed as window activation (the
  usual macOS first-mouse behaviour, shared by every marker); the second click
  acts. This is not specific to the Freeda marker.
- **UNKNOWN (still):** whether the Dock actually merged the two tiles into one —
  the Dock was auto-hidden and could not be photographed; the shared identity was
  confirmed by `NSRunningApplication`, not by looking at the Dock.
