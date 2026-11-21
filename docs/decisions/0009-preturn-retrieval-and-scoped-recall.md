# 0009: Pre-turn retrieval and scoped recall, injection-only (§20)

- Date: 2026-11-22
- Status: accepted
- Source: spec v3 §20.2/§20.3 / plan §1.3, §6 (Phase 4)

## Question
How does recall reach the model without being asked, what do `scope` and `depth`
mean for `session_recall`, and can OpenCode call recall on demand?

## Decision
- **Injection only (option a).** §20.2 retrieval runs before the model call and
  its output is appended to the **user input**, never the system prompt.
  `freeda_core/recall.py:retrieve_for_turn` builds a cheap FTS5 query from the
  user text plus the hand-over open-items line, caps the block at ~8% of the
  model's real window (5 snippets default), and is wrapped so a timeout or error
  injects nothing rather than delaying the turn. Trivial inputs (greetings,
  one-word replies) skip it entirely.
- **Where it is wired.** Chat mode injects at `assistant.ask` before
  `client.chat`; code mode injects inside `local_qwen_client._run_opencode`
  beside the existing hand-over (`code_backend.handoff`). Exposing recall to
  OpenCode on demand (MCP server or a `freeda recall` CLI) stays open and is
  revisited after Phase 5; the code path here is the active OpenCode backend.
- **`session_recall(query, k, scope='auto', depth='summary')`** is the §20.3
  signature; Appendix B's `(query, k=5)` is stale. `scope` is
  `session|project|all|auto`; `auto` starts at the session and widens to project
  then all only when the best bm25 score is weaker than `FREEDA_RECALL_SCORE_FLOOR`
  (`AUTO_SCORE_FLOOR`, default `-0.25`, tunable by `eval_recall.py`). `depth`
  is `summary` (segment summaries with pointers) or `turns` (raw turns); Phase 4
  has no summaries yet, so `summary` falls back to turn snippets and Phase 5
  upgrades it without an interface change.
- **Pointers are `session#segment#from-to`**, so the drill-down chain is
  pointer → `session_read(session, segment, seq_from, seq_to)` → raw turns.
  Every result states its level and whether its session is hidden.
- **Tools.** `recall_tools.py` registers `session_search`, `session_recall`,
  `session_read`, `session_list`, taking those names over from the older
  summary-file tools in `session_tools.py` (which keep `session_summarise`).
  They are added to the `chat` and `plan` mode allowlists so Freeda can recall.

## Consequence
Acceptance holds: a planted fact is retrieved with no tool call and the right
pointer, trivial input injects nothing, scope `auto` widens only on a miss, a
second principal sees neither fact, and a 200-turn archive returns the right
segment pointer. Recall is keyed by logical session and principal, never by
segment, so a later segment searches earlier ones identically.
