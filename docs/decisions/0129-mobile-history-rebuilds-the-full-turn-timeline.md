# 0129: Mobile history rebuilds the full turn timeline

- Date: 2026-11-30
- Status: accepted
- Source: owner clarification and mobile screenshots

## Question
How should the mobile chat show previous and future turn activity so it
matches the improved workspace's expandable timeline?

## Finding
`live_turn` journals each session's ordered `reasoning`, `text`, tool, route,
notice, brain-switch, and other event records. `_fold_journal` rebuilds those
records into ordered blocks, but `snapshot` only exposed the newest turn. Mobile
history instead rebuilt code turns from `code_backend` rows, which retain some
reasoning and tools but can omit the complete event order; regular chat history
did not attach the live journal at all. As a result, past mobile turns could
show counts without the underlying thought/narration/event foldables.

## Consequence
Expose a read-only per-session journal history and pair its turns with transcript
rows using the authored prompt after removing injected context and attachment
markup. Use the journal's ordered blocks and events to enrich mobile history for
code and regular chat modes. Keep the final completed answer in the formatted
response area by removing only the last completed text block from the fold;
retain in-between narration and all reasoning, tools, and events. Failed or
stopped narration remains in the turn fold and never becomes the answer.

When folding the full journal for an older turn, ignore subsequent turn headers
and attach delayed finish records only to the turn id they name. This keeps
history reconstruction read-only and correct across turn overlaps.
