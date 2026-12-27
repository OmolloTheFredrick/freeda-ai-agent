# 0251: the project session row follows the active conversation

- Date: 2026-12-24
- Status: confirmed
- Source: the owner switched the code-mode session pointer to "Default Session",
  restarted the workspace, and still saw only the newest "Hi Freeda?" row.

## Question

Why did switching `code_backend.conversation()` to a conversation titled
"Default Session" not make it appear in the project's session list, and what
should the single per-folder row follow?

## Finding

- `code_backend.conversations_in` (`app/freeda_app/runtime/code_backend.py`)
  returns the Default Session (`c-1795591061-5ea1b1`, 1288 turns) but sorts by
  `updated`, so the older conversation was second.
- `workspace.weave_code_conversations` (`app/freeda_app/surfaces/workspace.py`)
  listed only `conversations[:1]` (the newest), hiding the older active
  conversation. Phase 3's one-project-session-per-folder rule stays.
- The improved bridge auto-opens the row titled "Default Session" when it is
  present; when absent it listed the newest row instead. Opening that row ran
  `open_project_session` -> `adopt_conversation`, which wrote the pointer back
  to the resumed chat (`~/.freeda/code_backend.json`, mtime 17:06:49).

## Consequence

- `weave_code_conversations` now sorts the active conversation first when the
  listed folder matches `code_backend.folder()` and the pointer names a
  conversation in the list; otherwise the newest still wins. One `conv:` row
  per folder is unchanged.
- With `conversation = c-1795591061-5ea1b1`, the project row is
  `conv:c-1795591061-5ea1b1` / "Default Session" / 611 assistant turns.
- Test: `test_project_listing_prefers_the_active_conversation`
  (`tests/test_sessions.py`).
