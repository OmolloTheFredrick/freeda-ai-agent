# 0097: the IDE's Freeda panel ignores its pill once the git panel is closed

- Date: 2026-11-28
- Status: confirmed
- Source: owner — "When the git branch pill is off, clicking the chat panel pill
  only opens an empty panel to the right of the chat panel… the chat panel is
  visible regardless of the pills."

## Question
Why does the Freeda (chat) panel stay visible no matter what the Freeda pill
says, and why does an empty column appear to its right when the git panel is
closed?

## Finding
The IDE body is a four-track grid: files, git, editor, Freeda panel
(`ide.py:632`, `#body{grid-template-columns:var(--sw) var(--gw) 1fr var(--pw)}`).
Each panel is a direct grid child in that DOM order (`ide.py:790`–`823`).

Closing the git panel sets `body.nog`, which (a) collapses the `--gw` track to
0px (`ide.py:638`) **and** (b) sets `#gp` to `display:none` (`ide.py:716`,
shared with `body.nogit`). A `display:none` grid item leaves the flow, so the
survivors auto-place one track to the left: the editor (`#ed`) lands in the 0px
`--gw` track and the Freeda panel (`#fp`) lands in the wide `1fr` track, leaving
the `--pw` track empty at the far right. The Freeda pill only toggles `body.nop`
(`--pw:0px`), so it collapses the *empty* right track while the chat panel keeps
filling `1fr` — the panel is visible whatever the pill says.

A live pywebview probe (hidden window, real `ide.PAGE`, `getBoundingClientRect`)
measured it before the fix:

| state | editor | Freeda panel |
| --- | --- | --- |
| git off | x=237 **w=0** | x=237 **w=852** (in the 1fr track) |
| git off + Freeda pill off | x=237 w=1162 | x=237 **w=1162** (still shown) |

So the editor had collapsed to nothing and the chat panel ignored its pill.

## Decision
Pin each panel to its own track (`ide.py:637`):
`#side{grid-column:1}#gp{grid-column:2}#ed{grid-column:3}#fp{grid-column:4}`.
Hiding `#gp` now collapses its own 0px track and cannot move its neighbours.

## Consequence
- Git pill off: files | (0) | editor | Freeda panel — the editor takes the space
  and the chat panel stays in its 310px column. Freeda pill off: `--pw:0px`
  actually hides the chat panel. No empty column appears.
- Probe after the fix: git off → editor `w=852`, chat `w=310`; Freeda pill off →
  chat `w=0`.
- `tests/test_ide_layout.py` (3 tests) asserts the four distinct pins and that a
  hidden panel collapses its own track.
- Suite **1000 -> 1003 passed** (2026-11-28).