# 0108: Telegram renders a markdown table as a header line and bullets

- Date: 2026-11-28
- Status: accepted
- Source: owner request from the phone — apply proper formatting to messages on
  Telegram (screenshot showed a raw pipe-and-backtick table)

## Question

Why does a model reply that contains a markdown table arrive on Telegram as
literal `|` pipes and backticks, and how should it be rendered instead?

## Finding

- `telegram_bridge.to_html` converts a model's Markdown to the HTML subset the
  Bot API accepts (`_send` sends `parse_mode="HTML"`, `telegram_bridge.py:314`).
- Its old helper `_fence_tables` detected a GFM table and wrapped the whole
  table in a ```` ``` ```` fence, which `to_html` emitted as a `<pre>` block.
  The Bot API has no table markup, so the pipes and the cell backticks appeared
  literally in the monospaced block — exactly what the owner's screenshot shows.
- Bold, italic, inline code, links, headings, bullets and blockquotes were
  already converted; only tables degraded to raw text.

## Consequence

- `_split_row` parses one table row; `to_html` now detects `header + |---|---|`
  and renders the header as a bold `a · b · c` line and each data row as
  `• v1 — v2 — v3`. Each cell goes through `_inline`, so a cell's backticks,
  bold and links render instead of showing as Markdown source. Tables inside a
  ```` ``` ```` fence are still left verbatim.
- Telegram only; `assistant._to_html` (the phone's HTML bubble) is unchanged and
  keeps its real `<table>` support.
- No flag. The converter is deterministic, so it applies to every role's reply.
- Verification: `test_telegram_bridge.py` checks the header/bullet output and
  that a cell's inline code is rendered (`FAILURES: none`); full suite
  `1034 passed` on 2026-11-28. A live Telegram pass is **UNKNOWN** until the
  bridge reloads (the module is imported at bridge start).