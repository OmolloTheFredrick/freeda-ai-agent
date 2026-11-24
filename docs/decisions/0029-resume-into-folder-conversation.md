# 0029: A resumed session joins the folder's conversation

- Date: 2026-11-24
- Status: accepted
- Source: bug report — a mid-turn session switch split one turn across two conversations

## Question
When a native OpenCode session Freeda has never linked is opened (from the
project browser, the phone's drawer, or a resumed run), should it mint a new
Freeda conversation or continue the folder's current one?

## Decision
`code_backend.adopt` keeps the invariant the rest of the model already assumes
(0007: one project session per folder). A session already linked to a
conversation returns it unchanged. An unknown session now joins the folder's
current conversation (`_folder_conversation`: the one in use when the selection
is this folder, else the one remembered for it) and is linked there. Only a
folder with no conversation at all mints a fresh id. Callers that then run
`sync_native` import the native turns into that existing log, as before.

## Consequence
Resuming a stray session no longer creates a new `c-...`, so it no longer splits
an in-flight turn across two conversations or pulls its history into a
brand-new one. As a companion fix the conversation a turn starts in is pinned
for the whole turn (`local_qwen_client._code_turn_conv`), so a timeout retry
cannot log its reply to a different conversation than its live journal.
`adopt`'s `created` is now True only when the folder had no conversation to
join.
