# 0141: Session-index readers and writers (W0 item b / W5 pre-check)

- Date: 2026-12-03
- Status: accepted
- Source: master plan W0 item b ("Every reader/writer of `sessions.json`,
  `code_sessions.json`, `copilot_sessions.json`, `session_principals.json`; the
  `parent` field; how the workspace lists, adopts and resumes sessions. W5
  depends on this.")

## Question

Which code reads or writes the four session indexes, what is the `parent` field
today, and how does the workspace list, adopt and resume sessions? W5 (session
unification) depends on this inventory before its `sessions` table can replace
the JSON files.

## Finding

Four files, each with a path helper and an override env var:

| File | Path / env | Evidence |
| --- | --- | --- |
| `sessions.json` (chat master) | `FREEDA_SESSIONS_INDEX` | `freeda_sessions.INDEX_PATH`, `freeda_sessions.py:36-38` |
| `code_sessions.json` (project) | `FREEDA_CODE_SESSIONS` | `code_backend.SESSIONS`, `code_backend.py:53-55` |
| `copilot_sessions.json` (legacy) | `FREEDA_COPILOT_SESSIONS` | `code_backend.LEGACY_COPILOT_SESSIONS`, `code_backend.py:58-60` |
| `session_principals.json` (sidecar) | `FREEDA_SESSION_PRINCIPALS` | `session_model.principals_path()`, `freeda_core/session_model.py:210-212` |

**`sessions.json`** — read by `freeda_sessions._load_index` (`:178`),
`describe` (`:129`), `record` (`:199`), `list_sessions` (`:438`), `open_session`
(`:817`), `rename` (`:825`), `delete_session` (`:838`). Written by
`_save_index` (`:187-196`), `set_title` (`:203`), `set_context` (`:214`),
`patch` (`:231`), `_reconcile_index` (`:378`).

**`code_sessions.json`** — read by `code_backend._load_sessions` (`:345-355`),
`conversation()` (`:254`), `session_for` (`:401`), `session_ids_for` (`:410`),
`native_turns` (`:419`), `conversations_in` (`:1114`). Written by
`_save_sessions` (`:367-372`), `link_session` (`:434`), `register_session`
(`:470`), `set_backend_session` (`:502`), `unpin_backend_session` (`:537`),
`adopt` (`:971`), `adopt_conversation` (`:999`).

**`copilot_sessions.json`** — read once, by `code_backend._migrate_legacy`
(`:288-291`), which folds legacy Copilot sessions into `code_sessions.json`; no
writer. Effectively a read-only migration input.

**`session_principals.json`** — read by `session_model.load_principals` (`:215`)
and `chat_session` (`:231`); written by `save_principals` (`:223`) and
`bind_chat` (`:261`).

**`parent` field** — part of `session_model.MODEL_FIELDS`
(`freeda_core/session_model.py:66`); back-filled by `defaults` (`:133`) and
`ensure_entry` (`:179-181`). No functional consumer reads it for hierarchy
anywhere else in the tree: a repo-wide search of `"parent"[:=]` in `.py` finds
only `session_model.py` for sessions (the other hits are unrelated —
`agents.py:388` grant parent, `usage_metrics.py:293`, widget/attachment paths).
So `parent` is stored but **inert today**; nothing builds a hierarchy from it.

**Workspace list / adopt / resume** —
- list: `WorkspaceApi.weave_code_conversations` (`workspace.py:6010`) reads
  `code_backend.conversations_in` (`:1114`), which walks `code_sessions.json`
  and applies `session_model.is_hidden` / `principal_of`
  (`code_backend.py:1118-1120`); chat rows come from `freeda_sessions.list_sessions`.
- adopt: `code_backend.adopt` (`:971`), `code_backend.adopt_conversation`
  (`:999`), `WorkspaceApi.open_project_session` (`workspace.py:6479`),
  `WorkspaceApi.set_backend_session` (`workspace.py:6432`).
- resume: `WorkspaceApi._continue_code` (`workspace.py:6522`) plus
  `code_backend.session_for` / `session_ids_for` (`:401`, `:410`).

Tests and evals redirect these paths, so a migration must keep the overrides
working: `tests/conftest.py:146,151,155`; `tests/test_sessions.py:38,263,266`;
`scripts/eval_memory.py:64-65`; `scripts/eval_recall.py:80-81`;
`test_memory_features.py:64-65`.

## Consequence

- W5 task 1 builds the unified `sessions` table behind `FREEDA_SESSIONS_V2`; the
  call sites above are the compatibility surface — reads become read-through
  over the table, and the writers listed here are the dual-write points.
- `parent` is currently inert, so W5 task 2 (thread and project hierarchy)
  defines its meaning; no existing reader has to be preserved for it.
- `copilot_sessions.json` is migration-only input; it needs no dual-write.
- This inventory extends decision `0004` (which named the indexes) with the
  reader/writer map W5 needs. It answers master plan W0 item b; the phase's SD
  §22 VERIFY probe is the remaining pre-build step.
