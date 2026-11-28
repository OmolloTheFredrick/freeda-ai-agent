# 0109: The owner is called "sir" in every Telegram reply

- Date: 2026-11-28
- Status: accepted
- Source: owner report from the phone (Telegram screenshot) — the bot said it
  "always addresses you as 'sir'" but then greeted him as "Fred"

## Question

Decision 0107 added the sentence `I always address {name} as "sir"` to the
owner's Telegram prompt, yet a real reply read "Fred, it's great to hear from
you" and only mentioned "sir" when asked about its prompt. Why, and how should
the instruction be worded so it is followed rather than reported?

## Finding

- The sentence was descriptive ("I always address Fred as 'sir'"), and the free
  model treated it as a fact about itself to report when asked, not as a rule to
  apply. The rest of the block also names him ("I am speaking with Fred... Fred,
  the owner"), so the model mirrored "Fred".
- Both owner strings come from `freeda.prompts.json`: `identity.blocks.owner`
  (prepended by `local_qwen_client._identity_block`) and `identity.notes.owner`
  (appended by `mobile_bridge._principal_note`). The note sits at the end of the
  assembled system prompt, so it has recency weight.

## Consequence

- Both owner strings now give an imperative with an example: *"I address him as
  'sir' in every reply (for example, 'Yes, sir.' or 'Right away, sir.'). When I
  greet him or speak to him I use 'sir', not his name."* The identity statement
  ("he is Fred, the owner") is kept, so a who-am-I answer is still exact.
- Only the `owner` entries change; `family`/`partner`/`other` are untouched.
- Verification: `tests/test_identity_prompt.py::test_owner_is_addressed_as_sir`
  now asserts the imperative ("address him as \"sir\" in every reply") and "not
  his name" in both strings; full suite `1034 passed` on 2026-11-28.
- A live Telegram pass is **UNKNOWN** until the bridge reloads; the strings are
  bound at import.