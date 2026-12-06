# 0161: The Home card's orb is the mini orb

- Date: 2026-12-06
- Status: accepted (built 2026-12-06, `383c1c9`; glow blend follow-up in the
  2026-12-06 CHANGELOG entry)
- Source: owner asked to replace the spinning orb on the homepage with the one in
  the mini orb, keeping everything else

## Question
Can the workspace Home view's orb be the same implementation as the launcher's
mini orb, without changing the rest of the card?

## Finding
Three unrelated orb implementations existed:

- the Home card's inline canvas `#freedaOrbCanvas` with its own `drawOrbFrame`
  sphere/orbit code (`workspace_home.html`);
- the launcher mini orb's own page `mini_orb._PAGE`, already role-templated with
  an orb-only role (`mini_orb.ORB_PAGE`, `mini_orb.py:2405`);
- the workspace left dock's ported `Orb` module (`workspace.py`).

Useful properties found for the swap: the mini orb body is transparent
(`mini_orb.py:914-916`), so the Home card's existing halo shows through; the orb
draw uses `R = Math.min(W, H) / 3` (`:1359`) so it survives a non-square frame;
module import is stdlib-only, so importing `mini_orb` in `workspace.py` is safe.
Two things did not fit a card: `#wrap` pins the orb bottom-right (`:918`) and
`--orb` is a fixed 131px (`:912`).

The Home page is guarded as display-only — `test_home_html_is_the_static_homepage`
asserts there is no `<textarea>` on it. A hidden textarea (the IDE-page idiom)
therefore tripped that guard, so the orb document travels base64-encoded in a
`data-` attribute instead, decoded into the iframe's `srcdoc` by the page's own
script.

## Consequence
- `mini_orb.py`: new `orbcard` role — `IS_CARD`, `body.orb-card` class, CSS that
  hides `#panel`, `#radial-track`, `#radial-apps`, `#link` and `#name`, centres
  `#wrap`, and sets `--orb: 100%`; `ORBCARD_PAGE` added beside the other pages
  and to `_rebuild_pages`.
- `workspace_home.html`: the canvas is replaced by `<iframe id="homeOrbFrame">`
  (`pointer-events: none`, transparent) plus `<div id="homeOrbData"
  data-home-orb="…">`; the old `drawOrbFrame` block is removed and the wrapper's
  click (`activateTurn("What's on my calendar?")`) is kept.
- `workspace.py`: `_home_orb_page()` returns the base64 page (empty on failure so
  the view still renders); `home_html()` replaces `<!--FREEDA_HOME_ORB-->`.
- Tests: `tests/test_workspace_improved.py` gains two — the Home cards mounts the
  mini orb page byte-exact and keeps the click, with no canvas/`drawOrbFrame`/
  `<textarea>`; and the `orbcard` role is orb-only and centred.

## Open questions / UNKNOWN
- The card orb is decorative: it is not fed thinking/listening/speaking state.
  Wiring the live state is a follow-up (the parent could postMessage into the
  frame).
- Whether the mini orb page's hidden fan/panel initialisation has any cost inside
  the card is **UNKNOWN**; its role CSS hides those nodes, and the draw path does
  not need `window.pywebview.api`.
- No on-screen pass yet: the rendering is verified from `home_html()` output, not
  by looking at the window.