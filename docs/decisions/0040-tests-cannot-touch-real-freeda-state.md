# 0040: The test suite cannot touch the real `~/.freeda`

- Date: 2026-11-25
- Status: accepted
- Source: bug — interrupting a code turn and sending the next prompt opened a new
  session instead of continuing the interrupted one

## Question

Why did an interrupt + follow-up prompt land in a brand-new conversation, and
what stops it recurring?

## Finding

The interrupted turn (`1a399bd1`, `c-1795591061-5ea1b1`, 13:51:32–13:57:07, ended
`APIError: the request was stopped`) started `pytest tests/ -q` in the background
at 13:52:48. During that run a new conversation `c-1795604017-94af76` was minted
at 13:53:37 and the real `~/.freeda/code_backend.json` was rewritten so the
folder map and current pointer both moved to it. The owner's next prompt
(13:57:37) then resolved `code_backend.conversation()` and followed the moved
pointer into the new conversation.

The mint was not a runtime bug in the workspace. Running the suite reproduces it:
`tests/test_mode_change.py::test_new_session_clears_the_chat_anchor` calls
`workspace.new_session()`, which reaches `assistant.Z.c.reset_session()`; with no
provider that calls `code_backend.new_conversation()` (`local_qwen_client.py:1702`)
— on the **real** `~/.freeda`, because `code_backend` resolves its paths from
`Path.home()` at import (`code_backend.py:42-66`) and only the `code_env` /
`isolated_transcripts` fixtures redirect them. `tests/test_code_native_c3.py` and
`_c4.py` similarly leaked `usage.jsonl` (`sid: t1`, `model: gpt-5`) and real
`locks/folder-*.lock` files. The turn pin (`_code_turn_conv`) correctly kept the
*in-flight* reply in the old conversation; nothing protected the *next* turn's
pointer lookup.

## Consequence

`tests/conftest.py` now runs `pytest_configure` to point every `~/.freeda`-rooted
store at a throwaway root *before* test modules import them
(`FREEDA_CODE_BACKEND_SETTINGS`, `FREEDA_CODE_SESSIONS`, `FREEDA_CONVERSATIONS_DIR`,
`FREEDA_LOCK_DIR`, `FREEDA_USAGE_LEDGER`, `FREEDA_LIVE_*`, `FREEDA_SESSIONS_INDEX`,
attachments/thumbnails/approvals/reasoning), and an autouse fixture keeps
`local_qwen_client.SHARED_CHAT` off the real home. `session_model.shared_chat_path`
is left on `FREEDA_HOME`, since tests point it at `freeda_home`.
`tests/test_state_isolation.py` asserts the stores never point at the real
`~/.freeda` and that `new_conversation()` writes the throwaway store. Runtime
semantics are unchanged: the folder conversation stays shared between surfaces,
so a deliberate "New session" (or a project switch) still moves both.