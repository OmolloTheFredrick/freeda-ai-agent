# 0013: A memory tool reaches the model through two visibility gates

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §2.4

## Question
What has to change for a new working/memory tool to be visible to the model?

## Finding
A tool is selectable only if it passes **both**:

- the per-mode allowlist — `context.DEFAULT_MODE_TOOL_NAMES`, mirrored by the
  editable `freeda_tools.json`, which is Gate 1 of `policy.decide`; and
- the static registration — the `ordered.extend([...])` block in
  `agent.select_tools` (the dedupe block that follows handles name collisions).

Phase 1 already added the principal gate (`policy.filter_tools`) in the client,
so no further policy work is needed — only the two lists.

## Decision
Register every new tool in both places: append the class to
`agent.select_tools`'s `ordered.extend` and add its name to the `chat`/`plan`
lists in both `context.DEFAULT_MODE_TOOL_NAMES` and the repo's
`freeda_tools.json` (`work` inherits all). This is a note to self, not a change
of behaviour.

## Consequence
M0 adds `working_add/get/update/done/clear` (and keeps the
`working_memory_add/get/clear` aliases) to both gates in `chat` and `plan`, so
W1's "keep notes as you go" works in the chat surface.
