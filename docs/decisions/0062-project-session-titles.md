# 0062: A project conversation can carry a stored title

- Date: 2026-11-26
- Status: accepted
- Source: the owner asked to name an existing project (code) session
  "Default Session" so it could be told apart from the others.

## Question

How can a project (code) session be given a stable, human title? The owner
reported that the session they were in had no name they could set.

## Finding

- A project conversation's title was **derived, never stored**. The project
  browser built its one row per folder from the first user turn:
  `workspace.weave_code_conversations` (`workspace.py:5756`–`5758`, before this
  change) and the mode-change card did the same in
  `workspace.WorkspaceApi._conversation_title` (`workspace.py:7734`).
- `code_backend.conversations_in` returned `conversation`, `updated`,
  `backends`, `session_ids` and `turns` only — no title
  (`code_backend.py:1001`). The registry row (`~/.freeda/code_sessions.json`)
  had no `title` field; `freeda_core.session_model.defaults` does not create one.
- Freeda's **chat** transcripts already solved this: `freeda_sessions.set_title`
  keys a title index by session id (`freeda_sessions.py:203`) and the sidebar
  reads it (`freeda_sessions.py:667`). Project conversations had no equivalent.

## Decision

1. `code_backend.set_title(conv, title)` stores a cleaned (whitespace-collapsed,
   80-char) name on the conversation's registry row via the existing atomic
   `patch`; an empty title clears it.
2. `code_backend.conversations_in` includes that `title` on each row.
3. Both display sites prefer the stored title and fall back to the first user
   turn when it is empty: `weave_code_conversations` (the project-browser row)
   and `_conversation_title` (the mode-change card).
4. No UI rename affordance was added; naming is done through this API for now.

## Consequence

- The owner's session `c-1795591061-5ea1b1` is stored as "Default Session" and
  the listing returns it.
- Tests: `tests/test_sessions.py` gains
  `test_project_conversation_title_prefers_the_stored_name` (stored name wins,
  clearing falls back). Suite 809 → **810 passed**.
- The stored title is optional, so existing rows and the first-prompt fallback
  are unchanged; no migration is needed.
