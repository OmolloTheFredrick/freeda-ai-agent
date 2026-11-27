# 0086: the orb's radial mode fan sets a single Freeda mode

- Date: 2026-11-27
- Status: accepted
- Source: owner request — port the improved orb page (`orb_widget_gemini.py`) into
  `orb_widget.py` and wire it to the live UI

## Question
The improved orb page (`orb_widget_gemini.py`, a richer rewrite of the live
`orb_widget.ORB_PAGE`) fans modes out radially around the orb, but its tokens
were presentation-only and it also carried an unused app-launcher half. What
should the fan switch, and how does a single mode it picks reach a turn on a
desktop whose orb only knows the (brain, work, code) toggles?

## Finding
- The live page `freeda.py` loads is `orb_widget.ORB_PAGE` (`freeda.py:65`,
  `freeda.py:1314`); both orb windows build it with `js_api=OrbApi()`
  (`freeda.py:2383`, `freeda.py:2931`), and `OrbApi` is `assistant.OrbApi`
  (`freeda.py:1915`).
- The desktop orb's turn routing reads only the toggles:
  `ask` computes `ctx.active_modes_from_toggles(s.m[...])` (`assistant.py:420`),
  and `ctx.winning_mode` maps the set to one mode. The toggles reproduce only
  chat / plan / work / code (`context.py:585`, `context.py:599`).
- The P5 modes research / review / voice / guest have no toggle shape, but the
  phone already offers exactly those plus the four base modes
  (`mobile_bridge.py:259`) and routes them through `modes_for` /
  `winning_mode`; `context.MODE_TIERS` (`context.py:199`) and
  `_MODE_TIER_PRECEDENCE` (`context.py:242`) already cover them.
- `context.toggles_for_mode` (`context.py:607`) already defaults an unknown or
  P5 mode to the chat toggles, so a single-mode writer needs no new mapping
  table; the mode name just has to be carried alongside the toggles.
- The page's canvas rendering is unchanged by the port: the only removed lines
  are the old prompt bar / chips / toggle-button CSS, HTML and their comments.

## Consequence
- `orb_widget.py` now carries the improved page (radial mode fan, compact
  prompt bar, collapsible hints). The fan's tokens are the eight modes the
  phone offers; a tap calls `OrbApi.set_mode`, and `renderModes(info)`
  highlights the active one.
- `assistant.B.ssm` is the single-mode writer: a base mode maps onto the
  toggles, a P5 mode records the name in `s.m['mode']` (toggles fall back to
  chat). `B._carried` and `ask` fold that name back into the turn's mode set,
  so a P5 mode the fan picks actually runs; `B.gm` reports the active mode so
  the fan can highlight it.
- `surface._write_desktop_mode` (`switch_mode`) uses the same writer, so a
  mode Freeda switches to lands on the orb fan exactly as a tap does.
- The base-mode path is unchanged: for chat / plan / work / code the carried
  name is already in the toggle set, so flag-off behaviour is byte-identical.
