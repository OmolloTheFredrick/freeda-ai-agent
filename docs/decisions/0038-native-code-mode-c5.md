# 0038: Native code mode — C5 archive ingestion of code-task runs

- Date: 2026-11-24
- Status: accepted
- Source: spec §22 (C5, §11.2, §22.6); decisions 0034–0037

## Question

Spec §22.10 defines C5 as "archive ingestion, nested timeline, session listing
from the session model, retire the log and handoff", gated on "the workspace
lists, adopts and resumes code sessions from the new source". §22.6 is
specific about the first half: "Native mode runs inside the PyClaw journal, so
phase 4 ingestion and the pre-turn retrieval apply to every code turn for every
backend", and "Coding-agent events are ingested as redacted tool turns so recall
can find what a task did". §11.2 adds the rule that governs the shape:
"Sub-agent runs ingest with parent set and visibility hidden."

The question was what, if anything, reaches the archive today when a native
`code_task` runs a coding agent as a sub-agent — and where its turns should
land, given the run has a *derived* agent principal (`<owner>:code_task`) but no
PyClaw transcript file.

## Finding

- **Nothing ingests a native code-task run.** `archive.ingest_all` walks
  `freeda_sessions.list_sessions` (PyClaw journals) and
  `code_backend.all_conversation_ids` (the flat OpenCode conversation logs). A
  native `code_task` writes neither: it streams normalized events to the live
  turn (`code_task_tools._emit`) and records an audit entry (`_end_audit`). So
  recall cannot see what a task did, and the Codex/Copilot recall gap §22.6
  names is real.
- **The archive is per principal, so the derived agent principal is the wrong
  target.** `archive.archive_path(pid)` is `<home>/principals/<pid>/archive.db`.
  `code_task` runs under the derived principal from `_task_grant()`
  (`id="<owner>:code_task"`, `parent="<owner>"`); ingesting under it would write
  a *separate* database the owner's recall never reads. §11.2/§15.3 say the run
  is ingested into the **parent's** archive, so the target is `principal.parent`,
  while the audit record keeps the derived id (existing C2/C3 behaviour).
- **The session index already models hidden sub-agent runs.** `session_model`
  carries `kind`/`visibility`/`parent`, `freeda_sessions.patch` writes any extra
  fields atomically, and `archive._hidden` already marks a hit hidden by reading
  `freeda_sessions.record(session)` + `session_model.is_hidden`. A sub-agent run
  with no transcript file never appears in `list_sessions` (it iterates files),
  so registering the entry is enough to hide it from the workspace while keeping
  it recallable — exactly §10.2's "hidden from the workspace but searchable".
- **The run already carries what must be redacted.** Tool events arrive through
  `_run_adapter`'s `on_event` (`tool_start`/`tool_end`); keeping them lets the
  single writer redact them, so a token in a tool result never reaches the FTS
  index (§11.3).
- **`task.parent` is available at run time.** In native mode the turn runs on
  PyClaw's loop, so the live client's `_current_turn_session.session_id` is set
  (`local_qwen_client.py:2143`); that is the same id `freeda_sessions` indexes,
  so it is a valid parent. It falls back to the principal's canonical chat
  session, then to empty.

## Consequence

- **One new archive entry point, `archive.ingest_subagent`.** It registers the
  run's session entry hidden (`kind=internal`, `visibility=hidden`,
  `parent=<spawning session>`, `principal=<owner>`, `project=<tree>`) through
  `freeda_sessions.patch`, then ingests rows with the existing `ingest_rows`, so
  it is idempotent on `(session, segment, seq)`, redactable and FTS-indexed like
  every other ingestion. A session-index failure never loses the rows.
- **`code_task` ingests on every exit path.** `code_task_tools` keeps a compact
  tool-event log (`TaskRun.events`), records the spawning session as
  `TaskRun.parent` (`_parent_session`), and `_finish_task` (which replaced the
  bare `_end_audit` call at the normal, cancelled and worktree-error exits) first
  writes the audit record and then `_ingest_task`. `_ingest_task` builds the
  rows — the brief as the user turn, one `tool:<name>` turn per tool event, the
  result/error as the assistant turn — marks them all with the run's taint, and
  targets the **parent** principal's archive under session `code-<task-id>`.
  Every step is best-effort: ingestion can never break a turn.
- **The flag-0 path is untouched.** `code_task` is only registered when
  `FREEDA_CODE_NATIVE=1`, so nothing here runs with the flag off; `FREEDA_ARCHIVE=0`
  disables the write as it does everywhere.
- Tests: `tests/test_code_native_c5.py` (8) — hidden-with-parent registration,
  recall through `archive.search` (marked hidden), brief/result turn roles,
  redacted tool turns, tainted rows, idempotency, and the
  archive-disabled/no-live-session skips. Adjacent suites
  (`test_code_native*.py`, `test_coding_agents.py`, `test_archive.py`) stay
  green; `eval_memory` 41/41; `eval_recall` 11/11.
- **Deferred within C5:** the nested collapsible timeline in the workspace
  (§22.7), listing code sessions from the session model, and retiring
  `code_backend`'s conversation log and handoff after a dual-write period
  (§22.6). This record covers only the archive-ingestion half, which those three
  build on. C6 (parallel tasks, `code_wait`, review/test agents) stays optional.
