# 0050: The phone tail must not fall back to the joined text

- Date: 2026-11-25
- Status: accepted
- Source: a phone screenshot of a desktop-originated live turn whose fold tail
  appended every narration part; corrects decision 0049's "no phone change"
  claim

## Question

Decision 0049 set `stream` to the trailing text part and claimed the phone needed
no change because `TurnProgress` already prefers `stream`. Yet a watched turn on
the phone still showed every narration part at once. Was the phone path actually
handled?

## Finding

- `TurnProgress` read `turn.stream || turn.text` (`src/app/index.tsx`). It does
  prefer `stream`, but `live_turn._fold_journal` sets `stream` to "" as soon as a
  tool/reasoning follows the text part (that part has finished and folds). In
  that window the `|| turn.text` fallback fired and drew the whole joined `text`
  -- every part -- so the tail grew instead of replacing in place.
- The server always sets `stream` (decision 0049); it is empty, not absent, when
  nothing is in flight. So the phone's fallback to `text` only makes sense for a
  pre-`blocks` snapshot, which never carries a live in-flight part.

## Consequence

- **Phone (`TurnProgress`)**: read `turn.stream`, and fall back to `text` only
  when the snapshot carries no parts at all (`blocks` empty) -- the older shape.
  A snapshot with parts and no in-flight text shows nothing in the tail; the
  narration is folded in the body, not appended to the tail.
- This is a tail-only fix; the adopted reply bubble stays gated on
  `adopted.status !== 'active'` (decision 0048), so no duplicate bubble returns.
- The phone needs a JS bundle reload (or a rebuild) to pick this up; the mobile
  bridge restart does not reload the phone's bundle.
