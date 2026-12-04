# 0145: Thought-process step count follows the journal fold (mobile's rule)

- Date: 2026-12-04
- Status: accepted
- Source: owner report — the improved desktop and mobile show different
  "Thought process · N steps" counts for the same turns.

## Question

Why do the two surfaces disagree on the number of Thought-process steps, and
what should a "step" be?

## Finding

- The **desktop** counted DOM nodes it appends while streaming:
  `incrementThoughtCount` used `turn.thoughts.children.length`
  (`workspace-improved.py`), and `addEventBlock` adds a node for every event.
  Reasoning was accumulated into **one** node via a fixed key
  `'chat-reasoning'`.
- **Mobile** counts folded journal blocks: `splitTurnBlocks(...)` → `process`,
  rendered as `process.length` (`freeda-mobile/.../src/app/index.tsx`).
- The journal only records a subset of the desktop's events. Verified against
  `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl`: types present are
  `turn, finish, route, brain_switch, model, opencode_session, notice, reasoning,
  text, tool_start, tool_end, error, prompt_details`; `status`, `turn_start`,
  `done`, `mode`, `ide`, `activity_event`, `compaction`, `approval` are absent.
  `_emit` never journals `status`/`prompt_details` (`workspace.py:8173-8188`).
- Last two turns: `b3f156a9…` folded blocks = reasoning 11, text 9, route 1,
  event 2 (model, opencode_session), tool 13 → **mobile 23**;
  `1e1fe0c9…` = reasoning 5, text 3, route 2, event 1, tool 4 → **mobile 11**.
  The desktop's live nodes differed because reasoning collapsed to one and the
  UI-only events were counted.

## Consequence

- Adopt mobile's rule on the desktop: **a step is a folded content block** —
  reasoning, narration/text, `route`, `brain_switch`, `model`, `notice`,
  `opencode_session`. Tool calls stay in the separate Tool-calls fold.
- The UI-only rows (`turn_start`, `turn complete`, `status`, `mode`,
  `IDE activity`, `activity_event`, `context compaction`, `approval
  requested/closed`, retry/reconnect) still render but carry `data-step="0"`
  and are excluded by `incrementThoughtCount`.
- Reasoning now splits at each non-reasoning block (tool, narration, event), the
  same boundary the journal fold splits on, so a turn with 11 reasoning
  segments shows 11 rather than 1.
- Files: `workspace-improved.py` (`_BRIDGE_JS`) and
  `tests/test_workspace_improved.py`. The base `workspace.py` has no step counter
  (nothing to change); mobile already reads the fold, so the two surfaces now
  share one rule.