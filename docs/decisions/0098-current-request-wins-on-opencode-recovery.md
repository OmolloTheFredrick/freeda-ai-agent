# 0098: Keep recovered OpenCode history separate from the current request

- Date: 2026-11-28
- Status: confirmed
- Source: incident `docs/INCIDENTS.md` 008; code review of OpenCode fresh-session recovery.

## Question

When OpenCode starts a fresh native session and Freeda replays prior conversation
material, how should old requests relate to the user's current request?

## Finding

Before this change, `OpenCodeAgent.run.build_prompt()` joined the hand-over,
working notes, replayed turns, retrieval block and current request into one flat
string (`freeda_core/coding_agents/opencode.py`). The recovery path could
therefore present an older task as if it were still active. Incident 008 records
the owner-visible case.

## Consequence

The adapter now labels replayed material as historical background and places the
current user request in a separate final section that explicitly controls the
turn. The old context remains available for continuity, but older tasks are not
to be resumed unless the current request reopens them. The regression test
`test_fresh_session_recovery_marks_history_as_background` covers the oversized
session recovery path. This verifies prompt construction, not model compliance
for every provider.
