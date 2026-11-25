# 0049: A watched turn's bubble is its current part; `text` is every part joined

- Date: 2026-11-25
- Status: accepted
- Source: a desktop screenshot of a phone-originated live turn whose one bubble
  appended every narration part ("phone path.This is ..."); follows decisions
  0047 (desktop narration fold) and 0048 (phone remote-turn fold)

## Question

Watching a turn that started on another surface, the desktop drew all of its
narration into a single reply bubble that kept growing. Decisions 0047 and 0048
folded narration for the own turn, the watched OpenCode transcript, history and
the phone's adopted path, yet this path still appended. What is the correct
source for the bubble, and what should the fold body hold?

## Finding

- The desktop's adopted path (`workspace.py` `updateAdoptedLive`) set the bubble
  from `snapshot.reply || snapshot.text` (`workspace.py:1776`). `live_turn`'s
  `_fold_journal` joins every streamed text chunk into `text`
  (`live_turn.py:169-171`), so `text` is *all* parts concatenated with no
  separator -- the "phone path.This is" the screenshot shows.
- `stream` is documented in the gateway type as "live narration between tool
  calls, shown in the fold while a turn runs", and `TurnProgress` prefers
  `turn.stream || turn.text` -- but `_fold_journal` never set `stream`, so both
  surfaces fell back to the joined `text`.
- `paintAdoptedProgress` painted every block into the body, and a text block
  (`adoptedBlockNode`) became a full reply bubble (`workspace.py:1708-1713`), so
  the body repeated the narration too.
- The turn in the screenshot carried origin `phone` ("Freeda Mobile"), so it was
  the adopted path, not the own-turn path 0047 fixed. The current journal turn
  (`origin: workspace`) had the same shape: `text` 1390 chars, `stream` absent,
  34 blocks with interleaved reasoning/text/tool parts.

## Consequence

- **Server (`live_turn._fold_journal`):** set `stream` to the trailing text
  block's text -- the part still in flight -- and leave it empty once a
  tool/reasoning follows, because that part has finished and folds.
- **Desktop adopted bubble:** draw `reply` when the turn has ended, else
  `stream`; never the joined `text`. A new part (one that does not extend what is
  on screen) replaces the bubble in place; a continuing part only grows. Skip the
  write while this window drives the turn (`freezeProgress`, Path B), so the
  own-turn `appendText`/`foldTextPart` path is untouched.
- **Desktop adopted body:** a text block folds as a collapsed `answerCard`, and
  the trailing text block is left out of the body because it is the bubble's
  content -- so earlier narration folds instead of stacking.
- **Phone:** `TurnProgress` already prefers `stream`, so its fold tail now shows
  the current part and stops growing with the joined text, with no phone change.
- Residual: during a single text part the bubble grows (one part, correct); a new
  part replaces it, which is the requested "replace in place".