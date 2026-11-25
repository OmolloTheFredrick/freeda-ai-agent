# 0043: The fold line reads the step, not the attribution

- Date: 2026-11-25
- Status: accepted
- Source: desktop fold (decision 0042) regression seen live after the W16 Phase
  3.1 restart; `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` rev 17

## Question

After the desktop restart, a reloaded code conversation showed the backend/model
line as each turn's fold label (`OpenCode · <model> · N tools`) instead of the
step label. Why, and which line should the fold show?

## Finding

A finished code turn's transcript carries a `status` item whose label is the
attribution line, built server-side in `workspace.py`:
`_OpenCodeProjectService._assistant_status` (`workspace.py:4985`) returns
`OpenCode · <model> · <finish> · <N> tok`, and `_woven_items` (`workspace.py:4898`)
returns `name · model · N tool(s)`. Pre-Phase-3.1 those items only rendered as
the `turnAttribution` chip below the turn
(`git show 5e18a51:workspace.py`, status branch:
`turn.appendChild(turnAttribution(turn, it.label, it.detail))`).

Phase 3.1 then added `if (it.label) turn.dataset.foldLabel = it.label;` before
that chip, and `transcriptItemsFrag` uses `turn.dataset.foldLabel` as the fold
line (`workspace.py:3146`). So the attribution line became the fold label,
duplicating the chip. The live path never did this: `appendTurnAttribution`
(`workspace.py:2107`) appends the chip without touching the fold label, so a live
turn correctly reads `Reasoning`/`Responding`/`Completed`.

## Consequence

- The two attribution producers flag their item `"attribution": True`
  (`_assistant_status` and `_woven_items`); the idle-outcome status
  (`workspace.py` `mtype == "idle"`) does not, because that is a genuine step
  result.
- The client sets the fold label from a status item only when it is not an
  attribution: `if (it.label && !it.attribution) turn.dataset.foldLabel = it.label;`.
  The line still renders as the attribution chip below the turn either way.
- A history turn now reads `Completed` (or `Failed`, or the stored outcome), and
  `OpenCode · <model> · N tools` appears once, in the chip.
- Guarded by `tests/test_workspace_fold.py` (the status branch keeps an
  attribution off the fold label; `_transcript_items` flags both attribution
  producers and leaves a real outcome unflagged).
