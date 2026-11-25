# 0047: Narration folds into the turn; only the final reply stays a bubble

- Date: 2026-11-25
- Status: accepted
- Source: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` Phase 4 follow-up ("the desktop
  stacks narration bubbles"); follows decisions 0042 (desktop fold) and 0046
  (fold polish)

## Question

The phone shows a turn as one fold with a single reply bubble: in-between
narration appears while the turn runs and is folded away when the turn ends.
The desktop instead left every narration segment as its own reply bubble (the
`onEvent` path, the watched transcript, and history each created a bubble per
text part). How should the desktop decide which text part is the answer and
which is narration, given three renderers and no per-part id on the live path?

## Finding

- `appendText` grows one bubble, but every structural boundary used to merely
  reset tracking (`curText = null; curRaw = ''`): `toolStart`
  (`workspace.py:2302`), a new `appendReasoning` block (`workspace.py:2267`), and
  the `onEvent` notice branch (`workspace.py:3610`). The orphaned bubble stayed
  in `.turn`, so a code turn ended with a stack of narration bubbles.
- The `seq` a `text` event carries is **not** a part id. `WorkspaceApi._emit`
  stamps a fresh incrementing `_emit_seq` on every event (`workspace.py:7253`),
  so every streamed chunk has a different `seq`; a part boundary can only be
  read from the structure (tool/reasoning/notice/compaction between parts).
  `opencode.py:229-234` appends consecutive text chunks to the same block, so a
  part is a run of chunks between those events.
- Three renderers make text bubbles: the own-turn path (`appendText`), the
  watched OpenCode transcript (`liveTextStart`, keyed `text:<message>:<ordinal>`
  by `_part_key`), and history (`transcriptItemsFrag`, one `assistant` item per
  OpenCode text part from `_transcript_items`). `loadOlderTranscript` then moves
  a continuation's reply bubbles into the older page's turn, so a merged turn
  could keep two visible replies.
- The phone's rule (`index.tsx`): `ev.type === 'text'` writes `turn.stream`
  (the fold tail) and a `text` block; only `ev.type === 'reply'` writes the
  assistant bubble and drops the reply's trailing text block. So the answer is
  the last text part; earlier parts are fold content.

## Consequence

- **Own turn (Path B):** add `answerCard(text)` and `foldTextPart()`. Every
  structural boundary folds the current text into `.fold-body` as a collapsed
  `response` row and removes its bubble: `toolStart`, a new `appendReasoning`
  block, the notice branch and `codeCompaction` start. `finish` leaves the last
  bubble, so only the final response remains.
- **Watched transcript (Path A):** `liveFoldText()` folds this live turn's
  visible text part (checked by DOM ancestry so a seeded history bubble in
  another turn is never touched) into the body; called on a new text part, a
  thought, a tool, a notice or a compaction. `liveIdle` marks parts final so a
  stray delta cannot rewrite a finished bubble.
- **History:** `transcriptItemsFrag` precomputes which assistant items are
  narration (every assistant before the turn's last) and folds them; the
  older-page merge folds the older page's visible `.card-bot` reply before the
  newer work moves across.
- **Step count:** `answerCard` is tagged `data-narration`, and `foldWorkCount`
  skips it, so folding reply text into the body does not inflate the fold's
  `N steps` (which stays thoughts/tools/notices).
- **Residual:** within one continuous text part with no intervening tool the
  narration and answer stay one bubble (OpenCode merges them); that is the same
  as before and matches the phone, which only splits on `reply`.