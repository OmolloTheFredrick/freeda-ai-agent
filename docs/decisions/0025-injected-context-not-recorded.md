# 0025: Injected context belongs to the turn, never to the recorded turn

- Date: 2026-11-23
- Status: accepted
- Source: report — `[Relevant memory]` kept showing up in the workspace and
  appeared twice after closing and reopening it

## Question
Why does the `[Relevant memory]` block keep appearing in the transcript, and
why does it duplicate after a workspace reopen, when extraction was already
made to ignore it?

## Finding
`assistant.ask` appended the block to the *user message* before handing the
messages to the client. Every code backend reads the last user message as the
owner's turn, so the block was written to the canonical conversation log
(`~/.freeda/conversations/*.jsonl`), recorded as the prompt→request mapping in
`~/.freeda/code_sessions.json`, and archived in the segment files. Two more
effects followed:

- the code-mode transcript then displayed the block as if the owner had typed
  it, and reopening the workspace re-read it from disk;
- `_run_opencode` injected its own retrieval block on top of the embedded one,
  so one turn carried the block twice;
- polluted turns were ingested into recall and resurfaced as episode matches,
  and the nested copies the earlier `extract.py` fix stopped producing were
  still on disk.

The earlier fix only stopped *new extraction* from learning the block. It did
not stop the block being recorded, displayed or replayed.

## Decision
- Add `freeda_core/inject.py` with the one definition of the injected headings
  (`[Relevant memory]`, `[Working memory]`, `[Handover from previous segment…]`)
  plus `strip()` and `request()`. `extract.py` now uses the same definition.
- The owner's turn is cleaned before it is recorded or shown:
  - `local_qwen_client._run_opencode` strips the caller's block and injects one
    fresh block into the model prompt only;
  - `_run_codex` / `_run_copilot` keep the block in the model prompt but pass a
    clean `record` to the agent;
  - `code_backend.append_turn` strips user turns at the log boundary, and
    `read_turns` masks rows written before this change;
  - `freeda_core/segment.normalise_turn` strips user turns before they are
    archived;
  - `freeda_sessions.describe`, `mobile_bridge.chat_history` and
    `code_backend.user_request` strip on read, so the session list and both
    chat and code transcripts show the owner's words.
- `retrieve.candidates` and `freeda_core/archive` drop or strip injected blocks
  from long-term items, episode snippets and raw turns, so old pollution no
  longer resurfaces when the archive is searched or expanded.

## Consequence
The block is still shown to the model for the turn that needs it, but it is
never stored as the owner's turn and never replayed into the next prompt. The
duplicate injection is gone, and the existing polluted rows are hidden on read
without a migration. `tests/test_inject_strip.py` covers the headings, the
hand-over, nested copies, log/append/read and segment normalisation. Full suite
388 passed (was 377).