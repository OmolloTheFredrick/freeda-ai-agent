# 0107: The owner is addressed as "sir" on Telegram

- Date: 2026-11-28
- Status: accepted
- Source: owner request from the phone — when he texts Freeda through Telegram,
  always address him (Fred) as "sir"

## Question

Which prompt does a Telegram turn from the owner actually carry, and where
should the "address him as sir" instruction live so it applies only there?

## Finding

- A Telegram turn runs `mobile_bridge.run_turn(text, ..., source="telegram",
  principal=<resolved>)` (`telegram_bridge._run_turn`). Telegram resolves the
  sender to a `Principal` (`telegram_bridge.principal_for` →
  `access.resolve_principal("telegram", ...)`), so the owner's Telegram turn
  carries `auth="telegram"` (non-local).
- Two owner-only strings from `freeda.prompts.json` are rendered into that turn:
  - `identity.blocks.owner`, prepended to the system prompt by
    `local_qwen_client._identity_block` (called at `local_qwen_client.py:2056`
    and `:2067`); it is skipped for `auth="local"`, so the owner at his own
    desk and the phone (which passes `principal=None`, `mobile_bridge.py:1427`)
    are unchanged.
  - `identity.notes.owner`, appended to the system prompt by
    `mobile_bridge._principal_note` from the module constant `PRINCIPAL_NOTES`
    (`mobile_bridge.py:452`, built from `prompts.values("identity.notes")`).
- `IDENTITY_BLOCKS` (`local_qwen_client.py:361`) and `PRINCIPAL_NOTES` capture
  the file at import, so a bridge restart is what makes an edit apply.

## Consequence

- Both owner strings now carry `I always address {name} as "sir"`: the leading
  block ("...my owner{where}. I always address {name} as \"sir\". If asked...")
  and the end note ("...I am warm and direct with them, I always address {name}
  as \"sir\", and I speak of Tasha..."). Only the `owner` entries change;
  `family`, `partner` and `other` are untouched.
- The deterministic "who am I" reply (`mobile_bridge._identity_reply`) is
  unchanged: it states who the person is, not how they are addressed.
- Scoped to the owner's non-local turns; today that is Telegram only. No flag.
- Verification: `tests/test_identity_prompt.py::test_owner_is_addressed_as_sir`
  asserts the phrase in both the block and the note; full suite
  `1034 passed` on 2026-11-28. A live Telegram pass is **UNKNOWN** until the
  bridge reloads the prompt.
